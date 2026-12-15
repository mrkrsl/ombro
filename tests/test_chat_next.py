"""After a job: the next task Ombro may suggest (jobs started from a chat only), an idea in the Hub; the
offer in the chat that jobs from before 0.12.0 still have, with Brief it / Not now; and the end of a brief, which asks now, on a schedule or later. No network."""

from __future__ import annotations

from types import SimpleNamespace

from conftest import LEAD_REPORT
from ombro import fake, followups, hub, initiative, jobs
from ombro.chat import Chat
from ombro.session import Session, job_ended, next_offer
from ombro.settings import set_proactivity
from test_chat import ChatSession

NEXT = fake.call(
    "suggest_next",
    {"task": "Draft replies to the three supplier emails", "why": "Three need an answer by Friday."},
)


def next_calls(job) -> list[dict]:
    return [c for c in job.client.calls if any(t["function"]["name"] == "no_next" for t in c["tools"] or [])]


def test_a_job_from_a_chat_may_suggest_a_next_task(job, home):
    assert job([fake.finish(), NEXT, LEAD_REPORT], chat="20261207-0900-abc123") == "completed"
    [it] = hub.items(home)
    assert (it.kind, it.title) == ("idea", "Draft replies to the three supplier emails")
    assert it.body == "Three need an answer by Friday." and it.meta["action"] == "brief"
    assert it.meta["job_id"] == job.meta["job_id"] and it.meta["source"] == f"job:{job.meta['job_id']}"
    assert job.meta["next_idea"] == {"ref": it.ref, "task": it.title}
    e = job_ended(home, job.meta["job_id"])
    assert (e.idea.ref, e.idea.title, e.idea.why) == (f"i:{it.ref}", it.title, it.body)
    assert [(o.label, o.command) for o in e.next_offers] == [("Brief it", f"/take-up i:{it.ref}")]
    hub.set_status(home, it.ref, "done")
    e = job_ended(home, job.meta["job_id"])
    assert e.idea is None and e.next_offers == []  # taken up: not offered again


def test_a_next_task_is_outside_the_days_ideas(job, home):
    hub.raise_item(home, kind="idea", title="An idea nobody has read yet", source="initiative")
    assert initiative.room(home) == 0
    job([fake.finish(), NEXT, LEAD_REPORT], chat="c1")
    assert "next_idea" in job.meta


def test_a_next_task_comes_round_again_with_its_job_unless_you_said_no(job, home):
    job([fake.finish(), NEXT, LEAD_REPORT], chat="c1")
    job([fake.finish(), NEXT, LEAD_REPORT], chat="c1")  # the same work, the week after
    assert len(hub.items(home)) == 2 and "next_idea" in job.meta
    hub.not_this_kind(home, job.meta["next_idea"]["ref"])
    job([fake.finish(), NEXT, LEAD_REPORT], chat="c1")
    assert "next_idea" not in job.meta


def test_a_next_task_takes_none_of_the_days_room(job, home):
    job([fake.finish(), NEXT, LEAD_REPORT], chat="c1")
    assert "next_idea" in job.meta and initiative.room(home) == 1


def test_proactivity_off_suggests_no_next_task(job, home):
    set_proactivity(home, "off")
    job([fake.finish(), LEAD_REPORT], chat="c1")
    assert next_calls(job) == []


def old_offer(job):
    """A job from before 0.12.0, whose next task is offered in its chat."""
    job([fake.finish(), LEAD_REPORT])
    s = {"task": "Draft replies to the three supplier emails", "why": "Three need an answer by Friday."}
    jobs.update_job(job.job_dir, next_suggestion=s)
    return job.meta["job_id"]


def test_a_job_from_before_still_offers_its_next_task_in_the_chat(job, home):
    job_id = old_offer(job)
    e = job_ended(home, job_id)
    assert e.next_text.startswith("A next step, if you'd like it: Draft replies to the three supplier emails.")
    assert [(o.label, o.command) for o in e.next_offers] == [
        ("Brief it", f"/next {job_id}"),
        ("Not now", f"/next {job_id} no"),
    ]


def test_scheduled_and_other_jobs_with_no_chat_are_not_asked(job):
    job([fake.finish(), LEAD_REPORT])
    assert next_calls(job) == [] and "next_idea" not in job.meta


