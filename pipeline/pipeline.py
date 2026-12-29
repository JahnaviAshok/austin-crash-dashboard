"""Download Austin crash records, check them, and save them in a SQLite database.

Run it with:  python pipeline.py
It needs Python 3.8 or newer and nothing else.
Add --saved to load the copy in pipeline/crashes.csv instead of downloading. The live version of CrashLens does that.

Steps: download -> load into a staging table -> check -> replace the live table -> write files for Power BI
If a check fails, the live table and the Power BI files stay as they were.
"""
import csv
import io
import os
import sqlite3
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path

from download import fetch

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
DATABASE = DATA / "austin_crashes.db"
SAVED = HERE / "crashes.csv"  # the daily job keeps this copy up to date

URL = "https://data.austintexas.gov/resource/y2wy-tgr5.csv"
MODES = ["motor_vehicle", "pedestrian", "motorcycle", "bicycle", "micromobility", "other"]
MODE_COLUMNS = [f"{mode}_{harm}" for mode in MODES for harm in ("death_count", "serious_injury_count")]
COLUMNS = ["id", "crash_timestamp_ct", "latitude", "longitude", "death_cnt", "sus_serious_injry_cnt",
           "rpt_street_name", "address_display", "location_id"] + MODE_COLUMNS
TEXT_COLUMNS = {"crash_timestamp_ct", "rpt_street_name", "address_display", "location_id"}


def download():
    """Ask the city for every crash since 2021. Returns a list of rows."""
    query = urllib.parse.urlencode({
        "$select": ",".join(COLUMNS),
        "$where": "crash_timestamp_ct >= '2021-01-01T00:00:00' AND is_deleted = false AND is_temp_record = false",
        "$order": "id",
        "$limit": "500000",
    })
    return list(csv.DictReader(io.StringIO(fetch(f"{URL}?{query}"))))


def read_saved():
    """Read the same rows from the copy in this folder."""
    with open(SAVED, newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def load_staging(db, rows):
    """Put the new rows in a separate table, so they can be checked before anyone uses them."""
    kinds = {"latitude": "REAL", "longitude": "REAL"}
    columns = ", ".join(f"{c} {'TEXT' if c in TEXT_COLUMNS else kinds.get(c, 'INTEGER')}" for c in COLUMNS)
    db.execute("DROP TABLE IF EXISTS staging")
    db.execute(f"CREATE TABLE staging ({columns})")
    marks = ", ".join("?" for _ in COLUMNS)
    db.executemany(f"INSERT INTO staging VALUES ({marks})", ([row[c] or None for c in COLUMNS] for row in rows))


def check(db):
    """Return a list of problems. An empty list means the data is safe to use."""
    one = lambda sql: db.execute(sql).fetchone()[0]
    new_rows = one("SELECT COUNT(*) FROM staging")
    has_live = one("SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'crashes'")
    old_rows = one("SELECT COUNT(*) FROM crashes") if has_live else 0
    problems = []
    if new_rows == 0:
        return ["the download was empty"]
    if new_rows < old_rows * 0.95:
        problems.append(f"rows fell from {old_rows} to {new_rows}")
    if one("SELECT COUNT(*) - COUNT(DISTINCT id) FROM staging"):
        problems.append("some crash ids are missing or repeated")
    if one("SELECT COUNT(*) FROM staging WHERE crash_timestamp_ct IS NULL OR crash_timestamp_ct > datetime('now', '+1 day')"):
        problems.append("some dates are missing or in the future")
    if one("SELECT COUNT(*) FROM staging WHERE death_cnt IS NULL OR death_cnt < 0 OR sus_serious_injry_cnt IS NULL OR sus_serious_injry_cnt < 0"):
        problems.append("some death or injury counts are missing or negative")
    outside = one("SELECT COUNT(*) FROM staging WHERE latitude IS NULL OR latitude NOT BETWEEN 30.0 AND 30.7 OR longitude NOT BETWEEN -98.2 AND -97.3")
    if outside > new_rows * 0.01:
        problems.append(f"{outside} crashes have no location or are far outside Austin")
    return problems


def publish(db):
    """Swap the checked rows in, rebuild the views, and write the files Power BI reads."""
    db.execute("DROP VIEW IF EXISTS serious_crashes")
    db.execute("DROP TABLE IF EXISTS crashes")
    db.execute("ALTER TABLE staging RENAME TO crashes")
    db.execute((HERE / "views.sql").read_text(encoding="utf-8"))

    files = {
        "crashes": f"SELECT {', '.join(COLUMNS[:9])} FROM crashes ORDER BY id",
        "people_harmed": f"SELECT id, {', '.join(MODE_COLUMNS)} FROM serious_crashes ORDER BY id",
        "places": "SELECT location_id, address_display, latitude, longitude FROM serious_crashes "
                  "WHERE location_id IS NOT NULL ORDER BY location_id, id",
    }
    for name, sql in files.items():
        cursor = db.execute(sql)
        with open(DATA / f"{name}.tmp", "w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(column[0] for column in cursor.description)
            writer.writerows(cursor)
    for name in files:  # replace the old files only after every new one is complete
        os.replace(DATA / f"{name}.tmp", DATA / f"{name}.csv")


def main():
    DATA.mkdir(exist_ok=True)
    db = sqlite3.connect(DATABASE, isolation_level=None)
    db.execute("CREATE TABLE IF NOT EXISTS load_log (run_at TEXT, rows_loaded INTEGER, newest_crash TEXT, result TEXT)")
    rows, newest, result = [], None, "OK"
    try:
        rows = read_saved() if "--saved" in sys.argv else download()
        db.execute("BEGIN")  # nothing below is kept unless every step works
        load_staging(db, rows)
        problems = check(db)
        if problems:
            raise ValueError("; ".join(problems))
        publish(db)
        newest = db.execute("SELECT MAX(crash_timestamp_ct) FROM crashes").fetchone()[0]
        db.execute("COMMIT")
    except Exception as error:
        if db.in_transaction:
            db.execute("ROLLBACK")
        result = f"FAILED: {error}"

    now = datetime.now().isoformat(sep=" ", timespec="seconds")
    db.execute("INSERT INTO load_log VALUES (?, ?, ?, ?)", (now, len(rows), newest, result))
    db.close()
    if result != "OK":
        print(result + "\nThe old data in the database was kept.")
        return 1
    print(f"OK. Saved {len(rows):,} crashes. Newest crash: {newest[:10]}. Now click Refresh in Power BI.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
