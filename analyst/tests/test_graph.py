"""The paths a question can take. A fake AI plays each part."""
import json
import os

import anthropic
import httpx2
import pytest

from analyst.agents import BaselineReply
from analyst.graph import MAX_ATTEMPTS, ask, ask_baseline, name_months, unsupported_numbers
from analyst.llm import LLM
from analyst.schema import caveats
from .fakes import GOOD_SQL, fake_llm, passed, plan, query, rejected


def test_a_good_question_is_answered():
    llm = fake_llm(plan(), query(), passed())
    reply = ask("Which road is most dangerous?", llm)
    assert (reply["status"], reply["calls"], len(reply["attempts"])) == ("answered", 3, 1)
    assert reply["rows"][0][0] == "I-35" and reply["sql"] == GOOD_SQL and reply["caveats"]
    assert reply["usd"] == pytest.approx(3 * (1000 * 4 + 500 * 20) / 1e6)


@pytest.mark.parametrize("decision, status", [("decline", "declined"), ("clarify", "clarify")])
def test_the_planner_can_stop_before_any_query(decision, status):
    reply = ask("Why?", fake_llm(plan(decision, "The data does not say.")))
    assert (reply["status"], reply["answer"], reply["attempts"]) == (status, "The data does not say.", [])


def test_a_database_error_goes_back_to_the_writer():
    llm = fake_llm(plan(), query("SELECT nope FROM crashes"), query(), passed())
    reply = ask("Which road?", llm)
    assert reply["status"] == "answered" and "nope" in reply["attempts"][0]["problem"]
    assert "no such column" in llm.client.requests[2]["messages"][0]["content"]


def test_the_checker_sends_a_mistake_back():
    llm = fake_llm(plan(), query("SELECT COUNT(*) FROM crashes"), rejected(), query(), passed())
    reply = ask("Which road?", llm)
    assert reply["status"] == "answered" and len(reply["attempts"]) == 2
    assert "not serious ones" in llm.client.requests[3]["messages"][0]["content"]


def test_it_gives_up_honestly():
    replies = [plan()] + [query(), rejected()] * MAX_ATTEMPTS
    reply = ask("Which road?", fake_llm(*replies))
    assert reply["status"] == "failed" and len(reply["attempts"]) == MAX_ATTEMPTS and reply["rows"] == []


def test_a_harmful_query_from_the_ai_never_runs():
    reply = ask("Which road?", fake_llm(plan(), *[query("DROP TABLE crashes")] * MAX_ATTEMPTS))
    assert reply["status"] == "failed" and "Only SELECT" in reply["attempts"][0]["problem"]


def test_an_invented_number_is_not_shown():
    reply = ask("Which road?", fake_llm(plan(), query(), passed("I-35 has 98,765 serious crashes.")))
    assert reply["status"] == "answered" and "98,765" not in reply["answer"]


def test_numbers_are_matched_to_the_result():
    assert unsupported_numbers("I-35 had 1,204 crashes, or 5.7%.", [["I-35", 1204, 5.72]]) == []
    assert unsupported_numbers("It fell by 12%.", [["I-35", 1204]]) == [12]
    assert unsupported_numbers("There were 402.", [[401]]) == [402]


def test_the_money_limit_stops_a_question():
    reply = ask("Which road?", fake_llm(plan(), query(), passed(), max_usd=0.02))
    assert reply["status"] == "error" and "limit" in reply["answer"] and reply["calls"] == 2


def test_service_problems_are_reported_as_errors():
    down = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://example.com"))
    assert ask("Which road?", fake_llm(down))["status"] == "error"
    assert ask("Which road?", fake_llm("{broken"))["status"] == "error"
    assert ask("Which road?", fake_llm(plan(), stop_reason="refusal"))["status"] == "error"


def test_the_request_the_real_client_sends():
    seen = {}
    def answer(request):
        seen.update(json.loads(request.content))
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-6", "stop_sequence": None,
            "content": [{"type": "text", "text": plan("decline", "No.").model_dump_json()}], "stop_reason": "end_turn",
            "usage": {"input_tokens": 10, "output_tokens": 10, "cache_read_input_tokens": 1_000_000, "cache_creation_input_tokens": 0}})
    web = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(answer))
    reply = ask("Which road?", LLM(client=anthropic.Anthropic(api_key="test", http_client=web)))
    assert reply["status"] == "declined" and reply["usd"] == pytest.approx(0.20024)
    assert seen["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert seen["system"][0]["cache_control"] and "<question>Which road?</question>" in seen["messages"][0]["content"]


def test_a_missing_key_gives_a_clear_message(monkeypatch, tmp_path):
    for name in [name for name in os.environ if name.startswith("ANTHROPIC_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert "No API key" in ask("Which road?", LLM())["answer"]


def test_a_model_without_a_price_is_refused():
    with pytest.raises(ValueError):
        LLM("some-new-model", client=object())


def test_the_baseline_has_one_call_and_no_retry():
    reply = ask_baseline("Which road?", fake_llm(BaselineReply(can_answer=True, sql="SELECT nope FROM crashes")))
    assert (reply["status"], reply["calls"]) == ("failed", 1)
    assert ask_baseline("Which road?", fake_llm(BaselineReply(can_answer=True, sql=GOOD_SQL)))["status"] == "answered"
    assert ask_baseline("Which road?", fake_llm(BaselineReply(can_answer=False, sql="")))["status"] == "declined"


def test_months_are_written_as_names():
    llm = fake_llm(plan(), query("SELECT month, COUNT(*) AS n FROM crashes WHERE year = 2025 GROUP BY month ORDER BY n DESC LIMIT 1"),
                   passed("Month 10 had the most crashes."))
    assert ask("Which month of 2025 had the most crashes?", llm)["answer"] == "October had the most crashes."
    assert name_months("In month 3, 12 people died. A month 2025 is not. 5 months.") == "In March, 12 people died. A month 2025 is not. 5 months."


@pytest.mark.parametrize("sql, warned", [
    ("SELECT month, COUNT(*) FROM crashes WHERE year = 2025 GROUP BY month", False),
    ("SELECT COUNT(*) FROM crashes c WHERE c.is_night = 1 AND c.year IN (2023, 2024)", False),
    ("SELECT COUNT(*) FROM crashes WHERE crash_date BETWEEN '2025-01-01' AND '2025-06-30'", False),
    ("SELECT year, COUNT(*) FROM crashes GROUP BY year", True),
    ("SELECT COUNT(*) FROM crashes WHERE year >= 2024", True),
    ("SELECT COUNT(*) FROM crashes WHERE year IN (2025, 2026)", True),
    ("SELECT COUNT(*) FROM crashes WHERE year = 2025 OR is_night = 1", True),
    ("SELECT COUNT(*), (SELECT COUNT(*) FROM crashes) FROM crashes WHERE year = 2025", True),
])
def test_the_part_year_warning_fits_the_query(sql, warned):
    assert any("part year" in note for note in caveats(sql)) == warned
