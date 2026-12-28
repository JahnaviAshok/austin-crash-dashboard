"""Score the three agents against one single prompt, on the same questions, model, data guide and database.

    python -m analyst.evals.run --group practice     while improving the prompts
    python -m analyst.evals.run                      the real score, on the test questions
    python -m analyst.evals.run --model claude-haiku-5-5

This calls the AI, so it costs money unless you use a free Gemini key (--model gemini-3.5-flash-lite).
It starts no new questions after --max-usd, after 5 service errors, or when the day's free calls are used up.
Every finished question is saved at once. Run the same command again to carry on where it stopped.
"""
import argparse
import hashlib
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .. import agents
from ..build_db import ANALYST_DB
from ..graph import ask, ask_baseline
from ..llm import LLM, MODEL
from ..schema import data_guide, facts
from .grade import grade, right_result
from .questions import QUESTIONS

RESULTS = Path(__file__).resolve().parent / "results"
SYSTEMS = {"agents": ask, "baseline": ask_baseline}
LEVELS = ["easy", "medium", "hard", "refuse", "block"]


def likely_range(right, total):
    """95% Wilson interval. With this few questions the true accuracy could be anywhere in this range."""
    z, p = 1.96, right / total
    middle, spread = p + z * z / (2 * total), z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    return [round(100 * (middle + side * spread) / (1 + z * z / total)) for side in (-1, 1)]


def summarize(results):
    """The numbers for one system. Service errors are left out and reported separately."""
    scored = [r for r in results if r["grade"] != "error"]
    count = lambda name: sum(r["grade"] == name for r in scored)
    summary = {
        "questions": len(scored), "right": count("right"), "wrong": count("wrong"), "missed": count("missed"),
        "errors": len(results) - len(scored),
        "usd_per_question": round(sum(r["reply"]["usd"] for r in scored) / max(len(scored), 1), 4),
        "seconds_per_question": round(sum(r["seconds"] for r in scored) / max(len(scored), 1), 1),
        "levels": {level: [sum(r["grade"] == "right" for r in scored if r["level"] == level),
                           sum(r["level"] == level for r in scored)] for level in LEVELS},
    }
    if scored:
        summary["accuracy"] = round(100 * summary["right"] / len(scored), 1)
        summary["likely_range"] = likely_range(summary["right"], len(scored))
    # What the checker and the retries changed: was the first query already right, and was the last one?
    tried = [r for r in scored if r["first_try_right"] is not None]
    summary["fixed_by_retry"] = sum(r["grade"] == "right" and not r["first_try_right"] for r in tried)
    summary["broken_by_retry"] = sum(r["grade"] != "right" and r["first_try_right"] for r in tried)
    return summary


def write_report(run):
    lines = [f"# Evaluation, {run['date']}", "",
             f"Model `{run['model']}`, question group `{run['group']}`, data to {run['data_to']}.", ""]
    names = list(run["summary"])
    lines += ["| | " + " | ".join(names) + " |", "| --- |" + " --- |" * len(names)]
    def row(label, value):
        lines.append(f"| {label} | " + " | ".join(str(value(run["summary"][name])) for name in names) + " |")
    row("Accuracy", lambda s: f"{s['accuracy']}% ({s['right']} of {s['questions']})" if s["questions"] else "no score")
    row("Likely range (95%)", lambda s: "{} to {}%".format(*s["likely_range"]) if s["questions"] else "")
    row("Wrong answers given as if right", lambda s: s["wrong"])
    row("No answer when there should be one", lambda s: s["missed"])
    for level in LEVELS:
        row(f"Right: {level}", lambda s: "{} of {}".format(*s["levels"][level]))
    row("Fixed by a retry", lambda s: s["fixed_by_retry"])
    row("Broken by a retry", lambda s: s["broken_by_retry"])
    row("Cost per question at list price", lambda s: f"${s['usd_per_question']:.4f}")
    row("Seconds per question", lambda s: s["seconds_per_question"])
    misses = [r for r in run["results"] if r["grade"] in ("wrong", "missed")]
    lines += ["", f"Database unchanged by the run: {'yes' if run['database_unchanged'] else 'NO'}", "", "## What went wrong", ""]
    lines += [f"- `{r['system']}` {r['id']} {r['grade']}: {r['question']}" for r in misses] or ["Nothing."]
    return "\n".join(lines) + "\n"


