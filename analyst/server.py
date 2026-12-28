"""The dashboard with its chat. Run it with:  python -m uvicorn analyst.server:app

It holds the API key, so visitors never see it, and it limits what strangers can spend.
"""
import json
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .build_db import ROOT
from .graph import MAX_QUESTION_LENGTH, ask_steps
from .llm import LLM, MAX_USD_PER_QUESTION, MODEL
from .schema import facts

MAX_USD_PER_DAY = float(os.environ.get("MAX_USD_PER_DAY", "2"))
QUESTIONS_PER_HOUR = int(os.environ.get("QUESTIONS_PER_HOUR", "15"))  # for each visitor


class Budget:
    """Stops new questions once the day's money is spent. Each running question sets its full allowance aside first.

    This lives in memory, so a restart sets it back to zero. The spend cap in the AI company's own account is the final stop.
    """

    def __init__(self, limit):
        self.limit, self.lock, self.day, self.used = limit, threading.Lock(), None, 0.0

    def reserve(self, amount):
        with self.lock:
            today = time.strftime("%Y-%m-%d")
            if self.day != today:
                self.day, self.used = today, 0.0
            if self.used + amount > self.limit:
                return False
            self.used += amount
            return True

    def settle(self, reserved, actual):
        with self.lock:
            self.used = max(0.0, self.used + actual - reserved)


class RateLimit:
    def __init__(self, per_hour):
        self.per_hour, self.seen = per_hour, defaultdict(deque)

    def allow(self, visitor):
        now, times = time.monotonic(), self.seen[visitor]
        while times and now - times[0] > 3600:
            times.popleft()
        if len(times) >= self.per_hour:
            return False
        times.append(now)
        return True


def visitor_address(request):
    """Who is asking. Anyone can write a false X-Forwarded-For header, but on Render every request passes through
    Cloudflare, which always sets CF-Connecting-IP itself. Render sets RENDER=true, so we only trust it there."""
    if os.environ.get("RENDER") and request.headers.get("cf-connecting-ip"):
        return request.headers["cf-connecting-ip"]
    return request.client.host if request.client else "unknown"


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=MAX_QUESTION_LENGTH)


app = FastAPI(title="CrashLens", docs_url=None, redoc_url=None)
app.mount("/assets", StaticFiles(directory=ROOT / "assets"))  # only this folder is public, never the whole project
budget, limiter = Budget(MAX_USD_PER_DAY), RateLimit(QUESTIONS_PER_HOUR)
saved_answers = {}  # the same question again costs nothing
make_llm = LLM      # the tests swap this for a fake


@app.get("/")
def page():
    return FileResponse(ROOT / "index.html")


@app.get("/api/about")
def about():
    known = facts()
    return {"crashes": known["crashes"], "first": known["first"], "last": known["last"], "model": MODEL}


@app.post("/api/ask")
def ask(body: Question, request: Request):
    """Streams one JSON line per finished step, then the full report. The page shows the steps as they happen."""
    question = " ".join(body.question.split())
    key = question.lower()
    if key in saved_answers:
        return lines([{"done": saved_answers[key]}])
    if not limiter.allow(visitor_address(request)):
        raise HTTPException(429, "You have asked a lot of questions this hour. Please try again later.")
    if not budget.reserve(MAX_USD_PER_QUESTION):
        raise HTTPException(429, "The demo has used its budget for today. Please try again tomorrow.")

    def work():
        llm = None
        try:
            llm = make_llm()
            for step, report in ask_steps(question, llm):
                if report is None:
                    yield {"step": step}
                    continue
                if report["status"] in ("answered", "declined", "clarify") and len(saved_answers) < 500:
                    saved_answers[key] = report
                yield {"done": report}
        except Exception as error:  # never send the details of a crash to a stranger
            print(f"Failed on a question: {type(error).__name__}: {error}", flush=True)
            yield {"error": "Something went wrong. Please try again."}
        finally:  # also runs when the visitor closes the page halfway
            budget.settle(MAX_USD_PER_QUESTION, llm.spent if llm else 0.0)
    return lines(work())


def lines(items):
    return StreamingResponse((json.dumps(item) + "\n" for item in items), media_type="application/x-ndjson")