def test_no_next_task_records_nothing(job):
    job([fake.finish(), fake.call("no_next", {"reason": "routine"}), LEAD_REPORT], chat="c1")
    assert len(next_calls(job)) == 1 and "next_idea" not in job.meta


def test_what_was_declined_before_is_given_to_the_call(job, home):
    followups.declined(home, "Tidy the inbox again")
    job([fake.finish(), fake.call("no_next", {}), LEAD_REPORT], chat="c1")
    (call,) = next_calls(job)
    assert "Tidy the inbox again" in call["messages"][1]["content"]


def test_not_now_is_kept_and_answered_once(job, home):
    job_id = old_offer(job)
    chat = ChatSession(home)
    chat([], [f"/next {job_id} no", f"/next {job_id}"])
    assert "Fine, I'll leave it." in chat.output and "already answered" in chat.output
    assert "Draft replies to the three supplier emails" in followups.declined_text(home)
    assert next_offer(job_id, job.job_dir) == ("", [])


def test_brief_it_starts_the_brief_from_the_suggestion(job, home, monkeypatch):
    job_id = old_offer(job)
    briefed = []
    monkeypatch.setattr(Chat, "_brief", lambda self, crews, opening, revise=None: briefed.append(opening))
    ChatSession(home)([], [f"/next {job_id}"])
    (opening,) = briefed
    assert "Draft replies to the three supplier emails" in opening and f"follows on from job {job_id}" in opening


def test_the_chat_tells_the_lead_it_was_offered(job, home):
    job([fake.finish(), NEXT, LEAD_REPORT], chat="c1")
    job_id = job.meta["job_id"]
    s = ChatSession(home)
    s([fake.say("Hi.")], ["Hello"])
    s.chat.note_job(job_id)
    s.chat.job_ended(job_id, "Your job is done.", "completed")
    assert "Don't offer it again yourself" in s.chat.pending_note


# -- the end of a brief ---------------------------------------------------------


class StubUI:
    def __init__(self, answer):
        self.answer, self.asked, self.said = answer, [], []

    def ask(self, f):
        self.asked.append(f)
        return self.answer

    def say(self, text, **kw):
        self.said.append(text)

    def show(self, event):
        pass


def stub_chat(wish=""):
    turns = []
    return SimpleNamespace(
        schedule_wish=wish,
        transcript=SimpleNamespace(note=lambda text: None),
        app_turn=turns.append,
        note_job=lambda job_id: None,
        turns=turns,
    )


def session(home, answer, wish=""):
    started = []
    s = Session(home, StubUI(answer), start_job=lambda spec, roles: started.append(spec) or "job-1")
    s.chat = stub_chat(wish)
    return s, started


def test_a_saved_brief_asks_now_on_a_schedule_or_later(home, monkeypatch):
    monkeypatch.setattr(jobs, "job_name", lambda job_id: "Invented")
    s, started = session(home, "now")
    s.after_brief("weekly-review")
    (f,) = s.ui.asked
    assert f.kind == "choice" and [o.key for o in f.options] == ["now", "schedule", "later"]
    assert started == ["weekly-review"] and s.chat.turns == []


def test_on_a_schedule_hands_back_to_ombro_to_offer_it(home):
    s, started = session(home, "schedule")
    s.after_brief("weekly-review")
    assert started == []
    (note,) = s.chat.turns
    assert "'weekly-review'" in note and "offer_schedule" in note


def test_later_starts_nothing(home):
    s, started = session(home, "later")
    s.after_brief("weekly-review")
    assert started == [] and s.chat.turns == [] and "It's saved." in s.ui.said[0]


def test_asked_for_a_schedule_before_the_brief_it_offers_that_straight_away(home):
    s, started = session(home, "now", wish="every Monday at 9")
    s.after_brief("weekly-review")
    assert s.ui.asked == [] and started == []
    (note,) = s.chat.turns
    assert "every Monday at 9" in note and "offer_schedule" in note
    assert s.chat.schedule_wish == ""


def test_schedule_add_in_a_chat_asks_ombro_to_set_it_up(home):
    from ombro.flows import Flows

    chat = stub_chat()
    flows = Flows(SimpleNamespace(home=home, ui=StubUI(None), ensure_chat=lambda: chat))
    flows.cmd_schedule(["add", "weekly-review", "every", "Monday"], "add weekly-review every Monday")
    (note,) = chat.turns
    assert "/schedule add 'weekly-review every Monday'" in note and "offer_schedule" in note
