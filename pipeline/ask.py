"""Run every query in questions.sql and print the answers."""
import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
db = sqlite3.connect(HERE.parent / "data" / "austin_crashes.db")

for query in (HERE / "questions.sql").read_text(encoding="utf-8").split(";"):
    if "SELECT" not in query:
        continue
    question = [line for line in query.splitlines() if line.startswith("-- ")][-1]
    print("\n" + question)
    cursor = db.execute(query)
    print("  " + " | ".join(column[0] for column in cursor.description))
    for row in cursor:
        print("  " + " | ".join(str(value) for value in row))
