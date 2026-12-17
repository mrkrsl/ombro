"""A brief made in a chat carries the chat into its job: the words, the task as Ombro wrote it and any
draft in it, so nothing rests on the interview copying them into the spec. Invented work, no network."""

from __future__ import annotations

import pytest

from ombro import attachments, fake, jobs, mdfile, report
from ombro.chat import BRIEF_CHAT_CHARS
from ombro.settings import load_limits
from test_chat import SPEC_ARGS, ChatSession

DRAFT = "## Episode 1: The kettle\n\nOpens on the invented Lowtown kettle fair.\n\n## Episode 2: The lid\n"
PLAN = "Episode one could open on the kettle fair, then turn on the missing lid."


def briefed(home, *, said: str = PLAN, then: list | None = None) -> ChatSession:
    s = ChatSession(home)
    s(
        [
            fake.say(said),
            fake.call("offer_work", {"summary": "The series outline", "task": "Finish this draft.\n\n" + DRAFT}),
            fake.call("propose", SPEC_ARGS),
            fake.say("Saved."),
        ],
        ["Let's plan a teapot series. Keep the lid for the end.", "Make it a document", "brief it", "a", "Thanks"],
    )
    return s


def job_from_spec(home, **kw):
    meta, body = mdfile.read(home.specs_dir / "find-teapots.md")
    return jobs.create_job(home, ["default"], meta, body, load_limits(home), source="test", **kw)


def test_the_job_is_given_the_chat_and_the_draft_though_the_spec_has_neither(home):
    briefed(home)
    _, spec = mdfile.read(home.specs_dir / "find-teapots.md")
    assert "kettle fair" not in spec  # the interview left the draft out, as it did on 17 Dec 2026
    job = job_from_spec(home)
    given = (job / "workspace" / "inputs" / "chat.md").read_text()
    assert DRAFT.strip() in given and PLAN in given and "Keep the lid for the end." in given
    assert given.index("Keep the lid") < given.index(PLAN)  # oldest first
    assert "Ombro proposed" not in given  # the spec isn't said twice
    brief = (job / "spec.md").read_text()
    assert brief.count(attachments.CHAT_HEADING) == 1 and "workspace/inputs/chat.md" in brief
    assert "Read it before anything else" in brief and "the brief wins" in brief


def test_a_restart_names_the_chat_once_and_a_scheduled_run_reads_it_only_if_needed(home):
    briefed(home)
    job = job_from_spec(home)
    again = jobs.create_job(home, ["default"], *mdfile.read(job / "spec.md"), load_limits(home), source="test")
    assert (again / "spec.md").read_text().count(attachments.CHAT_HEADING) == 1
    scheduled = (job_from_spec(home, extra={"schedule": "daily"}) / "spec.md").read_text()
    assert "Read it before anything else" not in scheduled and "scheduled run" in scheduled


def test_the_interview_is_told_the_job_gets_the_chat(home):
    s = briefed(home)
    opening = s.client.calls[2]["messages"][1]["content"]
    assert "workspace/inputs/chat.md" in opening and PLAN in opening


def test_a_long_chat_gives_its_latest_words_and_says_what_is_left_out(home):
    s = briefed(home, said="An early idea. " + "x" * BRIEF_CHAT_CHARS)
    given = (job_from_spec(home) / "workspace" / "inputs" / "chat.md").read_text()
    assert "An early idea." not in given and "Make it a document" in given and DRAFT.strip() in given
    assert "entries are left out" in given and len(given) < attachments.TEXT_CHARS // 2
    assert s.chat.specs == ["find-teapots"]


def test_the_chat_and_attached_files_are_not_listed_as_what_the_job_made(home):
    """Were they, a job whose answer belongs in its report would lose it (report.result_in_report)."""
    briefed(home)
    job = job_from_spec(home)
    assert report.gather_facts(home, job, "completed")["other_files"] == []


def test_changing_a_spec_keeps_its_files_and_the_chat_it_came_from(home, tmp_path):
    briefed(home)
    path = home.specs_dir / "find-teapots.md"
    meta, body = mdfile.read(path)
    notes = tmp_path / "notes.txt"
    notes.write_text("Invented notes")
    mdfile.write(path, {**meta, "inputs": [str(notes)]}, body)
    s = ChatSession(home)
    s(
        [
            fake.call("offer_brief", {"summary": "Add a third episode", "revise": "find-teapots"}),
            fake.call("propose", SPEC_ARGS),
            fake.say("Changed."),
        ],
        ["Add a third episode about spouts", "y", "a", "Thanks"],
    )
    meta, _ = mdfile.read(path)
    assert meta["inputs"] == [str(notes)] and len(meta["from_chat"]) == 2
    given = (job_from_spec(home) / "workspace" / "inputs" / "chat.md").read_text()
    assert given.index("kettle fair") < given.index("third episode about spouts")


@pytest.mark.parametrize("gone", [True, False])
def test_a_spec_whose_chat_is_gone_still_starts(home, gone):
    briefed(home)
    meta, _ = mdfile.read(home.specs_dir / "find-teapots.md")
    if gone:
        for p in meta["from_chat"]:
            attachments.Path(p).unlink()
    assert (attachments.CHAT_HEADING in (job_from_spec(home) / "spec.md").read_text()) is not gone
