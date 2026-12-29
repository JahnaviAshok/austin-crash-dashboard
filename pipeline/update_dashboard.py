"""Refresh the two saved copies of the data: assets/data.js for the dashboard, and pipeline/crashes.csv for the chat.

Run it with:  python pipeline/update_dashboard.py        (after python pipeline/pipeline.py)
GitHub runs both every day. See .github/workflows/daily-data.yml.

In data.js it replaces the crashes, the daily crash counts and the rain. Hospitals, traffic and road name rules stay as they are,
because they were prepared once from yearly files. If a check fails, both old files stay.
"""
import csv
import io
import json
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path

from download import fetch

ROOT = Path(__file__).resolve().parent.parent
DATABASE = ROOT / "data" / "austin_crashes.db"
DATA_JS = ROOT / "assets" / "data.js"
CRASHES_CSV = ROOT / "pipeline" / "crashes.csv"
RAIN_URL = "https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/USW00013904.csv"  # Austin airport


def read_crashes(database, fields):
    """Returns every serious crash, and the number of crashes of any kind on each day."""
    db = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    rows = [list(row) for row in db.execute(f"SELECT {', '.join(fields)} FROM serious_crashes ORDER BY id")]
    days = dict(db.execute("SELECT substr(crash_timestamp_ct, 1, 10) AS day, COUNT(*) FROM crashes GROUP BY day ORDER BY day"))
    db.close()
    when, places = fields.index("crash_timestamp_ct"), [fields.index("latitude"), fields.index("longitude")]
    for row in rows:
        row[when] = row[when][:16]  # the page needs no seconds
        for i in places:
            row[i] = None if row[i] is None else round(row[i], 6)  # about 10 centimeters
    return [["" if value is None and name in ("rpt_street_name", "address_display", "location_id") else value
             for name, value in zip(fields, row)] for row in rows], days


def download_rain():
    """Returns inches of rain for each day since 2021. NOAA stores tenths of a millimeter."""
    return {f"{r['DATE'][:4]}-{r['DATE'][4:6]}-{r['DATE'][6:]}": round(int(r["DATA_VALUE"]) / 254, 2)
            for r in csv.DictReader(io.StringIO(fetch(RAIN_URL)))
            if r["ELEMENT"] == "PRCP" and r["DATE"] >= "20210101" and not r["Q_FLAG"]}  # a Q flag marks a bad reading


def all_crashes(database, fields):
    """Every crash, as the text of a CSV file. Render builds the chat's database from it, so it never needs the city's site."""
    db = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    writer.writerow(fields)
    writer.writerows(db.execute(f"SELECT {', '.join(fields)} FROM crashes ORDER BY id"))
    db.close()
    return text.getvalue()


def replace(path, text):
    """Swap in the new file only when it is complete."""
    unfinished = path.with_suffix(".tmp")
    unfinished.write_bytes(text.encode("utf-8"))
    os.replace(unfinished, path)


def check(old, rows, days):
    """Return a list of problems. An empty list means the new data is safe to use."""
    problems = []
    if len(rows) < len(old["rows"]) * 0.95:
        problems.append(f"serious crashes fell from {len(old['rows'])} to {len(rows)}")
    if sum(days.values()) < sum(old["days"].values()) * 0.95:
        problems.append(f"all crashes fell from {sum(old['days'].values())} to {sum(days.values())}")
    if not days or max(days) < max(old["days"]):
        problems.append("the newest crash is older than the one we already have")
    return problems


def main():
    text = DATA_JS.read_text(encoding="utf-8")
    start = text.index("{")
    old = json.loads(text[start:].rstrip().rstrip(";"))
    rows, days = read_crashes(DATABASE, old["fields"])
    problems = check(old, rows, days)
    if problems:
        print("FAILED: " + "; ".join(problems) + "\nThe old dashboard data was kept.")
        return 1
    crashes = all_crashes(DATABASE, old["fields"])
    if not CRASHES_CSV.exists() or CRASHES_CSV.read_text(encoding="utf-8") != crashes:
        replace(CRASHES_CSV, crashes)
        print("The copy for the chat was updated.")
    try:
        rain = download_rain()
        if len(rain) < len(old["rain"]):
            raise ValueError("some days are missing")
    except Exception as error:  # rain is an extra, so a problem there should not hold back the crashes
        print(f"Rain was not updated: {error}")
        rain = old["rain"]

    if (rows, days, rain) == (old["rows"], old["days"], old["rain"]):
        print("Nothing changed for the dashboard.")
        return 0
    new = {**old, "rows": rows, "days": days, "rain": rain, "saved": date.today().isoformat(),
           "savedOnce": old.get("savedOnce", old["saved"])}  # the date of the parts that stay as they are
    replace(DATA_JS, text[:start] + json.dumps(new, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"OK. {len(rows):,} serious crashes, newest record {max(days)}, rain to {max(rain)}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
