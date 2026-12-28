"""Build the small, clean database the AI analyst is allowed to read.

Run it with:  python -m analyst.build_db        (after python pipeline/pipeline.py)

The city's raw table is hard to query: police spell the same road many ways, and there is no
"hour" or "is_night" column. Fixing that here, once, means the AI never has to guess it.
Road names, traffic and rain come from the same saved file the dashboard uses, so both agree.
If the download has far fewer crashes than that file, the build stops, so a bad day cannot replace good data.
"""
import json
import os
import sqlite3
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW_DB = ROOT / "data" / "austin_crashes.db"
ANALYST_DB = ROOT / "data" / "analyst.db"
DASHBOARD_DATA = ROOT / "assets" / "data.js"

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MODES = ["motor_vehicle", "pedestrian", "motorcycle", "bicycle", "micromobility", "other"]
MODE_COLUMNS = [f"{mode}_{harm}" for mode in MODES for harm in ("deaths", "serious_injuries")]

TABLES = f"""
CREATE TABLE crashes (
    crash_id INTEGER PRIMARY KEY, crash_date TEXT, year INTEGER, month INTEGER, weekday TEXT, hour INTEGER,
    is_weekend INTEGER, is_night INTEGER, road TEXT, address TEXT, location_id TEXT, latitude REAL, longitude REAL,
    deaths INTEGER, serious_injuries INTEGER, is_serious INTEGER, is_fatal INTEGER,
    {", ".join(column + " INTEGER" for column in MODE_COLUMNS)}
);
CREATE TABLE roads (road TEXT PRIMARY KEY, daily_vehicle_miles INTEGER);
CREATE TABLE days (day TEXT PRIMARY KEY, rain_inches REAL);
"""


def dashboard_data():
    """data.js is JavaScript that holds one JSON object. Return that object."""
    text = DASHBOARD_DATA.read_text(encoding="utf-8")
    return json.loads(text[text.index("{"):].rstrip().rstrip(";"))


def find_road(street, address, latitude, rules):
    """Turn a police spelling such as 'N IH 35 SVRD SB' into one name, 'I-35'. Same rules as assets/app.js."""
    reported = (address or "").split(" & ")[0] if not street or street == "NOT REPORTED" else street
    text = f" {reported.upper()} "
    if " 290 " in text:  # US 290 shares its road with SH 71 in the south of the city
        return "US 290 East" if latitude is not None and latitude > 30.28 else "Ben White / SH 71"
    return next((name for spelling, name in rules if spelling in text), "Other road")


def clean(row, rules):
    """One raw crash in, one tidy crash out, in the order of the crashes table."""
    when = row["crash_timestamp_ct"]
    day, hour = date.fromisoformat(when[:10]), int(when[11:13])
    deaths, injuries = row["death_cnt"], row["sus_serious_injry_cnt"]
    people = [row[f"{mode}_{harm}"] or 0 for mode in MODES for harm in ("death_count", "serious_injury_count")]
    return [
        row["id"], day.isoformat(), day.year, day.month, WEEKDAYS[day.weekday()], hour,
        int(day.weekday() >= 5), int(hour >= 21 or hour < 6),
        find_road(row["rpt_street_name"], row["address_display"], row["latitude"], rules),
        row["address_display"], row["location_id"], row["latitude"], row["longitude"],
        deaths, injuries, int(deaths > 0 or injuries > 0), int(deaths > 0), *people,
    ]


def build(raw_path=RAW_DB, out_path=ANALYST_DB):
    saved = dashboard_data()
    raw = sqlite3.connect(f"{raw_path.as_uri()}?mode=ro", uri=True)
    raw.row_factory = sqlite3.Row
    crashes = [clean(row, saved["roadRules"]) for row in raw.execute("SELECT * FROM crashes")]
    raw.close()
    expected = sum(saved["days"].values())
    if len(crashes) < expected * 0.95:
        raise ValueError(f"Only {len(crashes):,} crashes were downloaded, but the dashboard already has {expected:,}.")

    first, last = (date.fromisoformat(pick(c[1] for c in crashes)) for pick in (min, max))
    calendar = [(first + timedelta(n)).isoformat() for n in range((last - first).days + 1)]

    unfinished = f"{out_path}.tmp"  # the old file stays in use until the new one is complete
    Path(unfinished).unlink(missing_ok=True)
    db = sqlite3.connect(unfinished)
    db.executescript(TABLES)
    db.executemany(f"INSERT INTO crashes VALUES ({', '.join('?' * len(crashes[0]))})", crashes)
    db.executemany("INSERT INTO roads VALUES (?, ?)", saved["miles"].items())
    db.executemany("INSERT INTO days VALUES (?, ?)", ((day, saved["rain"].get(day)) for day in calendar))
    db.commit()
    db.close()
    os.replace(unfinished, out_path)
    return len(crashes), last.isoformat()


if __name__ == "__main__":
    count, newest = build()
    print(f"OK. {count:,} crashes, newest {newest}, saved in {ANALYST_DB}")
