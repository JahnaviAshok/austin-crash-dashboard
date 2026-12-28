"""The only way to run SQL in this project. Every rule here is enforced by code, not by a prompt.

An AI model can be talked into anything, so we assume it will one day write a harmful query.
Layer 1 reads the query and gives a clear error the SQL agent can learn from.
Layer 2 is the database itself refusing, in case layer 1 is ever fooled.
"""
import sqlite3
import time
from dataclasses import dataclass

import sqlglot
from sqlglot import exp

from .build_db import ANALYST_DB

ALLOWED_TABLES = {"crashes", "roads", "days"}
ALLOWED_FUNCTIONS = {
    "count", "sum", "total", "avg", "min", "max", "round", "abs", "coalesce", "ifnull", "nullif", "iif",
    "date", "strftime", "julianday", "substr", "substring", "lower", "upper", "trim", "length", "like", "instr", "replace",
    "row_number", "rank", "dense_rank", "ntile", "lag", "lead", "first_value", "last_value", "sqrt", "floor", "ceil",
}
MAX_ROWS = 100
MAX_SECONDS = 3
MAX_SQL_LENGTH = 4000


class QueryRejected(Exception):
    """The query broke a rule or failed to run. The message is safe to show and to send back to the SQL agent."""


@dataclass
class Result:
    columns: list
    rows: list
    truncated: bool  # True when there were more than MAX_ROWS rows


def check_sql(sql):
    """Layer 1: allow one SELECT that reads only our tables."""
    if len(sql) > MAX_SQL_LENGTH:
        raise QueryRejected(f"The query is longer than {MAX_SQL_LENGTH} characters.")
    try:
        statements = [s for s in sqlglot.parse(sql, read="sqlite") if s is not None]
    except sqlglot.errors.SqlglotError as error:
        raise QueryRejected(f"The query is not valid SQL: {str(error).splitlines()[0][:200]}") from None
    if len(statements) != 1:
        raise QueryRejected("Send exactly one statement.")
    query = statements[0]
    if not isinstance(query, exp.Query):
        raise QueryRejected("Only SELECT queries are allowed.")
    named_here = {cte.alias.lower() for cte in query.find_all(exp.CTE)}
    unknown = {table.name.lower() for table in query.find_all(exp.Table)} - ALLOWED_TABLES - named_here
    if unknown:
        raise QueryRejected(f"Unknown table: {', '.join(sorted(unknown))}. Use only {', '.join(sorted(ALLOWED_TABLES))}.")


def _database_rules(action, name, detail, _database, _trigger):
    """Layer 2: SQLite calls this for everything a query tries to do. Anything not listed is denied."""
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and name in ALLOWED_TABLES:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and detail.lower() in ALLOWED_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def run_sql(sql, path=ANALYST_DB):
    """Check a query, run it on a read-only connection with limits, and return a Result."""
    check_sql(sql)
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)  # mode=ro: this connection cannot write
    try:
        db.set_authorizer(_database_rules)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 100_000)  # no giant strings that fill the memory
        stop_at = time.monotonic() + MAX_SECONDS
        db.set_progress_handler(lambda: time.monotonic() > stop_at, 10_000)  # True stops the query
        cursor = db.execute(sql)
        rows = cursor.fetchmany(MAX_ROWS + 1)
        columns = [column[0] for column in cursor.description]
    except sqlite3.Error as error:
        message = str(error)
        if message == "interrupted":
            message = f"The query took longer than {MAX_SECONDS} seconds. Make it simpler."
        elif message == "not authorized":
            message = "The query uses something that is not allowed. Use simple SELECTs and common functions."
        raise QueryRejected(message) from None
    finally:
        db.close()
    return Result(columns, [list(row) for row in rows[:MAX_ROWS]], len(rows) > MAX_ROWS)