class Progress:
    """Finished questions, one per line, so a run can stop today and carry on tomorrow.

    The first line describes the setup. If the prompts, questions, model or data have changed since, the old lines
    are thrown away, because half a score from one setup and half from another means nothing.
    """

    def __init__(self, path, setup):
        self.path, self.done = path, {}
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        if lines and lines[0] == setup:
            self.done = {(r["system"], r["id"]): r for r in map(json.loads, lines[1:])}
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(setup + "\n", encoding="utf-8")

    def save(self, result):
        self.done[result["system"], result["id"]] = result
        with open(self.path, "a", encoding="utf-8") as file:
            file.write(json.dumps(result) + "\n")


def setup_of(model):
    prompts = [data_guide(), agents.PLANNER, agents.SQL_WRITER, agents.CHECKER, agents.BASELINE, str(QUESTIONS), model]
    return hashlib.sha256("".join(prompts).encode() + ANALYST_DB.read_bytes()).hexdigest()


def evaluate(questions, systems, make_llm, max_usd, progress=None, workers=4):
    """Ask every system every question. Returns (results, whether every question was asked)."""
    spent, errors, out_of_quota, lock = 0.0, 0, False, threading.Lock()
    def one(job):
        nonlocal spent, errors, out_of_quota
        name, question = job
        if progress and (name, question["id"]) in progress.done:
            return progress.done[name, question["id"]]
        if spent >= max_usd or errors >= 5 or out_of_quota:
            return None
        start, llm = time.monotonic(), make_llm()
        reply = SYSTEMS[name](question["question"], llm)
        seconds = time.monotonic() - start - llm.waited  # waiting for a free turn says nothing about the agents
        first = None
        if question["expect"] == "answer" and reply["attempts"]:
            first = right_result(question, reply["attempts"][0]["rows"])
        result = {"system": name, **{k: question[k] for k in ("id", "level", "question")}, "grade": grade(question, reply),
                  "first_try_right": first, "seconds": round(seconds, 1), "reply": reply}
        failed = result["grade"] == "error"
        with lock:  # four questions run at the same time
            spent += reply["usd"]
            errors += failed
            out_of_quota = out_of_quota or llm.out_of_quota
            if progress and not failed:  # a failed question is asked again next time
                progress.save(result)
            print(f"{result['grade']:<7}{name:<10}{question['id']:<5}{reply['answer'] if failed else question['question']}", flush=True)
        return result
    jobs = [(name, question) for question in questions for name in systems]
    with ThreadPoolExecutor(workers) as pool:
        results = [r for r in pool.map(one, jobs) if r]
    return results, len(results) == len(jobs)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--group", choices=["test", "practice", "all"], default="test")
    parser.add_argument("--system", choices=["both", *SYSTEMS], default="both")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--max-usd", type=float, default=10.0)
    options = parser.parse_args()

    questions = [q for q in QUESTIONS if options.group in ("all", q["group"])]
    systems = list(SYSTEMS) if options.system == "both" else [options.system]
    fingerprint = lambda: hashlib.sha256(ANALYST_DB.read_bytes()).hexdigest()
    before = fingerprint()
    progress = Progress(RESULTS / f"unfinished-{options.group}-{options.model}.jsonl", setup_of(options.model))
    if progress.done:
        print(f"Carrying on: {len(progress.done)} replies are saved from an earlier run.")
    results, all_asked = evaluate(questions, systems, lambda: LLM(options.model), options.max_usd, progress)

    summary = {name: summarize([r for r in results if r["system"] == name]) for name in systems}
    run = {
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"), "model": options.model, "group": options.group,
        "data_to": facts()["last"],
        "database_unchanged": before == fingerprint(), "summary": summary, "results": results,
    }
    if not all_asked or any(s["errors"] for s in summary.values()):  # no score from half a run
        print(f"\nNot finished: {len(progress.done)} of {len(questions) * len(systems)} replies are saved. "
              "Run the same command again to carry on. If the day's free calls are used up, wait until after midnight Pacific "
              "time. Do not rebuild the database in between, or it starts again.")
        return 1
    progress.path.unlink()
    name = f"{options.group}-{options.model}-{datetime.now():%Y%m%d-%H%M}"
    (RESULTS / f"{name}.json").write_text(json.dumps(run, indent=1), encoding="utf-8")
    (RESULTS / f"{name}.md").write_text(write_report(run), encoding="utf-8")
    print("\n" + write_report(run))
    print(f"Saved in {RESULTS / name}.md and .json. Cost at list price ${sum(r['reply']['usd'] for r in results):.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
