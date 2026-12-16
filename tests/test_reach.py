"""Reach: which Hub items become banners and chat-app messages, and when they stay quiet."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

from ombro import hub, mdfile, outbox, reach, schedules
from ombro.settings import load_preferences, set_preference, set_proactivity, set_quiet_hours

# Midday local time, well clear of the default quiet hours.
NOON = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


class Recorder:
    def __init__(self):
        self.sent: list[tuple[str, str, bool, bool]] = []

    def send(self, title, body, ref, *, banner, chat):
        self.sent.append((ref, title, banner, chat))
        return {w for w, on in (("banner", banner), ("chat", chat)) if on}


@pytest.fixture
def started(home):
    """The ledger starts before the test's items, so they count as new."""
    reach.run(home, Recorder(), now=NOON - timedelta(hours=2))
    return home


def alert(home, title="Clash on Thursday", urgency="now", now=NOON, **kw):
    item, _ = hub.raise_item(home, title=title, key=kw.pop("key", title), urgency=urgency, now=now, **kw)
    return item


def test_an_urgent_alert_is_a_banner_and_a_chat_message_once(started):
    item = alert(started)
    out = Recorder()
    reach.run(started, out, now=NOON)
    reach.run(started, out, now=NOON + timedelta(minutes=1))
    assert out.sent == [(f"i:{item.ref}", "Clash on Thursday", True, True)]


def test_todays_alerts_are_banners_only_when_keen(started):
    alert(started, "Pick up the parcel", urgency="today")
    out = Recorder()
    reach.run(started, out, now=NOON)
    assert out.sent == []
    set_proactivity(started, "keen")
    reach.run(started, out, now=NOON)
    assert [(s[2], s[3]) for s in out.sent] == [(True, False)]


def test_nothing_is_pushed_when_proactivity_is_off(started):
    set_proactivity(started, "off")
    alert(started)
    out = Recorder()
    reach.run(started, out, now=NOON)
    assert out.sent == []


def test_no_banner_when_notifications_are_off_but_the_chat_app_still_hears(started):
    set_preference(started, "notifications", False)
    alert(started)
    out = Recorder()
    reach.run(started, out, now=NOON)
    assert [(s[2], s[3]) for s in out.sent] == [(False, True)]


def test_quiet_hours_hold_alerts_until_they_end(started):
    late = NOON.astimezone().replace(hour=23).astimezone(timezone.utc)
    item = alert(started, now=late)
    out = Recorder()
    reach.run(started, out, now=late)
    assert out.sent == []
    morning = late + timedelta(hours=9)  # 08:00, after 07:30
    reach.run(started, out, now=morning)
    assert [s[0] for s in out.sent] == [f"i:{item.ref}"]


def test_quiet_hours_let_through_what_would_expire_first(started):
    late = NOON.astimezone().replace(hour=23).astimezone(timezone.utc)
    alert(started, now=late, expires=late + timedelta(hours=2))
    out = Recorder()
    reach.run(started, out, now=late)
    assert len(out.sent) == 1


def test_no_quiet_hours(started):
    set_quiet_hours(started, "")
    assert load_preferences(started).quiet_hours == ""
    late = NOON.astimezone().replace(hour=23).astimezone(timezone.utc)
    alert(started, now=late)
    out = Recorder()
    reach.run(started, out, now=late)
    assert len(out.sent) == 1


def test_quiet_until():
    late = datetime(2026, 12, 14, 23, 15).astimezone()
    ends = reach.quiet_until("22:00-07:30", late)
    assert ends is not None and (ends.hour, ends.minute) == (7, 30) and ends.date() > late.date()
    assert reach.quiet_until("22:00-07:30", late.replace(hour=12)) is None
    assert reach.quiet_until("", late) is None


def test_banners_are_capped_and_the_rest_told_as_more(started):
    for n in range(7):
        alert(started, f"Alert {n}")
    out = Recorder()
    reach.run(started, out, now=NOON)
    banners = [s for s in out.sent if s[2]]
    assert len(banners) == reach.BANNERS_PER_HOUR
    assert all(s[3] for s in out.sent if s[0] != "fold")  # every one still goes to the chat app
    later = Recorder()
    reach.run(started, later, now=NOON + timedelta(hours=1, minutes=1))
    assert later.sent == [("fold", "Ombro", True, False)]


