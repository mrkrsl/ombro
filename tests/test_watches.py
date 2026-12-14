"""Watches: calendars read (ICS and Composio), looked at with no model, judged by the cheap model
only when something is found, and alerts raised in the Inbox. Invented calendars; no network."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ombro import calendars, inbox, mdfile, schedules, watches
from ombro.client import ModelReply, ToolCall, Usage
from ombro.settings import set_proactivity

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


def ics(*events: str) -> bytes:
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//invented//EN\r\n" + "".join(events) + "END:VCALENDAR\r\n"
    ).encode()


def vevent(uid, start, end, summary, location="", extra=""):
    loc = f"LOCATION:{location}\r\n" if location else ""
    return (
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART:{start}\r\nDTEND:{end}\r\nSUMMARY:{summary}\r\n{loc}{extra}"
        "END:VEVENT\r\n"
    )


class Feed:
    """The calendar's server: what it serves now, and the requests it saw."""

    def __init__(self, body: bytes):
        self.body = body
        self.seen: list[dict] = []

    def __call__(self, url, headers):
        self.seen.append(headers)
        if headers.get("If-None-Match") == f'"{hash(self.body)}"':
            return 304, b"", {}
        return 200, self.body, {"ETag": f'"{hash(self.body)}"'}


@pytest.fixture
def feed(home, monkeypatch):
    f = Feed(ics(vevent("a1", "20261214T150000Z", "20261214T160000Z", "Dentist", "12 High Street, Bristol")))
    monkeypatch.setattr(calendars, "_http_get", f)
    calendars.add_link(home, "webcal://calendar.example/private-abc/basic.ics", "personal")
    return f


class Judge:
    """The cheap model: alerts on everything, unless told which keys to ignore."""

    def __init__(self, ignore=(), urgency="today"):
        self.calls: list[list[dict]] = []
        self.ignore = ignore
        self.urgency = urgency

    def __call__(self, spec):
        return self

    def complete(self, messages, *, tools=None, max_output_tokens, timeout, on_delta=None):
        self.calls.append(messages)
        keys = [
            ln.split("key ", 1)[1].split(":", 1)[0] + ":" + ln.split("key ", 1)[1].split(":", 2)[1]
            for ln in messages[-1]["content"].splitlines()
            if ln.startswith("- key ")
        ]
        full = [
            ln[len("- key ") :].split(": ", 1)[0]
            for ln in messages[-1]["content"].splitlines()
            if ln.startswith("- key ")
        ]
        decisions = [
            {
                "key": k,
                "action": "ignore" if any(k.startswith(i) for i in self.ignore) else "alert",
                "urgency": self.urgency,
                "title": f"About {k.split(':')[0]}",
                "body": "Invented.",
            }
            for k in full
        ]
        assert keys  # the findings are listed by key
        return ModelReply(None, [ToolCall("c1", "decide", {"decisions": decisions})], Usage(1200, 300))


def watch(home, **kw):
    path = watches.write(home, "calendar", rule="Clashes and travel. Ignore my 1:1s.", **kw)
    return watches.load(path)


# -- calendars ----------------------------------------------------------------------------


def test_ics_links_are_kept_as_secrets(home):
    name = calendars.add_link(home, "webcal://calendar.google.com/calendar/ical/x/private-y/basic.ics")
    assert name == "google"
    path = home.secrets / "calendars.env"
    assert path.stat().st_mode & 0o077 == 0
    assert calendars.links(home)["google"].startswith("https://calendar.google.com/")
    assert calendars.describe(calendars.links(home)["google"]) == "calendar.google.com"
    assert calendars.suggest_name(home, "https://calendar.google.com/a") == "google-2"
    assert calendars.remove_link(home, "google") and calendars.links(home) == {}
    with pytest.raises(calendars.CalendarError):
        calendars.add_link(home, "not a link")


def test_a_feed_unchanged_is_read_from_the_cache(home, feed, tmp_path):
    cache = tmp_path / "cal.ics"
    first = calendars.fetch_ics("https://calendar.example/x.ics", cache)
    again = calendars.fetch_ics("https://calendar.example/x.ics", cache)
    assert first == again and feed.seen[1]["If-None-Match"]


def test_a_refused_link_says_so(home, monkeypatch, tmp_path):
    monkeypatch.setattr(calendars, "_http_get", lambda url, h: (404, b"", {}))
    with pytest.raises(calendars.CalendarError, match="copy it again"):
        calendars.fetch_ics("https://calendar.example/x.ics", tmp_path / "c.ics")
    monkeypatch.setattr(calendars, "_http_get", lambda url, h: (200, b"<html>", {}))
    with pytest.raises(calendars.CalendarError, match="no ICS data"):
        calendars.fetch_ics("https://calendar.example/x.ics", tmp_path / "c.ics")


