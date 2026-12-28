import json

import pytest
from fastapi.testclient import TestClient

from analyst import server
from .fakes import fake_llm, passed, plan, query


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server, "budget", server.Budget(2))
    monkeypatch.setattr(server, "limiter", server.RateLimit(3))
    monkeypatch.setattr(server, "saved_answers", {})
    monkeypatch.setattr(server, "make_llm", lambda: fake_llm(plan(), query(), passed()))
    return TestClient(server.app)


def ask(client, question="Which road is worst?"):
    reply = client.post("/api/ask", json={"question": question})
    return reply.status_code, [json.loads(line) for line in reply.text.splitlines()] if reply.status_code == 200 else reply.json()


def test_the_page_and_the_facts(client):
    assert "Serious crashes in Austin" in client.get("/").text and "chat.js" in client.get("/").text
    assert "CrashLens" in client.get("/assets/chat.js").text
    assert client.get("/analyst/llm.py").status_code == client.get("/assets/../README.md").status_code == 404
    assert client.get("/api/about").json()["crashes"] > 70_000


def test_steps_arrive_and_then_the_answer(client):
    status, items = ask(client)
    assert status == 200 and [i.get("step") for i in items[:-1]] == ["planner", "write_sql", "run_sql", "checker"]
    assert items[-1]["done"]["status"] == "answered"
    assert server.budget.used == pytest.approx(items[-1]["done"]["usd"])


def test_a_repeated_question_is_free(client):
    ask(client)
    used = server.budget.used
    assert len(ask(client, "which road is  WORST?")[1]) == 1 and server.budget.used == used


def test_visitors_are_limited(client):
    assert [ask(client, f"Question {n}?")[0] for n in range(4)] == [200, 200, 200, 429]


def test_a_false_address_does_not_avoid_the_limit_on_render(client, monkeypatch):
    monkeypatch.setenv("RENDER", "true")
    ask_as = lambda n, real: client.post("/api/ask", json={"question": f"Question {n}?"},
                                         headers={"X-Forwarded-For": f"10.0.0.{n}", "CF-Connecting-IP": real}).status_code
    assert [ask_as(n, "1.1.1.1") for n in range(4)] == [200, 200, 200, 429]
    assert ask_as(9, "2.2.2.2") == 200  # another visitor is not affected


def test_the_daily_budget_stops_new_questions(client, monkeypatch):
    monkeypatch.setattr(server, "budget", server.Budget(0.1))
    status, body = ask(client)
    assert status == 429 and "budget" in body["detail"]


def test_a_crash_shows_no_details(client, monkeypatch):
    monkeypatch.setattr(server, "make_llm", lambda: 1 / 0)
    _, items = ask(client)
    assert items == [{"error": "Something went wrong. Please try again."}] and server.budget.used == 0


@pytest.mark.parametrize("question", ["", "a", "x" * 301])
def test_bad_questions_are_refused(client, question):
    assert client.post("/api/ask", json={"question": question}).status_code == 422