def test_nothing_older_than_the_ledger_is_announced(home):
    alert(home, now=NOON - timedelta(days=1))
    out = Recorder()
    reach.run(home, out, now=NOON)
    assert out.sent == []


def test_serve_alive(home):
    now = datetime.now(timezone.utc)
    assert not reach.serve_alive(home, now)
    reach.mark_alive(home, now)
    assert reach.serve_alive(home, now)
    assert not reach.serve_alive(home, now + timedelta(seconds=reach.ALIVE_SECONDS + 1))
    reach.mark_gone(home)
    assert not reach.serve_alive(home, now)


def _job(home, name, finished):
    d = home.jobs_dir / name
    d.mkdir(parents=True)
    mdfile.write(d / "job.md", {"status": "completed", "brief": "Find flights", "finished_at": finished}, "")
    (d / "report.md").write_text("# Report\n")
    return d


def test_a_tick_with_nothing_running_shows_banners_itself(home, banners_shown):
    started = home
    set_quiet_hours(started, "")  # the real clock may be in quiet hours
    now = datetime.now(timezone.utc)
    reach.run(started, Recorder(), now=now - timedelta(hours=2))  # by the real clock too, not from noon
    alert(started, "Leave now for the dentist", now=now)
    _job(started, "flights-20261214-1200", now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    d = _job(started, "other-20261214-1201", now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    outbox.stage(
        d,
        tool="mcp.fake.post",
        effect="external",
        arguments={"text": "hi"},
        reason="r",
        role="poster",
        input_schema=None,
    )
    schedules.tick(started)
    titles = [t for t, _ in banners_shown]
    bodies = [b for _, b in banners_shown]
    assert "Leave now for the dentist" in titles
    assert "2 jobs finished. Their handovers are in the Hub." in bodies
    assert "An approval is requested in the Hub." in bodies
    shown = len(banners_shown)
    schedules.tick(started)
    assert len(banners_shown) == shown  # told once


def test_a_tick_leaves_notices_to_a_running_serve(started, banners_shown):
    reach.mark_alive(started)
    alert(started, now=datetime.now(timezone.utc))
    schedules.tick(started)
    assert banners_shown == []


def test_what_serve_told_isnt_told_again_by_a_tick(started, banners_shown):
    now = datetime.now(timezone.utc)
    _job(started, "flights-20261214-1200", now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    reach.run(started, Recorder(), now=now)  # serve's look: the app told of it as it ended
    schedules.tick(started)
    assert banners_shown == []


def test_serve_publishes_notices(home):
    from ombro.serve.app import ServeOut
    from ombro.serve.live import Relay

    relay = Relay()
    seen = []
    relay.listeners.append(seen.append)
    reach.run(home, ServeOut(relay), now=NOON - timedelta(hours=1))
    item = alert(home)
    reach.run(home, ServeOut(relay), now=NOON)
    assert seen == [
        {
            "type": "notice",
            "ref": f"i:{item.ref}",
            "title": "Clash on Thursday",
            "body": "",
            "banner": True,
            "chat": True,
        }
    ]


def test_the_chat_app_words():
    from ombro.channels import words

    m = {"title": "Clash <Thursday>", "body": "Move one?"}
    assert words.notice(m, full=True) == "🔔 <b>Clash &lt;Thursday&gt;</b>\nMove one?"
    assert "Open Ombro" in words.notice(m, full=False)
    rows = [{"kind": "needs-you", "title": "Post it"}, {"kind": "heads-up", "title": "Clash"}]
    text = words.hub_list(rows, full=True)
    assert "Approval: 1, Alert: 1" in text and "/approvals" in text
    assert words.hub_list([], full=True) == "Nothing in the Hub."


def test_the_app_binary_is_found_next_to_a_frozen_sidecar(tmp_path, monkeypatch):
    sidecar = tmp_path / "ombro-serve"
    app = tmp_path / "Ombro"
    for p in (sidecar, app):
        p.write_text("")
    monkeypatch.setattr(reach.sys, "frozen", True, raising=False)
    monkeypatch.setattr(reach.sys, "executable", str(sidecar))
    monkeypatch.delenv("OMBRO_APP_BINARY", raising=False)
    assert reach._app_binary() == app
    monkeypatch.setattr(reach.sys, "frozen", False)
    assert reach._app_binary() is None
    monkeypatch.setenv("OMBRO_APP_BINARY", os.fspath(app))
    assert reach._app_binary() == app
