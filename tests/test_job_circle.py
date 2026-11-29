"""Your circle at the end of a job: one small Lead call suggests an update or none; the report says so in one
line; the job's chat offers it once with Tell / Not now; nothing is ever sent from a job. No network."""

from __future__ import annotations

import pytest

from conftest import LEAD_REPORT
from ombro import circle, fake, jobs
from ombro.session import job_ended, pass_on_offer
from test_chat import ChatSession
from test_chat_circle import box, mark, bob, paired  # noqa: F401  (fixtures)

SUGGEST = fake.call(
    "circle__suggest",
    {
        "text": "The seed round now closes on 12 December.",
        "to": ["Bob"],
        "kind": "change",
        "why": "Bob tracks the round's dates for investors.",
    },
)


def circle_calls(job) -> list[dict]:
    return [c for c in job.client.calls if any(t["function"]["name"] == "no_update" for t in c["tools"] or [])]


def events(job, outcome=None):
    return [e for e in job.events if e.get("action") == "circle" and (outcome is None or e.get("outcome") == outcome)]


def test_a_suggestion_is_recorded_and_the_report_says_so_in_a_line(job, mark, bob, paired):
    assert job([fake.finish(), SUGGEST, LEAD_REPORT]) == "completed"
    (call,) = circle_calls(job)
    assert "Finance and investors" in call["messages"][1]["content"]
    s = job.meta["circle_suggestion"]
    assert s["names"] == ["Bob Smith"] and s["kind"] == "change" and s["to"] == [circle.me(bob)["id"]]
    assert "## Your circle" in job.report
    assert "Bob Smith may want to know: The seed round now closes on 12 December." in job.report
    assert "Nothing was sent" in job.report
    circle.scan(bob)
    assert circle.updates(bob) == []  # a job never sends


def test_no_update_says_nothing_in_the_report(job, mark, bob, paired):
    job([fake.finish(), fake.call("no_update", {"reason": "routine work"}), LEAD_REPORT])
    assert events(job, "none")[0]["note"] == "routine work"
    assert "## Your circle" not in job.report and "circle_suggestion" not in job.meta


def test_without_a_circle_there_is_no_call_and_no_record(job, mark):
    job([fake.finish(), LEAD_REPORT])
    assert circle_calls(job) == [] and events(job) == []


def test_offers_paused_after_three_nos_skip_the_call(job, mark, bob, paired):
    for i in range(3):
        circle.offered(mark, "decision", ["Bob Smith"], f"Offer {i}", accepted=False)
    job([fake.finish(), LEAD_REPORT])
    assert circle_calls(job) == [] and events(job, "skipped")


@pytest.mark.parametrize(
    "args, why",
    [
        ({"text": "x", "to": ["Zed"], "kind": "decision", "why": "w"}, "nobody called Zed"),
        ({"text": "<b>x</b>", "to": ["bob"], "kind": "decision", "why": "w"}, "HTML"),
        ({"text": "x", "to": ["bob"], "kind": "asked", "why": "w"}, "kind or why"),
        ({"text": "x", "to": ["bob"], "kind": "decision", "why": ""}, "kind or why"),
    ],
)
def test_a_bad_suggestion_is_left_out(job, mark, bob, paired, args, why):
    job([fake.finish(), fake.call("circle__suggest", args), LEAD_REPORT])
    assert why in events(job, "none")[0]["note"] and "circle_suggestion" not in job.meta


def test_the_job_ended_notice_carries_the_offer_once(job, mark, bob, paired):
    job([fake.finish(), SUGGEST, LEAD_REPORT])
    job_id = job.meta["job_id"]
    e = job_ended(mark, job_id)
    assert e.pass_on_text.startswith("Bob Smith may want to know this: “The seed round")
    assert [o.command for o in e.pass_on] == [f"/pass-on {job_id}", f"/pass-on {job_id} no"]
    assert e.pass_on[0].label == "Tell Bob"
    jobs.update_job(job.job_dir, circle_suggestion={**job.meta["circle_suggestion"], "answered": True})
    assert pass_on_offer(job_id, job.job_dir) == ("", [])


@pytest.fixture
def chat(mark):
    return ChatSession(mark)


def test_tell_them_shows_the_wording_and_sends_on_yes(job, chat, mark, bob, paired):
    job([fake.finish(), SUGGEST, LEAD_REPORT])
    job_id = job.meta["job_id"]
    chat([], [f"/pass-on {job_id}", "y", f"/pass-on {job_id}"])
    assert "Ombro offers to tell Bob Smith" in chat.output and "Why: Bob tracks" in chat.output
    assert "already answered" in chat.output
    circle.scan(bob)
    assert [u["text"] for u in circle.updates(bob)] == ["The seed round now closes on 12 December."]


def test_not_now_is_a_no_that_calibrates_later_offers(job, chat, mark, bob, paired):
    job([fake.finish(), SUGGEST, LEAD_REPORT])
    chat([], [f"/pass-on {job.meta['job_id']} no"])
    assert "Nothing was sent." in chat.output
    assert "· change · to Bob Smith: The seed round" in circle.declined_text(mark)
    assert chat.chat.update_said_no


def test_the_chat_the_job_came_from_tells_the_lead_not_to_offer_it_again(job, chat, mark, bob, paired):
    job([fake.finish(), SUGGEST, LEAD_REPORT])
    job_id = job.meta["job_id"]
    chat([fake.say("Hi.")], ["Hello"])
    chat.chat.note_job(job_id)
    chat.chat.job_ended(job_id, "Your job is done.", "completed")
    assert "Don't offer it again yourself" in chat.chat.pending_note
