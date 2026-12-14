"""Stage 5 of proactivity: look-ups a watch starts by itself, the morning digest, and dates a job
finds going into upcoming.md. Invented data; fake model; no network."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import LEAD_REPORT
from ombro import digest, fake, inbox, jobs, mdfile, outbox, reach, upcoming, watches
from ombro.client import ModelReply, ToolCall, Usage
from ombro.settings import set_digest_at, set_proactivity

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
MORNING = datetime(2026, 12, 15, 8, 0).astimezone()  # a Tuesday, after 07:30


class LookingUp:
    """The cheap model asks for a look-up for every finding."""

    def __init__(self):
        self.calls = 0

    def __call__(self, spec):
        return self

    def complete(self, messages, **kw):
        self.calls += 1
        keys = [
            ln[len("- key ") :].split(": ", 1)[0]
            for ln in messages[-1]["content"].splitlines()
            if ln.startswith("- key ")
        ]
        decisions = [
            {
                "key": k,
                "action": "lookup",
                "urgency": "today",
                "title": "Manchester tomorrow",
                "question": "Trains to arrive in Manchester by 12:00 tomorrow",
            }
            for k in keys
        ]
        return ModelReply(None, [ToolCall("c", "decide", {"decisions": decisions})], Usage(1000, 200))


@pytest.fixture
def meeting(home):
    set_digest_at(home, "")  # these tests are about look-ups, not the morning digest
    upcoming.add(home, "2026-12-15 08:00", "Meeting in Manchester", "from chat, 14 Dec", date(2026, 12, 14))
    return home


def test_a_watch_starts_a_read_only_look_up_instead_of_an_alert(meeting):
    started = []
    lines = watches.run_due(meeting, NOW, client_factory=LookingUp(), starter=lambda h, d: started.append(d))
    assert lines[0] == "watch upcoming: 1 new finding; started 1 look-up; 1,200 tokens"
    [job_dir] = started
    meta, _ = jobs.read_job(job_dir)
    assert meta["outward"]["preset"] == "manual"
    assert meta["limits"]["max_tokens"] == watches.LOOKUP_CAP["normal"]
    assert meta["lookup"]["title"] == "Manchester tomorrow" and meta["lookup"]["key"].startswith("watch:upcoming:")
    spec = (job_dir / "spec.md").read_text()
    assert "What to find out: Trains to arrive in Manchester by 12:00 tomorrow" in spec
    assert "Change nothing and send nothing." in spec
    assert inbox.items(meeting, now=NOW) == []  # the alert waits for the answer
    assert watches.lookups_today(meeting, NOW) == 1


def test_keen_look_ups_are_bigger(meeting):
    set_proactivity(meeting, "keen")
    started = []
    watches.run_due(meeting, NOW, client_factory=LookingUp(), starter=lambda h, d: started.append(d))
    assert jobs.read_job(started[0])[0]["limits"]["max_tokens"] == watches.LOOKUP_CAP["keen"]


def test_with_no_look_ups_left_the_alert_goes_out_without_one(meeting):
    for _ in range(watches.LOOKUPS_PER_DAY["normal"]):
        watches._add_usage(meeting, NOW, 0, lookups=1)
    started = []
    watches.run_due(meeting, NOW, client_factory=LookingUp(), starter=lambda h, d: started.append(d))
    assert started == []
    [item] = inbox.items(meeting, now=NOW)
    assert item.title == "Manchester tomorrow"


def test_a_look_up_ending_raises_its_alert_with_the_answer(job, home):
    alert = {
        "title": "Manchester tomorrow",
        "body": "Your meeting is at noon.",
        "source": "watch:upcoming",
        "urgency": "today",
        "key": "watch:upcoming:soon:x",
        "expires": "2099-01-01T00:00:00+00:00",
    }
    assert (
        job([fake.finish("The 09:36 from Euston gets in at 11:44."), LEAD_REPORT], job_meta={"lookup": alert})
        == "completed"
    )
    [item] = inbox.items(home)
    assert item.title == "Manchester tomorrow" and item.meta["job_id"] == job.job_dir.name
    assert item.body.startswith("Your meeting is at noon.\n\n")
    assert job.meta["seen_at"] and job.job_dir not in jobs.unseen_jobs(home)
    assert watches.used_today(home, datetime.now(timezone.utc)) > 0


def test_a_job_notes_dates_it_found(job, home):
    found = [{"when": "2099-03-01", "what": "Grant application closes"}, {"when": "1999-01-01", "what": "Past"}]
    job([fake.call("finish", {"outcome": "done", "summary": "Done.", "upcoming": found}), LEAD_REPORT])
    [item] = upcoming.items(home)
    assert item.text == "Grant application closes" and item.source == f"from job {job.job_dir.name}"


# -- the morning digest ---------------------------------------------------------------------


def _calendar_state(home, *events):
    watches.write(home, "calendar")
    watches.write_state(home, "calendar", {"events": {e["id"]: e for e in events}, "looked": NOW.isoformat()})


def _event(id_, start, title, where=""):
    end = start + timedelta(hours=1)
    return {
        "id": id_,
        "title": title,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "all_day": False,
        "where": where,
        "busy": True,
        "cancelled": False,
        "calendar": "personal",
    }


def test_the_digest_gathers_the_day(home):
    _calendar_state(
        home,
        _event("a", MORNING.replace(hour=10), "Board meeting", "Manchester"),
        _event("b", MORNING.replace(hour=15) + timedelta(days=1), "Dentist"),
        _event("c", MORNING + timedelta(days=4), "Too far ahead"),
    )
    upcoming.add(home, "2026-12-15", "Proposal due to Acme", "", date(2026, 12, 14))
    d = home.jobs_dir / "flights-20261215-0600"
    d.mkdir(parents=True)
    mdfile.write(
        d / "job.md",
        {
            "status": "completed",
            "brief": "Cheap flights to Lisbon",
            "finished_at": (MORNING - timedelta(hours=2)).astimezone(timezone.utc).isoformat(),
        },
        "",
    )
    (d / "report.md").write_text("# Report\n")
    outbox.stage(
        d, tool="mcp.fake.post", effect="external", arguments={"t": 1}, reason="r", role="x", input_schema=None
    )
    title, body = digest.build(home, MORNING)
    assert title == "Your day: Tue 15 Dec"
    assert "**Today**\n- the day: Proposal due to Acme\n- 10:00: Board meeting, Manchester" in body
    assert "**Tomorrow**\n- 15:00: Dentist" in body
    assert "Too far ahead" not in body
    assert "**Waiting for you**\n- 1 approval in your Inbox" in body
    assert "**Done overnight**\n- Cheap flights to Lisbon" in body


def test_keen_mondays_cover_the_week(home):
    set_proactivity(home, "keen")
    monday = MORNING - timedelta(days=1)
    _calendar_state(home, _event("c", monday + timedelta(days=4), "Friday drinks"))
    title, body = digest.build(home, monday)
    assert title.startswith("Your week") and "**Friday**\n- 08:00: Friday drinks" in body


def test_the_digest_is_raised_once_a_day_and_only_with_something_to_say(home):
    assert digest.raise_if_due(home, MORNING) is None  # nothing to say
    assert digest.raise_if_due(home, MORNING + timedelta(minutes=15)) is None  # and that was today's turn
    upcoming.add(home, "2026-12-16", "Lunch with Sam", "", date(2026, 12, 14))
    tomorrow = MORNING + timedelta(days=1)
    ref = digest.raise_if_due(home, tomorrow)
    [item] = inbox.items(home, now=tomorrow)
    assert item.ref == ref and item.meta["digest"] and "Lunch with Sam" in item.body
    assert digest.raise_if_due(home, tomorrow + timedelta(hours=1)) is None


def test_the_digest_waits_for_its_time_and_skips_after_midday(home):
    upcoming.add(home, "2026-12-15", "Lunch with Sam", "", date(2026, 12, 14))
    assert not digest.due(home, MORNING.replace(hour=7, minute=0))
    assert digest.due(home, MORNING.replace(hour=7, minute=30))
    assert not digest.due(home, MORNING.replace(hour=13))
    set_digest_at(home, "")
    assert not digest.due(home, MORNING)
    set_digest_at(home, "06:45")
    assert digest.due(home, MORNING.replace(hour=6, minute=50))
    set_proactivity(home, "off")
    assert not digest.due(home, MORNING)


def test_reach_sends_the_digest_to_the_chat_app_and_bannered_only_when_keen(home):
    item, _ = inbox.raise_item(
        home,
        title="Your day",
        body="**Today**\n- x",
        key="digest:1",
        urgency="whenever",
        now=MORNING,
        extra={"digest": True},
    )
    p = reach.plan(item, proactivity="normal", banners=True, quiet_hours="", now=MORNING)
    assert (p.banner, p.chat) == (False, True)
    p = reach.plan(item, proactivity="keen", banners=True, quiet_hours="", now=MORNING)
    assert (p.banner, p.chat) == (True, True)
