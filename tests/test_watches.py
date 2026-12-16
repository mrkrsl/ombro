"""Watches: calendars read (ICS and Composio), looked at with no model, judged by the cheap model
only when something is found, and alerts raised in the Hub. Invented calendars; no network."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from ombro import calendars, hub, mdfile, schedules, watches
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


@pytest.fixture(autouse=True)
def no_digest(home):
    """The morning digest has tests of its own (test_proactivity_levels)."""
    from ombro.settings import set_digest_at

    set_digest_at(home, "")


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


def named(title, body=None):
    return (body or ics()).replace(b"BEGIN:VCALENDAR", b"BEGIN:VCALENDAR\r\nX-WR-CALNAME:" + title, 1)


@pytest.mark.parametrize(
    "line,title",
    [
        (b"Linda and Mark", "Linda and Mark"),
        (b"Work\\, home\\; all", "Work, home; all"),
        (b"A long na\r\n me", "A long name"),
        ("Café".encode(), "Café"),
        (b"", ""),
    ],
)
def test_a_feed_says_what_its_calendar_is_called(line, title):
    assert calendars.feed_title(named(line)) == title


def test_a_calendar_goes_by_its_own_title(home, monkeypatch, tmp_path):
    body = {"now": named(b"Linda and Mark")}
    monkeypatch.setattr(calendars, "_http_get", lambda url, h: (200, body["now"], {}))
    link = "https://calendar.google.com/calendar/ical/x/private-y/basic.ics"
    n, title = calendars.try_link(link, tmp_path)
    name = calendars.add_link(home, link, title=title)
    assert (n, name, calendars.titles(home)) == (0, "linda-and-mark", {"linda-and-mark": "Linda and Mark"})
    assert calendars.add_link(home, link, title=title) == name and len(calendars.links(home)) == 1  # the same link
    assert calendars.suggest_name(home, link + "2", "Linda and Mark") == "linda-and-mark-2"
    # One kept before titles were has its name in words, until it's next read.
    calendars.add_link(home, link + "3", "google-2")
    assert calendars.titles(home)["google-2"] == "Google 2"
    body["now"] = named(b"Family")
    calendars.events(home, ["google-2"], NOW, NOW + timedelta(days=1), tmp_path)
    assert calendars.titles(home)["google-2"] == "Family"
    assert (home.secrets / "calendar-titles.json").stat().st_mode & 0o077 == 0
    calendars.remove_link(home, "google-2")
    assert calendars.titles(home) == {"linda-and-mark": "Linda and Mark"}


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
    [item] = hub.items(home, now=NOW)
    assert item.meta["source"] == "watch:calendar" and item.key.startswith("watch:calendar:soon:a1@")
    assert hub.parse_time(item.meta["expires"]) == datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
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
    kinds = sorted(k.split(":", 3)[2] for k in (it.key for it in hub.items(home, now=NOW)))
    assert kinds == ["added", "cancelled", "clash", "moved"]
    assert "from Tue 15 Dec" in judge.calls[0][-1]["content"]


def test_each_finding_is_judged_once(home, feed):
    w = watch(home)
    judge = Judge(ignore=("soon",))
    watches.check(home, w, NOW, client_factory=judge)
    watches.check(home, w, NOW + timedelta(minutes=15), client_factory=judge)
    assert len(judge.calls) == 1 and hub.items(home, now=NOW) == []


def test_what_came_due_while_asleep_is_still_caught(home, feed):
    feed.body = ics(vevent("a1", "20261216T090000Z", "20261216T100000Z", "Interview"))
    w = watch(home)
    watches.check(home, w, NOW, client_factory=Judge())  # two days out: not yet within its day
    assert hub.items(home, now=NOW) == []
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
    watches.add_usage(home, NOW, watches.ALLOWANCE["attentive"])
    judge = Judge()
    c = watches.check(home, w, NOW, client_factory=judge)
    assert judge.calls == [] and c.skipped
    [note] = hub.items(home, now=NOW)
    assert note.title == "Watches paused their judging for today"
    watches.check(home, w, NOW + timedelta(minutes=15), client_factory=judge)
    assert len(hub.items(home, now=NOW)) == 1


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


def test_an_edited_watch_judges_again_what_it_let_pass(home, feed):
    feed.body = ics(
        vevent("a1", "20261214T150000Z", "20261214T160000Z", "Dentist"),
        vevent("b2", "20261214T180000Z", "20261214T190000Z", "Birthday tea"),
    )
    w = watch(home, every="20m", look_ahead="72h")
    watches.check(home, w, NOW, client_factory=Judge(ignore=("soon:b2",)))
    watches.change(home, "calendar", source="calendar", rule="Clashes, travel\nand birthdays.")
    w = watches.find(home, "calendar")
    assert (w.rule, w.every, w.look_ahead) == ("Clashes, travel and birthdays.", 1200, 3 * 86400)
    judge = Judge()
    c = watches.check(home, w, NOW + timedelta(minutes=20), client_factory=judge)
    prompt = judge.calls[0][-1]["content"]
    assert "Birthday tea" in prompt and "key soon:a1" not in prompt and len(c.raised) == 1  # not told twice
    # Saved with nothing changed: nothing is judged again.
    watches.change(home, "calendar", source="calendar", rule=w.rule)
    assert watches.check(home, w, NOW + timedelta(minutes=40), client_factory=judge).findings == 0


def test_a_calendar_taken_out_of_a_watch_isnt_events_cancelled(home, feed):
    calendars.add_link(home, "https://calendar.example/other.ics", "other")
    watches.check(home, watch(home), NOW, client_factory=Judge())
    watches.change(home, "calendar", source="calendar", rule="Clashes", calendars=["other"])
    judge = Judge()
    watches.check(home, watches.find(home, "calendar"), NOW + timedelta(minutes=15), client_factory=judge)
    assert not any("cancelled" in it.key for it in hub.items(home, now=NOW))


def test_an_edit_is_checked_before_its_kept_and_retitles_only_its_own_titles(home):
    watches.write(home, "w", source="web", sites=["https://a.example/x"], title="a.example", every="12h", enabled=False)
    before = watches.find(home, "w").path.read_text()
    with pytest.raises(watches.WatchError, match="web addresses"):
        watches.change(home, "w", source="web", sites=["not a page"])
    assert watches.find(home, "w").path.read_text() == before
    assert [p.name for p in watches.watches_dir(home).glob("w.*")] == ["w.md"]
    watches.change(home, "w", source="web", sites=["https://b.example/"])
    w = watches.find(home, "w")
    assert (w.title, w.every, w.enabled) == ("b.example", 12 * 3600, False)
    watches.change(home, "w", source="calendar")
    w = watches.find(home, "w")
    assert (w.title, w.every, w.sites, w.error) == ("Calendar", 900, [], None)
    watches.write(home, "mine", title="Green dress", source="web", sites=["https://a.example/"])
    watches.change(home, "mine", source="web", sites=["https://b.example/"])
    assert watches.find(home, "mine").title == "Green dress"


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
    from ombro.settings import set_quiet_hours

    set_quiet_hours(home, "")  # the real clock may be in quiet hours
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
        {"name": "personal", "title": "Personal", "host": "calendar.example"}
    ]
    assert v["allowance"] == watches.ALLOWANCE["attentive"]
    assert main(["watch"]) == 0
    out = capsys.readouterr().out
    assert "calendar" in out and "personal (calendar.example)" in out and "private-abc" not in out


# -- upcoming.md ----------------------------------------------------------------------------


def test_upcoming_lines_are_added_once_read_and_tidied(home):
    from datetime import date

    from ombro import upcoming

    today = date(2026, 12, 14)
    item, new = upcoming.add(home, "2026-12-18 10:00", "Meeting in Manchester", "from chat, 14 Dec", today)
    assert new and item.line() == "- 2026-12-18 10:00 · Meeting in Manchester (from chat, 14 Dec)"
    assert not upcoming.add(home, "2026-12-18 10:00", "Meeting  in Manchester", "", today)[1]
    upcoming.add(home, "2026-12-15", "Proposal due to Acme", "", today)
    assert [i.text for i in upcoming.items(home)] == ["Proposal due to Acme", "Meeting in Manchester"]
    with pytest.raises(upcoming.UpcomingError, match="passed"):
        upcoming.add(home, "2026-12-01", "Old", "", today)
    with pytest.raises(upcoming.UpcomingError):
        upcoming.add(home, "next Thursday", "Vague", "", today)
    assert upcoming.tidy(home, date(2026, 12, 24)) == 1  # the 15th is over a week past
    assert [i.text for i in upcoming.ahead(home, date(2026, 12, 16))] == ["Meeting in Manchester"]


def test_something_coming_up_is_changed_and_keeps_where_it_came_from(home):
    from datetime import date

    from ombro import upcoming

    today = date(2026, 12, 14)
    trip, _ = upcoming.add(home, "2026-12-18 10:00", "Meeting in Manchester", "from chat, 14 Dec", today)
    upcoming.add(home, "2026-12-20", "Proposal due", "", today)
    upcoming.change(home, trip.key, "2026-12-21", "Meeting in Leeds", today)
    assert [i.line() for i in upcoming.items(home)] == [
        "- 2026-12-20 · Proposal due",
        "- 2026-12-21 · Meeting in Leeds (from chat, 14 Dec)",
    ]
    with pytest.raises(upcoming.UpcomingError, match="gone from the list"):
        upcoming.change(home, trip.key, "2026-12-21", "Again", today)
    leeds = upcoming.items(home)[1]
    for when, text in (("2026-12-01", "Past"), ("2026-12-22", " "), ("", "No date")):
        with pytest.raises(upcoming.UpcomingError):
            upcoming.change(home, leeds.key, when, text, today)
    assert len(upcoming.items(home)) == 2


def test_a_long_page_tells_only_its_change_however_far_down(home):
    """The whole of what's read is compared: the end of a long page isn't new each time the top changes."""
    size = watches.WEB_READ_CHARS
    page = [f"Line {n} of an invented page that is a good deal longer than one look reads." for n in range(900)]
    w = watches.Watch("long", None, source="web", sites=["https://long.example/"])

    def look(lines, state):
        return watches.look_web(home, w, NOW, state, read_page=lambda h, u: "\n".join(lines)[:size])

    _, _, state = look(page, {})
    banner = ["An appeal, for today only. " * 20]
    [f], _, state = look(banner + page, state)  # it pushes the last lines read off the end
    assert "An appeal" in f.text and "Line" not in f.text
    [f], _, state = look(page, state)  # and back: what comes into view at the end isn't new
    assert f.text.count("Line") == 0 and "No longer there" in f.text
    changed = [*page[:400], "The price is now £95.", *page[401:]]
    [f], _, _ = look(changed, state)
    assert "The price is now £95." in f.text and f.text.count("Line") == 1  # the one it replaced


def test_a_watch_is_named_after_what_it_looks_at(home):
    pages = ["https://www.shop.example/a", "https://shop.example/b", "https://news.example/"]
    assert watches.title_for("web", pages, "") == "shop.example, news.example"
    assert watches.title_for("folder", [], "notes") == "The notes folder"
    assert watches.title_for("calendar", [], "") == "Calendar"


def test_the_builtin_upcoming_watch_looks_ahead_with_no_calendar(home):
    from datetime import date

    from ombro import upcoming

    upcoming.add(home, "2026-12-15 08:00", "Meeting in Manchester", "from chat, 14 Dec", date(2026, 12, 14))
    judge = Judge()
    lines = watches.run_due(home, NOW, client_factory=judge)
    assert lines == ["watch upcoming: 1 new finding; raised 1; 1,500 tokens"]
    assert "Coming up: Meeting in Manchester (from chat, 14 Dec), Tue 15 Dec" in judge.calls[0][-1]["content"]
    [item] = hub.items(home, now=NOW)
    assert item.meta["source"] == "watch:upcoming"


# -- folder watches -------------------------------------------------------------------------


@pytest.fixture
def notes(home, tmp_path, monkeypatch):
    from ombro import folders

    me = tmp_path / "user"
    me.mkdir()
    monkeypatch.setenv("HOME", str(me))
    root = me / "Vault"
    (root / "Clients").mkdir(parents=True)
    (root / ".obsidian").mkdir()
    (root / "Clients" / "Acme.md").write_text(
        "# Acme\n\n- [ ] Send the proposal 📅 2026-12-15\n- [x] Call Sam 📅 2026-12-14\n"
        "- [ ] Chase the invoice [due:: 2026-12-10]\n- [ ] Someday, no date\n"
    )
    (root / "Tax return.md").write_text("---\ndue: 2026-12-16\n---\nGather the receipts.\n")
    (root / ".obsidian" / "tasks.md").write_text("- [ ] Hidden 📅 2026-12-15\n")
    (root / "Ombro rules.md").write_text("Anything for Acme is urgent.\n")
    folders.add(home, root, "vault", "read")
    return root


def test_a_folder_watch_finds_tasks_and_due_dates(home, notes):
    watches.write(home, "notes", source="folder", folder="vault", rules_note="Ombro rules.md")
    w = watches.find(home, "notes")
    judge = Judge()
    c = watches.check(home, w, NOW, client_factory=judge)
    prompt = judge.calls[0][-1]["content"]
    assert "Coming up: Send the proposal (Clients/Acme.md), Tue 15 Dec" in prompt
    assert "Coming up: Tax return (Tax return.md, due), Wed 16 Dec" in prompt
    assert "Not ticked off, was due Thu 10 Dec: Chase the invoice (Clients/Acme.md)" in prompt
    assert "Call Sam" not in prompt and "Hidden" not in prompt and "Someday" not in prompt
    assert "Their rules note in the folder says:\nAnything for Acme is urgent." in prompt
    assert c.findings == 3 and len(c.raised) == 3


def test_a_folder_watch_rereads_only_changed_files(home, notes, monkeypatch):
    watches.write(home, "notes", source="folder", folder="vault")
    w = watches.find(home, "notes")
    watches.check(home, w, NOW, client_factory=Judge())
    read = []
    real = watches._dates_in
    monkeypatch.setattr(watches, "_dates_in", lambda rel, text: read.append(rel) or real(rel, text))
    (notes / "Clients" / "Acme.md").write_text("- [ ] Book the venue 📅 2026-12-15\n")
    judge = Judge()
    watches.check(home, w, NOW + timedelta(minutes=30), client_factory=judge)
    assert read == ["Clients/Acme.md"]
    assert "Book the venue" in judge.calls[0][-1]["content"]


def test_a_folder_watch_needs_a_shared_folder(home):
    path = watches.watches_dir(home) / "x.md"
    mdfile.write(path, {"source": "folder"}, "Rule.\n")
    assert "names a shared folder" in watches.load(path).error
    watches.write(home, "gone", source="folder", folder="nowhere")
    c = watches.check(home, watches.find(home, "gone"), NOW, client_factory=Judge())
    assert c.problems == ["nowhere: there's no shared folder of that name"]


def test_note_upcoming_from_a_chat(home):
    from ombro import fake, upcoming
    from test_chat import ChatSession

    s = ChatSession(home)
    s(
        [fake.call("note_upcoming", {"when": "2099-12-18 10:00", "what": "Meeting in Manchester"}), fake.say("Noted.")],
        ["I'm in Manchester on the 18th at ten"],
    )
    assert "Noted for later: Meeting in Manchester, Fri 18 Dec at 10:00." in s.output
    [item] = upcoming.items(home)
    assert item.source.startswith("from chat, ")


def test_the_cli_notes_upcoming_and_adds_a_folder_watch(home, notes, capsys):
    from ombro.cli import main

    assert main(["watch", "upcoming", "2099-01-05", "Dentist"]) == 0
    assert "Noted: 2099-01-05 · Dentist" in capsys.readouterr().out
    assert main(["watch", "add", "notes", "--folder", "vault", "--rules-note", "Ombro rules.md"]) == 0
    w = watches.find(home, "notes")
    assert (w.source, w.folder, w.rules_note) == ("folder", "vault", "Ombro rules.md")


# -- web watches ----------------------------------------------------------------------------


class Pages:
    """The web: what each page says now, and how often each was read."""

    def __init__(self, **pages):
        self.pages = {f"https://{k.replace('_', '.')}/": v for k, v in pages.items()}
        self.reads: list[str] = []

    def __call__(self, home, url):
        self.reads.append(url)
        text = self.pages[url]
        if isinstance(text, Exception):
            raise text
        return text


def web_watch(home, sites=("https://shop.example/",), **kw):
    watches.write(home, "dress", source="web", sites=list(sites), rule="The green dress under £120", **kw)
    return watches.find(home, "dress")


def test_a_web_watch_tells_the_first_look_then_only_changes(home):
    pages = Pages(shop_example="# Dresses\nGreen dress £150\nBlue dress £90\n")
    w = web_watch(home)
    judge = Judge(ignore=("page",))
    watches.check(home, w, NOW, client_factory=judge, read_page=pages)
    assert "First look at https://shop.example/:\n# Dresses\nGreen dress £150" in judge.calls[0][-1]["content"]
    c = watches.check(home, w, NOW + timedelta(hours=6), client_factory=judge, read_page=pages)
    assert c.findings == 0 and c.tokens == 0 and len(judge.calls) == 1  # unchanged: free
    pages.pages["https://shop.example/"] = "# Dresses\nGreen dress £110\nBlue dress £90\n"
    judge2 = Judge()
    c = watches.check(home, w, NOW + timedelta(hours=12), client_factory=judge2, read_page=pages)
    prompt = judge2.calls[0][-1]["content"]
    assert "https://shop.example/ has changed. New on the page:\nGreen dress £110" in prompt
    assert "No longer there:\nGreen dress £150" in prompt
    assert len(c.raised) == 1


def test_an_edited_web_watch_reads_the_same_page_for_the_new_rule(home):
    pages = Pages(shop_example="Green dress £110\nBlue dress £90")
    w = web_watch(home)
    c = watches.check(home, w, NOW, client_factory=Judge(), read_page=pages)
    hub.set_status(home, c.raised[0], "done", now=NOW)  # a closed alert doesn't silence the new one
    watches.change(home, "dress", source="web", sites=w.sites, rule="Any dress under £100")
    assert watches.due(watches.find(home, "dress"), watches.read_state(home, "dress"), NOW)
    judge = Judge()
    c = watches.check(
        home, watches.find(home, "dress"), NOW + timedelta(hours=1), client_factory=judge, read_page=pages
    )
    assert "First look at" in judge.calls[0][-1]["content"] and len(c.raised) == 1


def test_a_look_under_way_when_the_watch_is_edited_keeps_nothing(home):
    w = web_watch(home)

    def edits(home, url):
        watches.change(home, "dress", source="web", sites=w.sites, rule="Any dress")
        return "Green dress £110"

    watches.check(home, w, NOW, client_factory=Judge(), read_page=edits)
    assert watches.read_state(home, "dress") == {}


def test_a_login_wall_asks_once_for_a_sign_in(home):
    pages = Pages(shop_example="Sign in to continue\nEmail\nPassword\nLog in")
    w = web_watch(home)
    judge = Judge()
    c = watches.check(home, w, NOW, client_factory=judge, read_page=pages)
    assert judge.calls == [] and c.problems == ["shop.example: asked to sign in"]
    watches.check(home, w, NOW + timedelta(hours=6), client_factory=judge, read_page=pages)
    [ask] = hub.items(home, now=NOW)
    assert ask.title == "shop.example wants you to sign in"
    assert (ask.meta["action"], ask.meta["site"]) == ("sign_in", "shop.example")
    row = next(r for r in hub.feed(home, now=NOW) if r["kind"] == "heads-up")
    assert row["action"] == "sign_in" and row["site"] == "shop.example"


def test_a_page_that_cant_be_read_is_tried_again(home):
    pages = Pages(shop_example=RuntimeError("timed out"))
    w = web_watch(home)
    c = watches.check(home, w, NOW, client_factory=Judge(), read_page=pages)
    assert c.problems == ["shop.example: couldn't be read: timed out"]
    pages.pages["https://shop.example/"] = "Green dress £110"
    c = watches.check(home, w, NOW + timedelta(hours=6), client_factory=Judge(), read_page=pages)
    assert c.findings == 1


def test_web_watches_are_checked(home):
    path = watches.watches_dir(home) / "w.md"
    mdfile.write(path, {"source": "web", "every": "10m", "sites": ["ftp://x"]}, "Rule.\n")
    err = watches.load(path).error
    assert "at most hourly" in err and "list of web addresses" in err
    mdfile.write(path, {"source": "web"}, "Rule.\n")
    assert "names the pages it reads" in watches.load(path).error
    w = web_watch(home)
    assert w.every == 6 * 3600


def test_reading_a_page_uses_the_chosen_reader_with_the_sites_sign_in(home, monkeypatch):
    from ombro import browser as browser_mod
    from ombro import native, signedin

    made = {}

    class Reader:
        def fetch(self, url, max_chars, timeout):
            return {"content": f"page {url}"}

    class FakeBrowser:
        def __init__(self, settings, **kw):
            made.update(kw)

        def close(self):
            made["closed"] = True

    monkeypatch.setattr(browser_mod, "Browser", FakeBrowser)
    monkeypatch.setattr(browser_mod, "available", lambda s=None: {"path": "/x"})
    monkeypatch.setattr(native, "make_provider", lambda name, home, settings, browser=None: Reader())
    monkeypatch.setattr(signedin, "sites", lambda h: [{"site": "shop.example"}, {"site": "bank.example"}])
    assert watches.read_page(home, "https://www.shop.example/dresses") == "page https://www.shop.example/dresses"
    assert made["signed_in"] == ["shop.example"] and made["closed"]


def test_offer_a_web_watch_in_chat(home):
    from ombro import fake
    from test_chat import ChatSession

    s = ChatSession(home)
    s(
        [
            fake.call(
                "offer_watch",
                {"name": "dress", "rule": "the green dress under £120", "sites": ["https://shop.example/dresses"]},
            ),
            fake.say("Done."),
        ],
        ["Keep an eye on that dress for me", "y"],
    )
    assert "I can keep an eye on shop.example and tell you about the green dress under £120." in s.output
    w = watches.find(home, "dress")
    assert (w.source, w.sites) == ("web", ["https://shop.example/dresses"])


def test_the_cli_adds_a_web_watch(home):
    from ombro.cli import main

    assert main(["watch", "add", "flight", "--sites", "https://flights.example/lis", "--rule", "under £80"]) == 0
    w = watches.find(home, "flight")
    assert (w.source, w.sites, w.rule) == ("web", ["https://flights.example/lis"], "under £80")


# -- the Watching page's routes -----------------------------------------------------------------


def test_watching_page_routes(home):
    from urllib.parse import quote

    from starlette.testclient import TestClient

    from ombro import followups
    from ombro.serve.app import build_app

    token = "t0ken-for-tests"
    headers = {"Authorization": f"Bearer {token}", "Origin": "tauri://localhost"}
    c = TestClient(build_app(token, home=home), base_url="http://127.0.0.1")
    r = c.put(
        "/preferences",
        headers=headers,
        json={"proactivity": "keen", "quiet_hours": "23:00-07:00", "digest_at": "08:15"},
    )
    assert r.status_code == 200
    p = r.json()
    assert (p["proactivity"], p["quiet_hours"], p["digest_at"]) == ("keen", "23:00-07:00", "08:15")
    for bad in ({"proactivity": "eager"}, {"quiet_hours": "late"}, {"digest_at": "25:00"}):
        assert c.put("/preferences", headers=headers, json=bad).status_code == 400
    followups.not_interested(home, "Standing 1:1 moved", label="Alert")
    followups.declined(home, "Tidy the mail again")
    v = c.get("/watches", headers=headers).json()
    assert len(v["not_interested"]) == 2 and v["composio"] is False and v["allowance"] == watches.ALLOWANCE["keen"]
    keep = [ln for ln in v["not_interested"] if "Tidy" in ln]
    v = c.put("/not-interested", headers=headers, json={"lines": keep}).json()
    assert v["not_interested"] == keep and "Standing" not in followups.declined_text(home)
    # A watch, edited where it is.
    c.post("/watches", headers=headers, json={"source": "web", "sites": ["https://a.example/"], "rule": "Sales"})
    edit = {"source": "web", "sites": ["https://a.example/", "https://b.example/"], "rule": "Sales and shoes"}
    [row] = c.put("/watches/a-example", headers=headers, json=edit).json()["watches"]
    assert (row["name"], row["rule"], row["sites"]) == ("a-example", "Sales and shoes", edit["sites"])
    assert c.put("/watches/a-example", headers=headers, json={"source": "web"}).status_code == 400
    assert c.put("/watches/none", headers=headers, json=edit).status_code == 404
    # Coming up: one at a time, added, changed and removed. Far ahead, as the real clock is used.
    v = c.post("/upcoming", headers=headers, json={"day": "2099-12-18", "time": "10:00", "text": "Trip"}).json()
    [row] = v["upcoming"]
    v = c.post("/upcoming", headers=headers, json={"key": row["key"], "day": "2099-12-19", "time": "", "text": "Trip"})
    [row] = v.json()["upcoming"]
    assert (row["day"], row["time"], row["text"]) == ("2099-12-19", None, "Trip")
    bad = c.post("/upcoming", headers=headers, json={"day": "2020-01-01", "time": "", "text": "Past"})
    assert bad.status_code == 400 and "That date has passed." in bad.text
    assert c.delete(f"/upcoming/{quote(row['key'], safe='')}", headers=headers).json()["upcoming"] == []


# -- the question at set-up ------------------------------------------------------------------


class Asked:
    """An interface that answers the set-up step's questions from a script, and keeps what was said."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked: list = []
        self.said: list[str] = []

    def ask(self, f):
        self.asked.append(f)
        return self.answers.pop(0)

    def text(self, name, label, **kw):
        from ombro.ui import Field

        return str(self.ask(Field(name, label, "text", **kw)) or "")

    def yes(self, name, label, default=False, **kw):
        from ombro.ui import Field

        return bool(self.ask(Field(name, label, "yesno", default=default, **kw)))

    def say(self, text, **kw):
        self.said.append(text)


