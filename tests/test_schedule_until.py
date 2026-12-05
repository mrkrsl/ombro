"""Schedules with an end date (`until`): one-offs, and repeats that stop after a set day."""

from __future__ import annotations

import os
from datetime import date, datetime

import pytest

from ombro import cron as cronmod
from ombro import jobs, mdfile, schedules, views
from ombro.settings import SetupError
from test_schedules import LONG_AGO, home, index_lines, tick, ts  # noqa: F401 (home is a fixture)


def add(home, name="once", cron="0 14 5 12 *", until=date(2026, 12, 5), mtime=LONG_AGO):
    path = schedules.write_schedule(home, name, cron, "teapots", True, until=until)
    os.utime(path, (mtime, mtime))
    return path


# ---------------------------------------------------------------------------
# words


def test_a_one_off_in_words():
    c = cronmod.parse("0 14 5 12 *")
    today = date(2026, 12, 1)
    assert cronmod.is_once(c, date(2026, 12, 5))
    assert not cronmod.is_once(c, None) and not cronmod.is_once(c, date(2026, 12, 6))
    assert cronmod.day_words(date(2026, 12, 5), today) == "Sat 5 Dec"
    assert cronmod.day_words(date(2027, 1, 4), today) == "Mon 4 Jan 2027"


def test_a_repeat_with_an_end_in_words():
    c = cronmod.parse("0 10 * * *")
    end = date.today()
    assert cronmod.describe(c, end) == f"Runs every day at 10am, until {cronmod.day_words(end)}"
    assert cronmod.in_words(c, end) == f"every day at 10am until {cronmod.day_words(end)}"
    assert cronmod.in_words(cronmod.parse("0 14 5 12 *"), date(date.today().year, 12, 5)).startswith("once, at 2pm on ")
    assert cronmod.describe(c) == "Runs every day at 10am"


def test_next_slots_stop_at_the_end_date():
    c = cronmod.parse("0 10 * * *")
    nxt = cronmod.next_slots(c, datetime(2026, 12, 5, 11, 0), 10, until=date(2026, 12, 8))
    assert nxt == [datetime(2026, 12, d, 10, 0) for d in (6, 7, 8)]
    once = cronmod.parse("0 14 5 12 *")
    assert cronmod.next_slots(once, datetime(2026, 12, 5, 9, 0), 3, until=date(2026, 12, 5)) == [
        datetime(2026, 12, 5, 14, 0)
    ]
    assert cronmod.next_slots(once, datetime(2026, 12, 5, 15, 0), 3, until=date(2026, 12, 5)) == []


# ---------------------------------------------------------------------------
# the file


def test_until_is_read_and_checked(home):
    path = add(home)
    s = schedules.load_schedule(home, path)
    assert s.error is None and s.until == date(2026, 12, 5)
    assert mdfile.read(path)[0]["until"] == "2026-12-05"
    meta, body = mdfile.read(path)
    meta["until"] = "next tuesday"
    mdfile.write(path, meta, body)
    assert "until must be a date" in schedules.load_schedule(home, path).error
    # A bare YAML date reads as a date too.
    path.write_text(path.read_text().replace("until: next tuesday", "until: 2026-12-08"))
    assert schedules.load_schedule(home, path).until == date(2026, 12, 8)


def test_a_new_schedule_must_have_a_slot_before_its_end(home):
    with pytest.raises(SetupError, match="never run"):
        schedules.add_schedule(home, "past", "teapots", "0 14 5 12 *", until="2020-12-05")
    path = schedules.add_schedule(home, "future", "teapots", "0 9 * * *", until="2099-01-01")
    assert schedules.load_schedule(home, path).until == date(2099, 1, 1)


def test_set_timing_sets_keeps_and_clears_the_end(home):
    path = schedules.add_schedule(home, "daily", "teapots", "0 9 * * *", until="2099-01-01")
    schedules.set_timing(path, "0 10 * * *")
    assert schedules.load_schedule(home, path).until == date(2099, 1, 1)
    schedules.set_timing(path, "0 10 * * *", "2099-02-01")
    assert schedules.load_schedule(home, path).until == date(2099, 2, 1)
    schedules.set_timing(path, "0 10 * * *", None)
    assert schedules.load_schedule(home, path).until is None
    with pytest.raises(SetupError):
        schedules.set_timing(path, "0 10 * * *", "2020-01-01")
    assert schedules.load_schedule(home, path).until is None  # nothing changed


# ---------------------------------------------------------------------------
# the tick


def test_a_one_off_runs_once_and_not_the_next_year(home):
    add(home)
    tick(home, ts(2026, 12, 5, 13, 55))
    r = tick(home, ts(2026, 12, 5, 14, 0, 10))
    assert len(r.started) == 1 and jobs.read_job(r.started[0])[0]["due"] == "2026-12-05T14:00"
    tick(home, ts(2027, 12, 5, 13, 55))
    assert not tick(home, ts(2027, 12, 5, 14, 0, 10)).started


def test_a_repeat_stops_after_its_last_day(home):
    add(home, "week", "0 10 * * *", date(2026, 12, 7))
    started = []
    for d in range(5, 10):
        tick(home, ts(2026, 12, d, 9, 59))
        new = tick(home, ts(2026, 12, d, 10, 0, 10)).started
        for p in new:
            jobs.update_job(p, status="completed")
        started += new
    assert [jobs.read_job(p)[0]["due"] for p in started] == [f"2026-12-0{d}T10:00" for d in (5, 6, 7)]


def test_a_missed_one_off_is_noted_and_never_fires_later(home):
    add(home)
    tick(home, ts(2026, 12, 5, 13, 0))
    r = tick(home, ts(2026, 12, 5, 16, 0))  # asleep through 2pm
    assert not r.started
    [line] = index_lines(home)
    assert "schedule:once@2026-12-05T14:00 · missed" in line
    tick(home, ts(2027, 12, 5, 13, 55))
    assert not tick(home, ts(2027, 12, 5, 14, 0, 10)).started


def test_the_scheduled_page_shows_an_ended_schedule(home):
    add(home, "old", "0 14 5 12 *", date(2020, 12, 5))
    add(home, "later", "0 9 * * *", date(2099, 1, 1))
    rows = {r["name"]: r for r in views.schedule_list(home)}
    assert rows["old"]["ended"] is True and rows["old"]["next"] is None and rows["old"]["until"] == "2020-12-05"
    assert rows["old"]["when"].startswith("Runs once, at 2pm on ")
    assert rows["later"]["ended"] is False and rows["later"]["next"]
    assert rows["later"]["when"].startswith("Runs every day at 9am, until ")
