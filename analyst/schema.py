"""What the AI is told about the data, and the warnings shown with every answer."""
import re
import sqlite3
from functools import lru_cache

from .build_db import ANALYST_DB

DATA_GUIDE = """\
You help answer questions about road crashes in Austin, Texas, using a SQLite database.
The data covers crashes reported to the city from {first} to {last}.

TABLE crashes: one row per crash
  crash_id         unique id
  crash_date       text, 'YYYY-MM-DD'
  year, month      integers (month 1-12)
  weekday          'Mon' to 'Sun'
  hour             0-23, local time
  is_weekend       1 for Saturday and Sunday, else 0
  is_night         1 from 9 pm to 5:59 am, else 0
  road             tidy road name. One of: {roads}.
                   'Other road' is every road without its own name here. It is not one road, so leave it out of rankings.
  address          the block or intersection as reported, in capitals
  location_id      the intersection or road section. Can be NULL. Use it to group crashes at the same place.
  latitude, longitude
  deaths           people killed in the crash
  serious_injuries people seriously injured in the crash
  is_serious       1 if anyone was killed or seriously injured, else 0
  is_fatal         1 if anyone was killed, else 0
  <mode>_deaths and <mode>_serious_injuries: the people harmed, split by how they were travelling.
                   <mode> is motor_vehicle, pedestrian, motorcycle, bicycle, micromobility (e-scooters) or other.

TABLE roads: traffic, for the busiest named roads only
  road                 same names as crashes.road
  daily_vehicle_miles  miles driven on that road by all vehicles in an average day

TABLE days: one row for every calendar day in the data
  day          'YYYY-MM-DD', joins to crashes.crash_date
  rain_inches  rain at Austin airport that day. NULL if there was no reading. A rainy day has 0.01 or more.

HOW TO MEASURE THINGS
  A "serious crash" is a crash with is_serious = 1. Count crashes with COUNT(*), and people with SUM(deaths).
  "Dangerous", with nothing else said, means the number of serious crashes. Say so when you use this meaning.
  Share of crashes that are serious = 100.0 * SUM(is_serious) / COUNT(*).
  Serious crashes per 100 million miles driven on a road
    = 100000000.0 * serious crashes / (daily_vehicle_miles * number of days in the period, counted from the days table).
  {last_year} is not complete: it stops at {last}. To compare it with other years, use the same dates in each year.
  Daily averages must divide by days from the days table, because some days can have no crashes.

NOT IN THE DATA: causes, alcohol or drugs, speed or speed limits, driver age or names, vehicle makes, hospital
outcomes, road or weather conditions at the moment of the crash, traffic on small roads, other cities, anything
before {first}, and the future. Minor injuries are not counted separately.
"""


@lru_cache
def facts(path=ANALYST_DB):
    """A few facts read from the database, so the guide is never out of date."""
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    first, last, count = db.execute("SELECT MIN(crash_date), MAX(crash_date), COUNT(*) FROM crashes").fetchone()
    roads = [row[0] for row in db.execute("SELECT DISTINCT road FROM crashes ORDER BY road")]
    db.close()
    return {"first": first, "last": last, "last_year": last[:4], "crashes": count, "roads": roads}


def data_guide(path=ANALYST_DB):
    known = facts(path)
    return DATA_GUIDE.format(**{**known, "roads": ", ".join(known["roads"])})


def leaves_out(year, sql):
    """True when a query is clearly limited to other years. When in doubt it says False, so the reader gets the warning."""
    text = sql.lower()
    limited = re.search(r"\b(where|and)\s+(\w+\.)?(year\s*(=|in\s*\()\s*\d|crash_date\s+(like|between)\s+'\d)", text)
    simple = text.count("select") == 1 and not re.search(r"\b(or|not|case)\b", text)
    return bool(limited and simple and year not in text)


def caveats(sql, path=ANALYST_DB):
    """Warnings the reader needs, chosen by simple rules. Code decides these, so the AI cannot forget one."""
    known, text = facts(path), sql.lower()
    notes = [f"Data runs to {known['last']}. The city adds some reports late, so the newest weeks can still rise."]
    if ("year" in text or "crash_date" in text) and not leaves_out(known["last_year"], sql):
        notes.append(f"{known['last_year']} is a part year.")
    if "is_night" in text:
        notes.append("Night means 9 pm to 6 am.")
    if "daily_vehicle_miles" in text:
        notes.append("Traffic is an average day's estimate for vehicles only, and covers only the busiest roads.")
    if "rain_inches" in text:
        notes.append("Rain is a daily total at the airport. It does not show whether the road was wet at the time of a crash.")
    if "road" in text:
        notes.append("Road names are tidied from police reports. Service roads count as part of the main road.")
    return notes