def test_recurring_and_all_day_events_are_expanded():
    data = ics(
        vevent("r1", "20261215T100000Z", "20261215T103000Z", "Standup", extra="RRULE:FREQ=DAILY;COUNT=3\r\n"),
        "BEGIN:VEVENT\r\nUID:h1\r\nDTSTART;VALUE=DATE:20261216\r\nSUMMARY:Holiday\r\nTRANSP:TRANSPARENT\r\nEND:VEVENT\r\n",
    )
    found = calendars.parse_ics(data, NOW, NOW + timedelta(days=7), "c")
    assert [e.title for e in found] == ["Standup", "Holiday", "Standup", "Standup"]
    holiday = found[1]
    assert holiday.all_day and not holiday.busy
    assert len({e.id for e in found}) == 4


def test_google_calendar_through_composio_is_read():
    text = json.dumps(
        {
            "data": {
                "items": [
                    {
                        "id": "g1",
                        "summary": "Board meeting",
                        "start": {"dateTime": "2026-12-15T10:00:00Z"},
                        "end": {"dateTime": "2026-12-15T12:00:00Z"},
                        "location": "Manchester",
                    },
                    {"id": "g2", "summary": "Leave", "start": {"date": "2026-12-18"}, "end": {"date": "2026-12-19"}},
                ]
            }
        }
    )
    found = calendars.parse_google(text, "composio:googlecalendar")
    assert [(e.title, e.all_day, e.where) for e in found] == [
        ("Board meeting", False, "Manchester"),
        ("Leave", True, ""),
    ]


# -- look, judge, act ---------------------------------------------------------------------


def test_the_first_look_raises_whats_within_its_warning_time(home, feed):
    w = watch(home)
    judge = Judge()
    c = watches.check(home, w, NOW, client_factory=judge)
    assert c.findings == 1 and len(c.raised) == 1 and c.tokens == 1500
    [item] = inbox.items(home, now=NOW)
    assert item.meta["source"] == "watch:calendar" and item.key.startswith("watch:calendar:soon:a1@")
    assert inbox.parse_time(item.meta["expires"]) == datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
    prompt = judge.calls[0][-1]["content"]
    assert "Clashes and travel. Ignore my 1:1s." in prompt and "Coming up (travel): Dentist" in prompt


def test_nothing_new_costs_nothing(home, feed):
    w = watch(home)
    judge = Judge()
    watches.check(home, w, NOW, client_factory=judge)
    c = watches.check(home, w, NOW + timedelta(minutes=15), client_factory=judge)
    assert c.findings == 0 and c.tokens == 0 and len(judge.calls) == 1


def test_changes_are_found_moved_added_removed_and_clashes(home, feed):
    feed.body = ics(
        vevent("a1", "20261215T150000Z", "20261215T160000Z", "Dentist"),
        vevent("b2", "20261215T100000Z", "20261215T110000Z", "Supplier call"),
    )
    w = watch(home)
    watches.check(home, w, NOW, client_factory=Judge())
    feed.body = ics(
        vevent("a1", "20261215T170000Z", "20261215T180000Z", "Dentist"),  # moved
        vevent("c3", "20261215T173000Z", "20261215T183000Z", "School play"),  # new, and it clashes
    )  # b2 removed
    judge = Judge()
    watches.check(home, w, NOW + timedelta(minutes=15), client_factory=judge)
    kinds = sorted(k.split(":", 3)[2] for k in (it.key for it in inbox.items(home, now=NOW)))
    assert kinds == ["added", "cancelled", "clash", "moved"]
    assert "from Tue 15 Dec" in judge.calls[0][-1]["content"]


def test_each_finding_is_judged_once(home, feed):
    w = watch(home)
    judge = Judge(ignore=("soon",))
    watches.check(home, w, NOW, client_factory=judge)
    watches.check(home, w, NOW + timedelta(minutes=15), client_factory=judge)
    assert len(judge.calls) == 1 and inbox.items(home, now=NOW) == []


def test_what_came_due_while_asleep_is_still_caught(home, feed):
    feed.body = ics(vevent("a1", "20261216T090000Z", "20261216T100000Z", "Interview"))
    w = watch(home)
    watches.check(home, w, NOW, client_factory=Judge())  # two days out: not yet within its day
    assert inbox.items(home, now=NOW) == []
    woke = NOW + timedelta(hours=30)  # asleep through the moment it came within a day
    c = watches.check(home, w, woke, client_factory=Judge())
    assert len(c.raised) == 1


def test_without_catch_up_a_long_sleep_starts_afresh(home, feed):
    feed.body = ics(vevent("a1", "20261216T090000Z", "20261216T100000Z", "Interview"))
    w = watch(home, catch_up=False)
    watches.check(home, w, NOW, client_factory=Judge())
    c = watches.check(home, w, NOW + timedelta(hours=30), client_factory=Judge())
    assert c.findings == 0


