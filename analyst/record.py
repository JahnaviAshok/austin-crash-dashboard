"""Save real answers to a file, so the dashboard's chat still works when no server is running.

Run it with:  python -m analyst.record      (calls the AI)
"""
import json
import sys
from datetime import date

from .build_db import ROOT
from .graph import ask

EXAMPLES = [
    "Which roads are most dangerous at night?",
    "Are serious crashes falling this year? Compare 2026 so far with the same dates in 2025.",
    "Which road has the most serious crashes per mile driven?",
    "Show the number of people killed each year.",
    "Do rainy days have more serious crashes than dry days?",
    "How many crashes were caused by drunk drivers?",
]

if __name__ == "__main__":
    reports = [ask(question) for question in EXAMPLES]
    failed = [f"{r['question']} {r['answer']}" for r in reports if r["status"] in ("error", "failed")]
    if failed:
        sys.exit("Nothing was saved, because these failed:\n" + "\n".join(failed))
    target = ROOT / "assets" / "chat-answers.json"
    target.write_text(json.dumps({"date": date.today().isoformat(), "answers": reports}, indent=1), encoding="utf-8")
    print(f"Saved {len(reports)} answers in {target}. Cost at list price ${sum(r['usd'] for r in reports):.2f}")
