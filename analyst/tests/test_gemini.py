"""Gemini goes through Google's real client here, with a fake server behind it."""
import json

import httpx
import pytest
from google import genai
from google.genai import types

from analyst import llm
from analyst.graph import ask
from .fakes import passed, plan, query

MODEL = "gemini-3.5-flash-lite"


def good(reply, reason="STOP"):
    return 200, {"candidates": [{"content": {"role": "model", "parts": [{"text": reply.model_dump_json()}]}, "finishReason": reason}],
                 "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100, "thoughtsTokenCount": 100}}


def too_many(period):
    return 429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "Quota exceeded", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
            {"quotaId": f"GenerateRequestsPer{period}PerProjectPerModel-FreeTier", "quotaValue": "15"}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "7s"}]}}


@pytest.fixture
def gemini(monkeypatch):
    """Returns a function that makes an LLM whose server gives these replies, plus what was sent and waited."""
    sent, slept = [], []
    monkeypatch.setattr(llm.time, "sleep", slept.append)
    monkeypatch.setattr(llm, "PACES", {})
    def make(*replies):
        replies = list(replies)
        def answer(request):
            sent.append(json.loads(request.content))
            status, body = replies.pop(0)
            return httpx.Response(status, json=body)
        web = httpx.Client(transport=httpx.MockTransport(answer))
        return llm.LLM(MODEL, client=genai.Client(api_key="test", http_options=types.HttpOptions(httpx_client=web)))
    make.sent, make.slept = sent, slept
    return make


def test_a_question_is_answered(gemini):
    reply = ask("Which road?", gemini(good(plan()), good(query()), good(passed())))
    assert (reply["status"], reply["model"], reply["calls"]) == ("answered", MODEL, 3)
    assert reply["usd"] == pytest.approx(3 * (1000 * 0.30 + 200 * 2.50) / 1e6)  # thinking counts as output
    settings = gemini.sent[0]["generationConfig"]
    assert settings["responseJsonSchema"]["properties"]["decision"] and settings["responseMimeType"] == "application/json"
    assert "YOUR JOB: PLANNER" in gemini.sent[0]["systemInstruction"]["parts"][0]["text"]


def test_a_busy_minute_is_waited_out(gemini):
    reply = ask("Which road?", gemini(too_many("Minute"), good(plan("decline", "No."))))
    assert reply["status"] == "declined" and gemini.slept == [8]


def test_a_used_up_day_stops_at_once(gemini):
    model = gemini(too_many("Day"))
    reply = ask("Which road?", model)
    assert reply["status"] == "error" and "midnight Pacific" in reply["answer"]
    assert model.out_of_quota and gemini.slept == []


def test_a_cut_off_reply_and_a_bad_key_are_errors(gemini):
    assert "MAX_TOKENS" in ask("Which road?", gemini(good(plan(), "MAX_TOKENS")))["answer"]
    bad_key = 400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "API key not valid"}}
    assert "400" in ask("Which road?", gemini(bad_key))["answer"]


def test_a_missing_key_gives_a_clear_message(monkeypatch):
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert "Set GEMINI_API_KEY" in ask("Which road?", llm.LLM(MODEL))["answer"]


def test_calls_are_spread_out(monkeypatch):
    now, pace = [0.0], llm.Pace(2)
    monkeypatch.setattr(llm.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(llm.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    assert [pace.wait() for _ in range(5)] == [0, 0, 60, 0, 60]
