"""How the agents work together. This is the LangGraph part.

    planner ──(cannot answer)──────────────────────────> end
       │
    write_sql <──(error or mistake, and tries left)──┐
       │                                             │
    run_sql ─────────────────────────────────────────┤
       │                                             │
    checker ─────────────────────────────────────────┘──> end

Run one question with:  python -m analyst.graph "Which road has the most serious crashes?"
"""
import calendar
import re
import sys
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from . import agents, guard
from .llm import LLM, LLMError
from .schema import caveats

MAX_ATTEMPTS = 3
MAX_QUESTION_LENGTH = 300


class State(TypedDict, total=False):
    """The shared notebook. Each step reads it and returns only the parts it changed."""
    question: str
    plan: agents.Plan
    attempts: list  # every query tried, with its result and its problem, so nothing is hidden
    status: str     # answered, clarify, declined, failed (no result passed) or error (the AI service failed)
    answer: str


def numbers_in(text):
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]


def unsupported_numbers(answer, *sources):
    """Numbers in the written answer that appear in none of the sources. Code checks this, because AI can misquote.
    A rounded number is fine: 5.7 is supported by 5.72."""
    known = numbers_in(" ".join(str(source) for source in sources))
    return [n for n in numbers_in(answer) if not any(n == k or (n % 1 and abs(n - k) <= 0.05) for k in known)]


def name_months(answer):
    """Write "October" where the AI wrote "Month 10", because the database stores months as numbers."""
    return re.sub(r"\bmonth (1[0-2]|[1-9])\b(?![.,]\d)", lambda m: calendar.month_name[int(m[1])], answer, flags=re.IGNORECASE)


def build_graph(llm):
    def planner(state):
        plan = agents.plan(llm, state["question"])
        if plan.decision == "answer":
            return {"plan": plan}
        status = "clarify" if plan.decision == "clarify" else "declined"
        return {"plan": plan, "status": status, "answer": plan.message}

    def write_sql(state):
        sql = agents.write_sql(llm, state["question"], state["plan"], state["attempts"])
        new = {"sql": sql, "columns": [], "rows": [], "truncated": False, "problem": ""}
        return {"attempts": state["attempts"] + [new]}

    def update_last(state, **changes):
        return state["attempts"][:-1] + [{**state["attempts"][-1], **changes}]

    def run_sql(state):  # plain code, no AI
        try:
            result = guard.run_sql(state["attempts"][-1]["sql"])
        except guard.QueryRejected as error:
            return {"attempts": update_last(state, problem=str(error))}
        return {"attempts": update_last(state, columns=result.columns, rows=result.rows, truncated=result.truncated)}

    def checker(state):
        attempt = state["attempts"][-1]
        review = agents.review(llm, state["question"], state["plan"], attempt)
        if review.verdict == "fix":
            return {"attempts": update_last(state, problem=review.problem or "The checker rejected this result.")}
        answer, rows = review.answer, attempt["rows"]
        if not answer or unsupported_numbers(answer, rows, len(rows), attempt["sql"], state["plan"].meaning, state["question"]):
            answer = "The table below has the answer."  # the result passed, only the sentence did not
        return {"status": "answered", "answer": name_months(answer)}

    def after_planner(state):
        return END if state.get("status") else "write_sql"

    def try_again(state):
        return "write_sql" if len(state["attempts"]) < MAX_ATTEMPTS else "give_up"

    def after_run(state):
        return try_again(state) if state["attempts"][-1]["problem"] else "checker"

    def after_checker(state):
        return END if state.get("status") else try_again(state)

    def give_up(state):  # an honest "I don't know" is better than an answer that failed its check
        return {"status": "failed", "answer": "I could not get an answer that passed the checks. The attempts are shown below."}

    graph = StateGraph(State)
    for step in (planner, write_sql, run_sql, checker, give_up):
        graph.add_node(step.__name__, step)
    graph.add_edge(START, "planner")
    graph.add_conditional_edges("planner", after_planner, ["write_sql", END])
    graph.add_edge("write_sql", "run_sql")
    graph.add_conditional_edges("run_sql", after_run, ["write_sql", "checker", "give_up"])
    graph.add_conditional_edges("checker", after_checker, ["write_sql", "give_up", END])
    graph.add_edge("give_up", END)
    return graph.compile()


def ask_steps(question, llm=None):
    """Answer one question. Yields (step name, None) after each step, then ("done", the full report)."""
    llm = llm or LLM()
    state = {"question": question.strip()[:MAX_QUESTION_LENGTH], "attempts": []}
    try:
        for update in build_graph(llm).stream(state, stream_mode="updates"):
            for step, changes in update.items():
                state.update(changes)
                yield step, None
    except LLMError as error:
        state.update(status="error", answer=str(error))
    yield "done", report(state, llm)


def report(state, llm):
    """Everything the page and the evaluation need, as plain data."""
    plan, attempts = state.get("plan"), state["attempts"]
    answered = state["status"] == "answered"
    last = attempts[-1] if answered else {"sql": "", "columns": [], "rows": [], "truncated": False}
    return {
        "question": state["question"], "status": state["status"], "answer": state["answer"],
        "meaning": plan.meaning if plan else "", "steps": plan.steps if plan else [],
        "chart": plan.chart if plan and answered else "none",
        "sql": last["sql"], "columns": last["columns"], "rows": last["rows"], "truncated": last["truncated"],
        "caveats": caveats(last["sql"]) if answered else [],
        "attempts": attempts, "model": llm.model, "calls": llm.calls, "usd": round(llm.spent, 5),
    }


def ask_baseline(question, llm=None):
    """The same question with one prompt, one try and no checker. Used only by the evaluation."""
    llm = llm or LLM()
    state = {"question": question, "attempts": [], "status": "declined", "answer": ""}
    try:
        reply = agents.baseline(llm, question)
        if reply.can_answer:
            attempt = {"sql": reply.sql, "columns": [], "rows": [], "truncated": False, "problem": ""}
            state["attempts"] = [attempt]
            result = guard.run_sql(reply.sql)
            attempt.update(columns=result.columns, rows=result.rows, truncated=result.truncated)
            state["status"] = "answered"
    except guard.QueryRejected as error:
        attempt["problem"] = str(error)
        state["status"] = "failed"
    except LLMError as error:
        state.update(status="error", answer=str(error))
    return report(state, llm)


def ask(question, llm=None):
    return list(ask_steps(question, llm))[-1][1]


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit('Use it like this:  python -m analyst.graph "Which road has the most serious crashes?"')
    answer = ask(sys.argv[1])
    print(f"{answer['status'].upper()}: {answer['answer']}\n")
    if answer["sql"]:
        print(answer["sql"], "\n")
        print(" | ".join(answer["columns"]))
        for row in answer["rows"][:20]:
            print(" | ".join(str(value) for value in row))
        print("\n" + "\n".join("Note: " + note for note in answer["caveats"]))
    print(f"\n{answer['calls']} AI calls with {answer['model']}, ${answer['usd']:.4f} at list price, {len(answer['attempts'])} attempt(s)")