def test_a_calendar_that_cant_be_read_isnt_reported_empty(home, feed, monkeypatch):
    w = watch(home)
    watches.check(home, w, NOW, client_factory=Judge(ignore=("soon",)))
    monkeypatch.setattr(calendars, "_http_get", lambda url, h: (500, b"", {}))
    judge = Judge()
    c = watches.check(home, w, NOW + timedelta(minutes=15), client_factory=judge)
    assert c.findings == 0 and judge.calls == [] and "personal: The calendar's server answered 500." in c.problems
    monkeypatch.setattr(calendars, "_http_get", feed)
    c = watches.check(home, w, NOW + timedelta(minutes=30), client_factory=judge)
    assert c.findings == 0  # back as it was: nothing removed, nothing added


def test_the_daily_allowance_stops_judging_and_says_so_once(home, feed):
    w = watch(home)
    watches._add_usage(home, NOW, watches.ALLOWANCE["normal"])
    judge = Judge()
    c = watches.check(home, w, NOW, client_factory=judge)
    assert judge.calls == [] and c.skipped
    [note] = inbox.items(home, now=NOW)
    assert note.title == "Watches paused their judging for today"
    watches.check(home, w, NOW + timedelta(minutes=15), client_factory=judge)
    assert len(inbox.items(home, now=NOW)) == 1


def test_a_model_problem_is_tried_again_next_look(home, feed):
    w = watch(home)

    class Broken:
        def __call__(self, spec):
            return self

        def complete(self, *a, **k):
            raise RuntimeError("no model")

    c = watches.check(home, w, NOW, client_factory=Broken())
    assert c.problems and "couldn't judge" in c.problems[0]
    c = watches.check(home, w, NOW + timedelta(minutes=15), client_factory=Judge())
    assert len(c.raised) == 1


def test_run_due_respects_interval_and_proactivity(home, feed):
    watch(home)
    judge = Judge()
    assert watches.run_due(home, NOW, client_factory=judge)[0].startswith("watch calendar: 1 new finding")
    assert watches.run_due(home, NOW + timedelta(minutes=5), client_factory=judge) == []
    assert watches.run_due(home, NOW + timedelta(minutes=15), client_factory=judge)
    set_proactivity(home, "off")
    assert watches.run_due(home, NOW + timedelta(hours=1), client_factory=judge) == []


def test_watch_files_are_checked(home):
    path = watches.watches_dir(home) / "odd.md"
    mdfile.write(path, {"source": "radio", "every": "1m", "colour": "blue"}, "Rule.\n")
    w = watches.load(path)
    assert "source is one of" in w.error and "every is at least 5m" in w.error and "colour" in w.error
    with pytest.raises(watches.WatchError):
        watches.write(home, "Bad Name")
    watches.write(home, "cal")
    with pytest.raises(watches.WatchError, match="already"):
        watches.write(home, "cal")
    watches.set_enabled(home, "cal", False)
    assert not watches.find(home, "cal").enabled
    assert watches.remove(home, "cal").is_file()


def test_composio_calendars_are_read_by_name(home):
    from ombro.calendars import Event

    seen = []

    def read(h, toolkit, start, end):
        seen.append(toolkit)
        return [Event("g1@x", "Board meeting", NOW + timedelta(hours=3), NOW + timedelta(hours=4), where="Manchester")]

    w = watch(home, calendars=["composio:googlecalendar"])
    c = watches.check(home, w, NOW, client_factory=Judge(), composio_read=read)
    assert seen == ["googlecalendar"] and len(c.raised) == 1


def test_the_tick_runs_watches_before_notices(home, feed, monkeypatch, banners_shown):
    watch(home)
    monkeypatch.setattr(
        watches,
        "judge",
        lambda h, w, f, now, cf: (
            [{"key": x.key, "action": "alert", "urgency": "now", "title": "Leave for the dentist by 14:30"} for x in f],
            900,
        ),
    )
    reach_started = datetime.now(timezone.utc) - timedelta(minutes=1)
    from ombro import reach

    reach.run(home, reach.TickOut(lambda t, b: True), now=reach_started)
    feed.body = ics(
        vevent(
            "a1",
            (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y%m%dT%H%M00Z"),
            (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y%m%dT%H%M00Z"),
            "Dentist",
        )
    )
    res = schedules.tick(home)
    assert any(line.startswith("watch calendar: 1 new finding; raised 1") for line in res.lines)
    assert ("Leave for the dentist by 14:30", "") in banners_shown


def test_views_and_cli(home, feed, capsys):
    from ombro import views
    from ombro.cli import main

    watch(home)
    v = views.watch_list(home)
    assert v["watches"][0]["name"] == "calendar" and v["calendars"] == [
        {"name": "personal", "host": "calendar.example"}
    ]
    assert v["allowance"] == watches.ALLOWANCE["normal"]
    assert main(["watch"]) == 0
    out = capsys.readouterr().out
    assert "calendar" in out and "personal (calendar.example)" in out and "private-abc" not in out
