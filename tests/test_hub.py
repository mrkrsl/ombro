"""The Hub: alerts and ideas as files, approvals and finished jobs read where they live."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from starlette.testclient import TestClient

from ombro import followups, hub, jobs, mdfile, outbox, views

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
    return hub.raise_item(home, **{**args, **kw})


def test_an_alert_is_a_file_in_the_hub_folder(home):
    item, new = raise_clash(home, body="Move one of them?", expires=T0 + timedelta(days=2))
    assert new
    meta, body = mdfile.read(item.path)
    assert item.path.parent == home.hub_dir
    assert meta["kind"] == "heads-up" and meta["status"] == "new" and meta["urgency"] == "now"
    assert meta["key"] == "calendar:evt1:clash" and meta["expires"] == "2026-12-16T09:30:00Z"
    assert body.strip() == "Move one of them?"


def test_a_key_is_raised_once(home):
    first, _ = raise_clash(home)
    again, new = raise_clash(home)
    assert not new and again.path == first.path
    assert len(hub.items(home, now=T0)) == 1


def test_raising_an_open_key_again_brings_it_up_to_date(home):
    first, _ = raise_clash(home)
    hub.set_status(home, first.ref, "seen", now=T0)
    moved, new = raise_clash(home, title="Thursday's meeting moved to 09:30: still clashes")
    assert new and moved.path == first.path
    assert moved.status == "new" and moved.title.startswith("Thursday's meeting moved")


def test_a_closed_key_stays_closed(home):
    first, _ = raise_clash(home)
    hub.set_status(home, first.ref, "dismissed", now=T0)
    _, new = raise_clash(home, title="Something else about the same event")
    assert not new
    assert hub.items(home, now=T0) == []


def test_expired_items_leave_the_hub_and_are_tidied_later(home):
    item, _ = raise_clash(home, expires=T0 + timedelta(hours=1))
    assert [i.ref for i in hub.items(home, now=T0)] == [item.ref]
    later = T0 + timedelta(hours=2)
    assert hub.items(home, now=later) == []
    assert hub.tidy(home, now=later) == 0
    assert mdfile.read(item.path)[0]["status"] == "expired"
    assert hub.tidy(home, now=T0 + timedelta(days=hub.TIDY_DAYS + 1)) == 1
    assert not item.path.exists()


def test_snoozed_items_come_back(home):
    item, _ = raise_clash(home)
    hub.snooze(home, item.ref, T0 + timedelta(hours=3), now=T0)
    assert hub.items(home, now=T0 + timedelta(hours=1)) == []
    [back] = hub.items(home, now=T0 + timedelta(hours=4))
    assert back.ref == item.ref
    with pytest.raises(hub.HubError):
        hub.snooze(home, item.ref, T0 - timedelta(hours=1), now=T0)


def test_one_back_from_its_snooze_is_new_until_it_is_opened(home):
    item, _ = raise_clash(home)
    ref, back = f"i:{item.ref}", T0 + timedelta(hours=4)
    hub.snooze(home, item.ref, T0 + timedelta(hours=3), now=T0)
    [row] = hub.page(home, now=back)
    assert row["state"] == "new" and hub.counts(home, now=back)["new"] == 1
    assert hub.act(home, ref, "seen", now=back)["status"] == "seen"
    [row] = hub.page(home, now=back)
    assert row["state"] == "completed" and hub.counts(home, now=back)["new"] == 0
    assert "snoozed_until" not in hub.find(home, ref).meta


def test_opening_one_still_snoozed_leaves_its_snooze(home):
    item, _ = raise_clash(home)
    hub.snooze(home, item.ref, T0 + timedelta(hours=3), now=T0)
    assert hub.set_status(home, item.ref, "seen", now=T0 + timedelta(hours=1)).status == "snoozed"
    assert hub.page(home, now=T0 + timedelta(hours=1)) == []
    assert [row["state"] for row in hub.page(home, now=T0 + timedelta(hours=4))] == ["new"]


def test_snooze_choices():
    assert hub.snooze_until("3h", T0) == T0 + timedelta(hours=3)
    assert hub.snooze_until("tomorrow", T0).astimezone().hour == 9
    with pytest.raises(hub.HubError):
        hub.snooze_until("whenever", T0)


def test_seen_never_reopens_or_closes(home):
    item, _ = raise_clash(home)
    hub.set_status(home, item.ref, "done", now=T0)
    assert hub.set_status(home, item.ref, "seen", now=T0).status == "done"


def test_not_this_kind_is_kept_with_the_declined_next_tasks(home):
    followups.declined(home, "Tidy the mail again")
    item, _ = raise_clash(home)
    hub.act(home, f"i:{item.ref}", "not_this_kind", now=T0)
    kept = followups.declined_text(home)
    assert "Tidy the mail again" in kept and "Alert: Thursday's 10:00 clashes with the dentist" in kept
    assert hub.items(home, now=T0) == []


def test_declined_next_is_moved_into_not_interested(home):
    old = home.lead_dir / "declined-next.md"
    mdfile.write(old, {}, "Old words.\n\n- 2026-12-01: Draft the supplier emails\n")
    assert "Draft the supplier emails" in followups.declined_text(home)
    assert not old.exists() and followups.not_interested_path(home).is_file()


def test_bad_refs_are_refused(home):
    for ref in ("", "../secrets/keys", ".lock", "i:nothing-here"):
        with pytest.raises(hub.HubError):
            hub.find(home, ref)
    with pytest.raises(hub.HubError):
        hub.act(home, "a:some-job-1", "done")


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
    rows = hub.feed(home)
    assert [r["kind"] for r in rows][0] == "needs-you"
    assert {r["kind"] for r in rows} == {"needs-you", "done", "heads-up"}
    done = next(r for r in rows if r["kind"] == "done")
    assert done["ref"] == f"j:{d.name}" and done["title"] == "Find three cheap flights to Lisbon"
    c = hub.counts(home)
    assert (c["needs-you"], c["done"], c["heads-up"], c["total"], c["new"]) == (1, 1, 1, 3, 3)


def test_a_finished_job_is_marked_seen_from_the_hub(home):
    d = _finished_job(home)
    assert hub.act(home, f"j:{d.name}", "done") == {"ref": f"j:{d.name}", "seen": True}
    assert jobs.read_job(d)[0]["seen_at"]
    assert hub.counts(home)["done"] == 0


def test_the_summary_counts_new_alerts(home):
    raise_clash(home, now=datetime.now(timezone.utc))
    assert views.summary(home)["counts"]["alerts"] == 1


def test_serve_lists_and_acts_on_hub_items(home):
    from ombro.serve.app import build_app

    c = TestClient(build_app(TOKEN, home=home), base_url="http://127.0.0.1")
    item, _ = raise_clash(home, now=datetime.now(timezone.utc))
    _finished_job(home)
    r = c.get("/hub", headers=HEADERS)
    assert r.status_code == 200
    assert {(row["type"], row["state"]) for row in r.json()["items"]} == {("job", "new"), ("alert", "new")}
    rows = c.post(f"/hub/i:{item.ref}/star", headers=HEADERS, content="{}").json()["items"]
    assert [row["ref"] for row in rows if row["starred"]] == [f"i:{item.ref}"]
    r = c.post(f"/hub/i:{item.ref}/snooze", headers=HEADERS, content=json.dumps({"until": "2h"}))
    assert r.status_code == 200 and [row["type"] for row in r.json()["items"]] == ["job"]
    assert c.post("/hub/i:nothing/done", headers=HEADERS, content="{}").status_code == 400


def test_the_cli_lists_and_acts(home, capsys):
    from ombro.cli import main

    item, _ = raise_clash(home, now=datetime.now(timezone.utc))
    assert main(["hub"]) == 0
    out = capsys.readouterr().out
    assert "Alert" in out and "clashes with the dentist" in out
    assert main(["hub", "done", f"i:{item.ref}"]) == 0
    assert "done" in capsys.readouterr().out
    assert main(["hub"]) == 0
    assert "Nothing in the Hub." in capsys.readouterr().out


def test_a_tick_tidies_the_hub(home):
    from ombro import schedules

    item, _ = raise_clash(
        home,
        now=datetime.now(timezone.utc) - timedelta(days=hub.TIDY_DAYS + 3),
        expires=datetime.now(timezone.utc) - timedelta(days=hub.TIDY_DAYS + 2),
    )
    res = schedules.tick(home)
    assert not item.path.exists()
    assert any(line.startswith("hub: tidied 1") for line in res.lines)


# -- the app's Hub: every job, approval and alert, by state -----------------------------------


def _states(home, **kw):
    return {row["ref"]: row["state"] for row in hub.page(home, **kw)}


def test_a_job_goes_from_running_to_new_to_completed(home):
    d = _finished_job(home, status="running")
    jobs.update_job(d, pid=os.getpid(), started_at="2026-12-14T09:00:00Z")
    [row] = hub.page(home)
    assert (row["type"], row["state"], row["preview"], row["removable"]) == ("job", "running", "", False)
    assert row["when"] == "2026-12-14T09:00:00Z"
    (d / "report.md").write_text("# Report\n\n## Summary\n\n- The **cheapest** is [£41](https://x.example).\n\nMore.\n")
    jobs.update_job(d, status="completed")
    [row] = hub.page(home)
    assert (row["state"], row["preview"]) == ("new", "The cheapest is £41.")
    jobs.mark_seen(d)
    assert _states(home) == {f"j:{d.name}": "completed"}


def test_an_approval_is_new_until_it_is_decided(home):
    d = _finished_job(home, seen="2026-12-14T09:20:00Z")
    _staged(home, d)
    [approval] = [r for r in hub.page(home) if r["type"] == "approval"]
    assert (approval["state"], approval["preview"], approval["removable"]) == ("new", "hello", False)
    with pytest.raises(hub.HubError, match="approve or decline"):
        hub.act(home, approval["ref"], "remove")
    [a] = outbox.actions(d)
    mdfile.write(a.path, {**a.meta, "status": "declined"}, "")
    assert _states(home)[approval["ref"]] == "completed"
    hub.act(home, approval["ref"], "remove")
    assert approval["ref"] not in _states(home) and len(outbox.actions(d)) == 1  # only off the list


def test_an_alert_is_new_until_it_is_opened_and_stays_when_it_expires(home):
    seen, _ = raise_clash(home, body="Move **one** of them?")
    late, _ = raise_clash(home, key="late", title="Trains", expires=T0 + timedelta(hours=1))
    assert set(_states(home, now=T0).values()) == {"new"}
    assert next(r for r in hub.page(home, now=T0) if r["ref"] == f"i:{seen.ref}")["preview"] == "Move one of them?"
    hub.act(home, f"i:{seen.ref}", "seen", now=T0)
    assert _states(home, now=T0 + timedelta(hours=2)) == {f"i:{seen.ref}": "completed", f"i:{late.ref}": "completed"}


def test_starring_keeps_an_items_state_and_removing_unstars_it(home):
    d = _finished_job(home)
    ref = f"j:{d.name}"
    hub.act(home, ref, "star")
    [row] = hub.page(home)
    assert row["starred"] and row["state"] == "new"
    hub.act(home, ref, "unstar")
    assert not hub.page(home)[0]["starred"]
    hub.act(home, ref, "star")
    hub.act(home, ref, "remove")
    assert hub.page(home) == [] and hub.starred_refs(home) == set()
    assert jobs.read_job(d)[0]["cleared_at"] and (d / "report.md").is_file()


def test_a_starred_alert_is_never_tidied(home):
    item, _ = raise_clash(home)
    hub.act(home, f"i:{item.ref}", "seen", now=T0)
    hub.set_status(home, item.ref, "done", now=T0)
    hub.act(home, f"i:{item.ref}", "star")
    assert hub.tidy(home, now=T0 + timedelta(days=400)) == 0 and item.path.exists()
    hub.act(home, f"i:{item.ref}", "unstar")
    assert hub.tidy(home, now=T0 + timedelta(days=400)) == 1


def test_undoing_a_removal_puts_an_item_back_as_it_was(home):
    d = _finished_job(home)
    item, _ = raise_clash(home)
    refs = {f"j:{d.name}": "new", f"i:{item.ref}": "new"}
    for ref in refs:
        hub.act(home, ref, "remove", now=T0)
    assert _states(home, now=T0) == {}
    for ref in refs:
        hub.act(home, ref, "restore", now=T0)
    assert _states(home, now=T0) == refs
