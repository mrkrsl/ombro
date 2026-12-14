"""The Inbox: alerts and ideas as files, approvals and finished jobs read where they live."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from ombro import followups, inbox, jobs, mdfile, outbox, views

T0 = datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)
TOKEN = "t0ken-for-tests"
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Origin": "tauri://localhost"}


def raise_clash(home, now=T0, **kw):
    args = {
        "title": "Thursday's 10:00 clashes with the dentist",
        "key": "calendar:evt1:clash",
        "urgency": "now",
        "source": "watch:calendar",
        "now": now,
    }
    return inbox.raise_item(home, **{**args, **kw})


def test_an_alert_is_a_file_in_the_inbox_folder(home):
    item, new = raise_clash(home, body="Move one of them?", expires=T0 + timedelta(days=2))
    assert new
    meta, body = mdfile.read(item.path)
    assert item.path.parent == home.inbox_dir
    assert meta["kind"] == "heads-up" and meta["status"] == "new" and meta["urgency"] == "now"
    assert meta["key"] == "calendar:evt1:clash" and meta["expires"] == "2026-12-16T09:30:00Z"
    assert body.strip() == "Move one of them?"


def test_a_key_is_raised_once(home):
    first, _ = raise_clash(home)
    again, new = raise_clash(home)
    assert not new and again.path == first.path
    assert len(inbox.items(home, now=T0)) == 1


def test_raising_an_open_key_again_brings_it_up_to_date(home):
    first, _ = raise_clash(home)
    inbox.set_status(home, first.ref, "seen", now=T0)
    moved, new = raise_clash(home, title="Thursday's meeting moved to 09:30: still clashes")
    assert new and moved.path == first.path
    assert moved.status == "new" and moved.title.startswith("Thursday's meeting moved")


def test_a_closed_key_stays_closed(home):
    first, _ = raise_clash(home)
    inbox.set_status(home, first.ref, "dismissed", now=T0)
    _, new = raise_clash(home, title="Something else about the same event")
    assert not new
    assert inbox.items(home, now=T0) == []


def test_expired_items_leave_the_inbox_and_are_tidied_later(home):
    item, _ = raise_clash(home, expires=T0 + timedelta(hours=1))
    assert [i.ref for i in inbox.items(home, now=T0)] == [item.ref]
    later = T0 + timedelta(hours=2)
    assert inbox.items(home, now=later) == []
    assert inbox.tidy(home, now=later) == 0
    assert mdfile.read(item.path)[0]["status"] == "expired"
    assert inbox.tidy(home, now=T0 + timedelta(days=inbox.TIDY_DAYS + 1)) == 1
    assert not item.path.exists()


def test_snoozed_items_come_back(home):
    item, _ = raise_clash(home)
    inbox.snooze(home, item.ref, T0 + timedelta(hours=3), now=T0)
    assert inbox.items(home, now=T0 + timedelta(hours=1)) == []
    [back] = inbox.items(home, now=T0 + timedelta(hours=4))
    assert back.ref == item.ref
    with pytest.raises(inbox.InboxError):
        inbox.snooze(home, item.ref, T0 - timedelta(hours=1), now=T0)


def test_snooze_choices():
    assert inbox.snooze_until("3h", T0) == T0 + timedelta(hours=3)
    assert inbox.snooze_until("tomorrow", T0).astimezone().hour == 9
    with pytest.raises(inbox.InboxError):
        inbox.snooze_until("whenever", T0)


def test_seen_never_reopens_or_closes(home):
    item, _ = raise_clash(home)
    inbox.set_status(home, item.ref, "done", now=T0)
    assert inbox.set_status(home, item.ref, "seen", now=T0).status == "done"


def test_not_this_kind_is_kept_with_the_declined_next_tasks(home):
    followups.declined(home, "Tidy the inbox again")
    item, _ = raise_clash(home)
    inbox.act(home, f"i:{item.ref}", "not_this_kind", now=T0)
    kept = followups.declined_text(home)
    assert "Tidy the inbox again" in kept and "Alert: Thursday's 10:00 clashes with the dentist" in kept
    assert inbox.items(home, now=T0) == []


def test_declined_next_is_moved_into_not_interested(home):
    old = home.lead_dir / "declined-next.md"
    mdfile.write(old, {}, "Old words.\n\n- 2026-12-01: Draft the supplier emails\n")
    assert "Draft the supplier emails" in followups.declined_text(home)
    assert not old.exists() and followups.not_interested_path(home).is_file()


def test_bad_refs_are_refused(home):
    for ref in ("", "../secrets/keys", ".lock", "i:nothing-here"):
        with pytest.raises(inbox.InboxError):
            inbox.find(home, ref)
    with pytest.raises(inbox.InboxError):
        inbox.act(home, "a:some-job-1", "done")


def _finished_job(home, name="invented-20261214-0900", status="completed", seen=None):
    d = home.jobs_dir / name
    d.mkdir(parents=True)
    meta = {"status": status, "brief": "Find three cheap flights to Lisbon", "finished_at": "2026-12-14T09:10:00Z"}
    if seen:
        meta["seen_at"] = seen
    mdfile.write(d / "job.md", meta, "")
    (d / "report.md").write_text("# Report\n")
    return d


def _staged(home, job_dir):
    outbox.stage(
        job_dir,
        tool="mcp.fake.post_message",
        effect="external",
        arguments={"text": "hello"},
        reason="The spec asks.",
        role="poster",
        input_schema=None,
    )


def test_the_feed_holds_every_kind_needs_you_first(home):
    d = _finished_job(home)
    _staged(home, d)
    raise_clash(home, now=datetime.now(timezone.utc))
    rows = inbox.feed(home)
    assert [r["kind"] for r in rows][0] == "needs-you"
    assert {r["kind"] for r in rows} == {"needs-you", "done", "heads-up"}
    done = next(r for r in rows if r["kind"] == "done")
    assert done["ref"] == f"j:{d.name}" and done["title"] == "Find three cheap flights to Lisbon"
    c = inbox.counts(home)
    assert (c["needs-you"], c["done"], c["heads-up"], c["total"], c["new"]) == (1, 1, 1, 3, 3)


def test_a_finished_job_is_marked_seen_from_the_inbox(home):
    d = _finished_job(home)
    assert inbox.act(home, f"j:{d.name}", "done") == {"ref": f"j:{d.name}", "seen": True}
    assert jobs.read_job(d)[0]["seen_at"]
    assert inbox.counts(home)["done"] == 0


def test_the_summary_counts_new_alerts(home):
    raise_clash(home, now=datetime.now(timezone.utc))
    assert views.summary(home)["counts"]["alerts"] == 1


def test_serve_lists_and_acts_on_inbox_items(home):
    from ombro.serve.app import build_app

    c = TestClient(build_app(TOKEN, home=home), base_url="http://127.0.0.1")
    item, _ = raise_clash(home, now=datetime.now(timezone.utc))
    _finished_job(home)
    r = c.get("/inbox", headers=HEADERS)
    assert r.status_code == 200
    assert {row["kind"] for row in r.json()["items"]} == {"done", "heads-up"}
    assert r.json()["counts"]["heads_up"] == 1
    only = c.get("/inbox?kind=heads-up,idea", headers=HEADERS).json()
    assert [row["ref"] for row in only["items"]] == [f"i:{item.ref}"]
    r = c.post(f"/inbox/i:{item.ref}/snooze", headers=HEADERS, content=json.dumps({"until": "2h"}))
    assert r.status_code == 200 and r.json()["counts"]["heads_up"] == 0
    r = c.post("/inbox/i:nothing/done", headers=HEADERS, content="{}")
    assert r.status_code == 400


def test_the_cli_lists_and_acts(home, capsys):
    from ombro.cli import main

    item, _ = raise_clash(home, now=datetime.now(timezone.utc))
    assert main(["inbox"]) == 0
    out = capsys.readouterr().out
    assert "Heads-up" in out and "clashes with the dentist" in out
    assert main(["inbox", "done", f"i:{item.ref}"]) == 0
    assert "done" in capsys.readouterr().out
    assert main(["inbox"]) == 0
    assert "Nothing in your Inbox." in capsys.readouterr().out


def test_a_tick_tidies_the_inbox(home):
    from ombro import schedules

    item, _ = raise_clash(
        home,
        now=datetime.now(timezone.utc) - timedelta(days=10),
        expires=datetime.now(timezone.utc) - timedelta(days=9),
    )
    res = schedules.tick(home)
    assert not item.path.exists()
    assert any(line.startswith("inbox: tidied 1") for line in res.lines)
