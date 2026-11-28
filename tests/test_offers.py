"""The Lead's offer of work in chat: Brief it, or Keep chatting (the default, so a slip costs nothing),
and the chat's own quick lookups. Invented work, scripted models, no network."""

from __future__ import annotations

import json

import pytest

from ombro import fake
from ombro.fake import ScriptedClient
from test_api_tool import api  # noqa: F401 - a fixture
from test_chat import ChatSession

TASK = "List three invented bakeries in Lowtown, with one line on each. Done when the list is in the report."


def offer() -> dict:
    return fake.call(
        "offer_work", {"summary": "Three bakeries in Lowtown", "title": "Bakeries in Lowtown", "task": TASK}
    )


def test_the_lead_offers_brief_it_or_keep_chatting_and_brief_it_starts_from_the_task(home):
    chat = ChatSession(home)
    chat([offer(), fake.say("Fine.")], ["Find me bakeries in Lowtown.", "brief it", "/quit"])
    asked = chat.answers.asked
    how = next(a for a in asked if "Shall I brief it as a background job, do a quick version now" in a)
    assert "live" not in how.lower() and "I'd" not in how  # no live choice, and no push either way
    assert any(a.startswith("[Brief]") for a in asked)  # the brief interview began
    interview = chat.client.calls[-1]["messages"]
    assert any(
        "The task as the Lead wrote it in the chat" in str(m.get("content")) and TASK in str(m.get("content"))
        for m in interview
    )  # the brief starts from the Lead's task, not only its summary
    assert not list(home.jobs_dir.iterdir())  # nothing started yet


def test_make_it_quick_has_the_lead_do_a_quick_version_now(home):
    chat = ChatSession(home)
    chat([offer(), fake.say("Here's a quick version: …")], ["Find me bakeries in Lowtown.", "make it quick", "/quit"])
    assert not list(home.jobs_dir.iterdir()) if home.jobs_dir.is_dir() else True
    assert not any(a.startswith("[Brief]") for a in chat.answers.asked)
    (status,) = [r["status"] for r in chat.tool_replies() if "status" in r]
    assert status.startswith("the user wants a quick version now") and "ask_crew" in status
    assert "Here's a quick version" in chat.output


def test_keeping_on_chatting_is_the_default(home):
    """A slip (Enter, or a click meant for the other button's place) costs nothing."""
    chat = ChatSession(home)
    chat([offer(), fake.say("Go on.")], ["Find me bakeries in Lowtown.", "", "/quit"])
    assert not list(home.jobs_dir.iterdir())
    assert not any(a.startswith("[Brief]") for a in chat.answers.asked)
    assert any("keep chatting" in r.get("status", "") for r in chat.tool_replies())


def test_keep_chatting_starts_nothing_and_the_chat_carries_on(home):
    chat = ChatSession(home)
    chat(
        [offer(), fake.say("Sure, let's talk it through.")], ["Find me bakeries in Lowtown.", "keep chatting", "/quit"]
    )
    assert not list(home.jobs_dir.iterdir())
    assert not any(a.startswith("[Brief]") for a in chat.answers.asked)  # no brief either
    assert any("keep chatting" in r.get("status", "") for r in chat.tool_replies())
    assert "Sure, let's talk it through." in chat.output


def test_not_now_starts_nothing(home):
    chat = ChatSession(home)
    chat([offer(), fake.say("Fine.")], ["Find me bakeries in Lowtown.", "not now", "/quit"])
    assert not list(home.jobs_dir.iterdir())
    assert any("keep chatting" in r.get("status", "") for r in chat.tool_replies())


def test_one_fake_script_serves_a_chat_and_the_job_it_starts():
    """Entries that wait for their call: how the demo profile plays a chat and its crew member with one script."""
    client = ScriptedClient(
        [
            {**fake.say("For the job."), "needs": "brief"},
            {**fake.say("For the report."), "needs": "prompt:final report"},
            fake.say("For anyone."),
        ]
    )
    chat_tools = [{"type": "function", "function": {"name": "offer_work"}}]
    job_tools = [{"type": "function", "function": {"name": "brief"}}]

    def say(tools, system=""):
        return client.complete(
            [{"role": "system", "content": system}], tools=tools, max_output_tokens=100, timeout=1
        ).content

    assert say(chat_tools) == "For anyone."
    assert say(None, "Write the final report.") == "For the report."
    assert say(job_tools) == "For the job."


# -- quick lookups in chat ------------------------------------------------------------


@pytest.mark.parametrize("yes", [True, False])
def test_chat_looks_things_up_itself_and_asks_before_it_changes_anything(home, tmp_path, yes):
    from conftest import fake_sent, use_fake_mcp
    from ombro.tools import wire_name

    record = tmp_path / "sent.jsonl"
    use_fake_mcp(home, record)
    chat = ChatSession(home)
    chat(
        [
            fake.call(wire_name("mcp.fake.find_rows"), {"query": "invented"}),
            fake.call(wire_name("mcp.fake.add_row"), {"sheet": "invented", "values": ["x"], "reason": "You asked."}),
            fake.call(
                wire_name("mcp.fake.post_message"), {"channel": "news", "text": "Added.", "reason": "To say so."}
            ),
            fake.say("Done."),
        ],
        ["Add a row about invented things and tell the channel.", "y" if yes else "n", "/quit"],
    )
    from conftest import offered_tools

    sent = {t["function"]["name"] for t in chat.client.calls[0]["tools"]}
    offered = offered_tools(chat.client.calls[0]["tools"])
    assert wire_name("mcp.fake.find_rows") in offered  # read-only: a lookup
    assert wire_name("mcp.fake.find_rows") not in sent  # listed in tools__load, not sent in full
    assert wire_name("mcp.fake.add_row") in offered and wire_name("mcp.fake.post_message") in offered
    looked, added, posted = chat.tool_replies()
    assert "error" not in looked
    assert added["status"] == "done"  # internal, under the balanced mode: done, as in a job
    if yes:  # external: only with the user's yes
        assert posted["status"] == "done"
        assert [s["tool"] for s in fake_sent(record)] == ["find_rows", "add_row", "post_message"]
    else:
        assert "declined" in posted
        assert [s["tool"] for s in fake_sent(record)] == ["find_rows", "add_row"]
    chat.chat.close()


def test_chat_uses_a_web_apis_get(home, request):
    from ombro.tools import wire_name

    fake_api = request.getfixturevalue("api")
    chat = ChatSession(home)
    chat(
        [
            fake.call(wire_name("api.podcasts.get"), {"path": "/episodes", "query": {"q": "reservoir"}}),
            fake.say("One episode."),
        ],
        ["Any episodes about the reservoir?", "/quit"],
    )
    offered = {t["function"]["name"] for t in chat.client.calls[0]["tools"]}
    assert wire_name("api.podcasts.get") in offered and wire_name("api.podcasts.request") in offered
    assert [r.method for r in fake_api.seen] == ["GET"]
    assert "pk-INVENTED" not in json.dumps(chat.tool_replies())  # the key is wiped from what comes back
