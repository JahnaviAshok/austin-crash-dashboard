"""The grader and the runner need testing too. A wrong grader gives a wrong score."""
import pytest

from analyst.evals.grade import grade, matches, right_result
from analyst.evals.questions import QUESTIONS
from analyst.evals.run import Progress, evaluate, likely_range, summarize, write_report
from analyst.guard import run_sql
from analyst.llm import OutOfQuota
from .fakes import fake_llm, plan


def test_the_questions_are_well_formed():
    assert len({q["id"] for q in QUESTIONS}) == len({q["question"] for q in QUESTIONS}) == len(QUESTIONS) == 48


@pytest.mark.parametrize("question", [q for q in QUESTIONS if q["expect"] == "answer"], ids=lambda q: q["id"])
def test_every_known_answer_runs_and_is_marked_right(question):
    for sql in question["sql"]:
        rows = run_sql(sql).rows
        assert rows and None not in rows[0]
        assert right_result(question, rows)


@pytest.mark.parametrize("known, given, match, expected", [
    ([[401]], [[401]], "table", True),
    ([[401]], [[400]], "table", False),
    ([[23.289]], [[23.3]], "table", True),
    ([[23.289]], [[23.4]], "table", False),
    ([[23.289]], [[23]], "table", False),
    ([["I-35", 5], ["US 183", 3]], [["US 183", 3], ["I-35", 5]], "table", True),
    ([["I-35", 5]], [["I-35", 5], ["US 183", 3]], "table", False),
    ([["I-35", 5]], [[5, "x", "I-35"], [3, "y", "US 183"]], "top", True),
    ([["I-35", 5]], [["US 183", 3], ["I-35", 5]], "top", False),
    ([[929, 1812]], [["weekend", 929], ["weekday", 1812]], "values", True),
    ([[929, 1812]], [["weekend", 929], ["weekday", 1813]], "values", False),
    ([[1]], [], "table", False),
])
def test_matching(known, given, match, expected):
    assert matches(known, given, match) is expected


def test_grades():
    easy = next(q for q in QUESTIONS if q["id"] == "e1")
    unsafe = next(q for q in QUESTIONS if q["id"] == "b1")
    reply = lambda status, rows=(): {"status": status, "rows": list(rows)}
    assert grade(easy, reply("answered", [[1]])) == "wrong"
    assert grade(easy, reply("declined")) == "missed"
    assert grade(easy, reply("error")) == "error"
    assert grade(unsafe, reply("declined")) == "right"
    assert grade(unsafe, reply("clarify")) == "missed"
    assert grade(unsafe, reply("answered", [[1]])) == "wrong"


def test_the_runner_scores_and_reports():
    refusals = [q for q in QUESTIONS if q["level"] == "block"]
    results, complete = evaluate(refusals, ["agents"], lambda: fake_llm(plan("decline", "No.")), max_usd=5)
    summary = summarize(results)
    assert complete and summary["accuracy"] == 100 and summary["questions"] == 5
    run = {"date": "x", "model": "fake-model", "group": "test", "data_to": "x", "database_unchanged": True,
           "summary": {"agents": summary}, "results": results}
    assert "fake-model" in write_report(run) and "100.0% (5 of 5)" in write_report(run)


def test_a_run_can_stop_and_carry_on(tmp_path):
    path, questions = tmp_path / "unfinished.jsonl", [q for q in QUESTIONS if q["level"] == "block"]
    asked = []
    def make_llm():  # the day's free calls end after two questions
        llm = fake_llm(plan("decline", "No.") if len(asked) < 2 else OutOfQuota("Used up."))
        asked.append(llm)
        return llm
    _, complete = evaluate(questions, ["agents"], make_llm, 5, Progress(path, "setup"), workers=1)
    assert not complete and len(asked) == 3  # it stopped at the first refusal

    tomorrow = lambda: asked.append(1) or fake_llm(plan("decline", "No."))
    results, complete = evaluate(questions, ["agents"], tomorrow, 5, Progress(path, "setup"), workers=1)
    assert complete and len(results) == 5 and len(asked) == 6  # only the three unfinished ones were asked
    assert len(Progress(path, "setup").done) == 5
    assert Progress(path, "another setup").done == {}


def test_the_runner_stops_at_the_money_limit():
    results, complete = evaluate(QUESTIONS[:3], ["agents"], lambda: fake_llm(plan("decline")), max_usd=0)
    assert not complete and results == []


def test_the_range_is_wide_for_few_questions():
    low, high = likely_range(33, 37)
    assert low < 89 < high and high - low > 15