class Drafts:
    """The model, drafting a watch from what they said."""

    def __init__(self, **draft):
        self.draft = draft

    def __call__(self, spec):
        return self

    def complete(self, messages, **kw):
        return ModelReply(None, [ToolCall("d", "draft_watch", self.draft)], Usage(400, 60))


def test_set_up_connects_a_calendar_and_shows_the_first_look(home, feed):
    from ombro.init_cmd import _watching_step

    when = datetime.now(timezone.utc) + timedelta(hours=5)
    feed.body = ics(
        vevent(
            "a1",
            when.strftime("%Y%m%dT%H%M00Z"),
            (when + timedelta(hours=1)).strftime("%Y%m%dT%H%M00Z"),
            "Board meeting",
            "Manchester",
        )
    )
    calendars.remove_link(home, "personal")
    ui = Asked("c", "webcal://calendar.example/mine.ics")
    _watching_step(home, ui, client_factory=Judge(urgency="now"))
    assert ui.asked[0].label.startswith("Is there anything you'd like me to keep an eye on")
    assert [o.label for o in ui.asked[0].options] == ["Connect my calendar", "Something else", "Not now"]
    assert watches.find(home, "calendar").calendars == ["calendar"]
    assert any(s.startswith("I can read your calendar: 1 event") for s in ui.said)
    first = next(s for s in ui.said if s.startswith("Here's what I'd have told you this morning"))
    assert "Board meeting, Manchester" in first
    assert hub.items(home)  # and the alert is in the Hub


