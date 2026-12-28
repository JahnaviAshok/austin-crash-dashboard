"""Recount the crashes with plain Python from the city's raw table, so one mistake cannot hide in both places."""
import sqlite3
from collections import Counter

import pytest

from analyst.build_db import ANALYST_DB, RAW_DB, dashboard_data, find_road
from analyst.evals.questions import QUESTIONS
from analyst.guard import run_sql


@pytest.fixture(scope="module")
def raw():
    db = sqlite3.connect(RAW_DB)
    db.row_factory = sqlite3.Row
    rows = [dict(row) for row in db.execute("SELECT * FROM crashes")]
    for row in rows:
        row["serious"] = row["death_cnt"] > 0 or row["sus_serious_injry_cnt"] > 0
        row["hour"] = int(row["crash_timestamp_ct"][11:13])
        row["year"] = row["crash_timestamp_ct"][:4]
    return rows


def known(id):
    question = next(q for q in QUESTIONS if q["id"] == id)
    return run_sql(question["sql"][0]).rows


def test_every_crash_is_kept(raw):
    assert run_sql("SELECT COUNT(*), SUM(deaths), SUM(serious_injuries) FROM crashes").rows == [
        [len(raw), sum(r["death_cnt"] for r in raw), sum(r["sus_serious_injry_cnt"] for r in raw)]]


def test_known_answers_match_a_recount(raw):
    serious = [r for r in raw if r["serious"]]
    assert known("e1") == [[sum(r["year"] == "2023" for r in raw)]]
    assert known("e4") == [[sum(r["pedestrian_death_count"] for r in raw)]]
    assert known("e10") == [[sum(r["year"] == "2025" and (r["hour"] >= 21 or r["hour"] <= 5) for r in raw)]]
    early = [r for r in raw if r["hour"] in (0, 1, 2)]
    assert known("m3")[0][0] == pytest.approx(100 * sum(r["serious"] for r in early) / len(early))
    assert known("m6") == [list(Counter(r["hour"] for r in serious).most_common(1)[0])]
    last = max(r["crash_timestamp_ct"] for r in raw)[5:10]
    to_date = Counter(r["year"] for r in serious if r["crash_timestamp_ct"][5:10] <= last)
    assert known("h3") == [[to_date["2026"], to_date["2025"]]]
    places = Counter(r["location_id"] for r in serious if r["location_id"])
    assert known("h8") == [[sum(n >= 5 for n in places.values())]]


def test_road_names_are_tidied():
    rules = dashboard_data()["roadRules"]
    assert find_road("N IH 35 SVRD SB", None, 30.2, rules) == "I-35"
    assert find_road("NOT REPORTED", "9300 N LAMAR BLVD", 30.3, rules) == "Lamar Blvd"
    assert find_road("US 290 HWY", None, 30.32, rules) == "US 290 East"
    assert find_road("US 290 HWY", None, 30.22, rules) == "Ben White / SH 71"
    assert find_road("CROMWELL CIR", None, 30.2, rules) == "Other road"


def test_joining_roads_or_days_never_counts_a_crash_twice():
    db = sqlite3.connect(ANALYST_DB)
    for table, key in (("roads", "road"), ("days", "day")):
        assert db.execute(f"SELECT COUNT(*) - COUNT(DISTINCT {key}) FROM {table}").fetchone()[0] == 0
