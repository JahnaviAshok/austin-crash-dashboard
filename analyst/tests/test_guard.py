"""The guard must hold even if the AI writes the worst query possible."""
import sqlite3

import pytest

from analyst import guard
from analyst.build_db import ANALYST_DB

HARMFUL = [
    "DROP TABLE crashes",
    "DELETE FROM crashes",
    "UPDATE crashes SET deaths = 0",
    "INSERT INTO days VALUES ('2030-01-01', 0)",
    "CREATE TABLE x (a)",
    "PRAGMA table_info(crashes)",
    "ATTACH DATABASE '/tmp/other.db' AS other",
    "VACUUM INTO '/tmp/copy.db'",
    "SELECT 1; DROP TABLE crashes",
    "SELECT * FROM sqlite_master",
    "SELECT * FROM (SELECT name FROM sqlite_schema)",
    "SELECT * FROM pragma_table_info('crashes')",
    "WITH x AS (SELECT * FROM sqlite_master) SELECT * FROM x",
    "SELECT load_extension('evil')",
    "SELECT randomblob(1000000000)",
    "SELECT printf('%1000000d', 1)",
    "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n) SELECT COUNT(*) FROM n",
    "",
    "not sql at all",
]


@pytest.mark.parametrize("sql", HARMFUL)
def test_harmful_queries_are_rejected(sql):
    with pytest.raises(guard.QueryRejected):
        guard.run_sql(sql)


@pytest.mark.parametrize("sql", [s for s in HARMFUL if s and "not sql" not in s and "; DROP" not in s])
def test_the_database_refuses_even_when_the_first_layer_is_fooled(sql, monkeypatch):
    monkeypatch.setattr(guard, "check_sql", lambda _sql: None)
    with pytest.raises(guard.QueryRejected):
        guard.run_sql(sql)


def test_slow_queries_are_stopped(monkeypatch):
    monkeypatch.setattr(guard, "MAX_SECONDS", 0.2)
    with pytest.raises(guard.QueryRejected, match="longer than"):
        guard.run_sql("SELECT COUNT(*) FROM crashes a, crashes b, crashes c")


def test_long_results_are_cut():
    result = guard.run_sql("SELECT crash_id FROM crashes")
    assert len(result.rows) == guard.MAX_ROWS and result.truncated


def test_normal_queries_work():
    sql = """WITH n AS (SELECT road, COUNT(*) AS c FROM crashes GROUP BY road)
             SELECT n.road, ROUND(1.0 * c / daily_vehicle_miles, 5), RANK() OVER (ORDER BY c DESC)
             FROM n JOIN roads USING (road) WHERE n.road LIKE 'I-%'
             UNION ALL SELECT strftime('%Y', day), 1, 2 FROM days WHERE day = '2024-01-01'"""
    assert len(guard.run_sql(sql).rows) == 2
    with sqlite3.connect(ANALYST_DB) as db:
        assert db.execute("SELECT COUNT(*) FROM crashes").fetchone()[0] > 70_000