def test_set_up_says_when_a_link_doesnt_work_and_lets_them_leave_it(home, monkeypatch):
    from ombro.init_cmd import _watching_step

    monkeypatch.setattr(calendars, "_http_get", lambda url, h: (404, b"", {}))
    ui = Asked("c", "https://calendar.example/wrong.ics", "")
    _watching_step(home, ui)
    assert any("That didn't work" in s for s in ui.said)
    assert watches.all_watches(home) == [] and calendars.links(home) == {}


def test_set_up_not_now_makes_nothing_and_a_calendar_already_there_skips_it(home, feed):
    from ombro.init_cmd import _watching_step

    link = calendars.links(home)["personal"]
    calendars.remove_link(home, "personal")
    ui = Asked("n")
    _watching_step(home, ui)
    assert watches.all_watches(home) == [] and "Settings › Watching" in ui.said[-1]
    calendars.add_link(home, link, "personal")
    again = Asked()
    _watching_step(home, again)
    assert again.asked == []


def test_set_up_something_else_becomes_a_web_watch_on_a_yes(home):
    from ombro.init_cmd import _watching_step

    ui = Asked("s", "The green dress at shop.example under £120", True)
    _watching_step(
        home,
        ui,
        client_factory=Drafts(
            kind="web", title="Green dress", rule="the green dress under £120", sites=["https://shop.example/dress"]
        ),
    )
    w = watches.find(home, "green-dress")
    assert (w.source, w.sites) == ("web", ["https://shop.example/dress"])
    assert "I'll read shop.example every six hours" in ui.asked[-1].label


def test_set_up_something_dated_goes_to_upcoming(home):
    from ombro import upcoming
    from ombro.init_cmd import _watching_step

    ui = Asked("s", "Remind me about my MOT on 3 March")
    _watching_step(home, ui, client_factory=Drafts(kind="dated", title="MOT", rule="remind me", when="2099-03-03"))
    assert [i.text for i in upcoming.items(home)] == ["MOT"]


def test_set_up_a_search_is_pointed_to_a_brief(home):
    from ombro.init_cmd import _watching_step

    ui = Asked("s", "Find me product design jobs in Bristol")
    _watching_step(home, ui, client_factory=Drafts(kind="search", title="Jobs", rule="design jobs"))
    assert "brief it as a task" in ui.said[-1] and watches.all_watches(home) == []
