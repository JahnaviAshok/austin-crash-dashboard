"""The daily job must never replace good data with bad data."""
import io
import json
import shutil
import sys
import urllib.error

import pytest

from analyst import build_db

sys.path.insert(0, str(build_db.ROOT / "pipeline"))  # these scripts are run on their own, not as a package
import download
import update_dashboard as job


@pytest.fixture
def page(tmp_path, monkeypatch):
    """A copy of data.js to work on, and no internet."""
    copy = tmp_path / "data.js"
    shutil.copy(job.DATA_JS, copy)
    monkeypatch.setattr(job, "DATA_JS", copy)
    monkeypatch.setattr(job, "CRASHES_CSV", tmp_path / "crashes.csv")
    monkeypatch.setattr(build_db, "DASHBOARD_DATA", copy)
    saved = build_db.dashboard_data()
    monkeypatch.setattr(job, "download_rain", lambda: {**saved["rain"], "2030-01-01": 0.5})
    return copy


def save(page, data):
    page.write_text("window.SAVED = " + json.dumps(data) + ";\n", encoding="utf-8")


def test_new_crashes_and_rain_are_saved_and_the_rest_is_kept(page):
    old = build_db.dashboard_data()
    save(page, {**old, "rows": old["rows"][:-5], "saved": "2026-01-01", "savedOnce": "2025-01-01"})
    assert job.main() == 0
    new = build_db.dashboard_data()
    assert len(new["rows"]) >= len(old["rows"]) and new["rain"]["2030-01-01"] == 0.5
    assert new["saved"] > "2026-01-01" and new["savedOnce"] == "2025-01-01"
    assert all(new[key] == old[key] for key in ("fields", "hospitals", "miles", "roadRules", "where", "whereSerious"))


def test_a_second_run_changes_nothing(page):
    job.main()
    before = page.read_bytes()
    assert job.main() == 0 and page.read_bytes() == before


@pytest.mark.parametrize("change", [
    lambda old: {"rows": old["rows"] * 2},                    # half of the serious crashes are gone
    lambda old: {"days": {**old["days"], "2020-12-31": 10_000}},  # many other crashes are gone
    lambda old: {"days": {**old["days"], "2031-01-01": 1}},   # the download is older than what we have
])
def test_bad_data_is_refused(page, change):
    old = build_db.dashboard_data()
    save(page, {**old, **change(old)})
    before = page.read_bytes()
    assert job.main() == 1 and page.read_bytes() == before and not job.CRASHES_CSV.exists()


def test_a_rain_problem_does_not_hold_back_the_crashes(page, monkeypatch):
    old = build_db.dashboard_data()
    save(page, {**old, "rows": old["rows"][:-5]})
    monkeypatch.setattr(job, "download_rain", lambda: 1 / 0)
    assert job.main() == 0
    assert len(build_db.dashboard_data()["rows"]) >= len(old["rows"]) and build_db.dashboard_data()["rain"] == old["rain"]


def test_the_chat_database_refuses_a_small_download(page, tmp_path):
    old = build_db.dashboard_data()
    save(page, {**old, "days": {**old["days"], "2020-12-31": 10_000}})
    with pytest.raises(ValueError, match="Only"):
        build_db.build(out_path=tmp_path / "analyst.db")
    assert not (tmp_path / "analyst.db").exists()


def answers(monkeypatch, *replies):
    """Pretend to be a website that gives these replies in turn. Returns the list of waits."""
    replies, waits = iter(replies), []
    def urlopen(url, timeout):
        reply = next(replies)
        if isinstance(reply, int):
            raise urllib.error.HTTPError(url, reply, "Problem", {}, None)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(reply)
    monkeypatch.setattr(download.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(download.time, "sleep", waits.append)
    return waits


def test_a_short_outage_is_waited_out(monkeypatch):
    waits = answers(monkeypatch, 503, 429, ConnectionResetError("lost"), b"data")
    assert download.fetch("https://city.example/x") == "data" and waits == [5, 15, 45]


def test_a_long_outage_names_the_site(monkeypatch):
    waits = answers(monkeypatch, *[503] * 5)
    with pytest.raises(RuntimeError, match="city.example did not answer after 5 tries.*503"):
        download.fetch("https://city.example/x")
    assert len(waits) == 4


def test_a_refusal_is_not_repeated(monkeypatch):
    waits = answers(monkeypatch, 404)
    with pytest.raises(RuntimeError, match="city.example refused"):
        download.fetch("https://city.example/x")
    assert waits == []
