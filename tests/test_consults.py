"""Consults: the Lead asks one crew member something mid-chat, and the chat carries on. The crew
member works in a thread, in a folder of the chat's own (never in jobs/), only reads, and its
answer comes back into the chat, credited to it. Invented work, scripted models, no network."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from ombro import attachments, consults, fake
from ombro.fake import ScriptedClient
from ombro.settings import load_limits
from test_chat import ChatSession

ANSWER = "Three invented comparables: Lumen & Co, Paper Moon and Harbour Glow."


def asks(why="pulling comparables", role="researcher") -> dict:
    return {
        **fake.call(
            "ask_crew",
            {"role": role, "request": "Find three invented comparables for a lantern maker.", "why": why},
        ),
        "needs": "ask_crew",
    }


def lead(text: str) -> dict:
    return {**fake.say(text), "needs": "ask_crew"}  # the chat's calls offer ask_crew; the consult's don't


def crew(text: str = ANSWER) -> dict:
    return {**fake.result(text), "needs": "submit_result"}  # the crew member's call offers submit_result


def after_consults(chat: ChatSession, text: str):
    """An answer typed once every consult has ended, as when the user replies a little later."""

    def answer(prompt):
        for c in list(chat.chat.consults.values()):
            if c.thread is not None:
                c.thread.join(timeout=10)
        return text

    return answer


def test_the_lead_asks_a_crew_member_and_its_answer_comes_back_credited(home):
    chat = ChatSession(home)
    chat(
        [
            asks(),
            lead("I've asked the researcher for comparables. Meanwhile: who is it for?"),
            crew(),
            lead("Building on the researcher's three…"),
        ],
        ["Let's brainstorm a lantern business.", after_consults(chat, "Tea rooms, mostly."), "/quit"],
    )
    (c,) = chat.chat.consults.values()
    assert c.status == "done" and c.answer == ANSWER and c.title == "the researcher"
    out = chat.output
    assert "The researcher is on it: pulling comparables" in out
    assert f"From the researcher: {ANSWER}" in out
    assert f"**Note:** From the researcher: {ANSWER}" in chat.transcript  # kept in the chat's record
    # The Lead was told, with the next message, and asked to build on it.
    nxt = [call for call in chat.client.calls if any(t["function"]["name"] == "ask_crew" for t in call["tools"])][-1]
    user = [m for m in nxt["messages"] if m["role"] == "user"][-1]["content"]
    assert ANSWER in user and "build on it" in user and user.endswith("Tea rooms, mostly.")
    # Not a job: nothing in jobs/, and the consult's folder is the chat's own.
    assert not home.jobs_dir.is_dir() or not list(home.jobs_dir.iterdir())
    assert c.folder.parent == attachments.files_dir(home) / "chats" / chat.chat.id / "consults"
    assert (c.folder / "journal.jsonl").read_text()
    # Its tokens count towards the chat.
    assert chat.chat.gate.usage.model_calls >= 3


def test_an_unknown_crew_member_is_refused_with_who_there_is(home):
    chat = ChatSession(home)
    chat([asks(role="astronomer"), lead("Let me answer that myself.")], ["Ask the astronomer.", "/quit"])
    (reply,) = [r for r in chat.tool_replies() if "error" in r]
    assert "astronomer" in reply["error"] and "researcher" in reply["error"]
    assert not chat.chat.consults


def test_two_at_most_run_at_once(home):
    chat = ChatSession(home)
    busy = [
        SimpleNamespace(status="running", stop=lambda reason: None, thread=None) for _ in range(consults.MAX_RUNNING)
    ]

    def two_running(prompt):
        chat.chat.consults.update({f"busy{i}": b for i, b in enumerate(busy)})
        return "Ask the researcher too."

    chat([asks(), lead("I'll answer myself.")], [two_running, "/quit"])
    assert any("already working" in r.get("error", "") for r in chat.tool_replies())


def test_a_consult_stopped_says_so_and_the_lead_is_told(home, tmp_path):
    client = ScriptedClient([crew()])
    c = consults.prepare(
        home,
        tmp_path / "chat",
        "default",
        "researcher",
        "Find comparables.",
        "",
        load_limits(home),
        client_factory=lambda spec: client,
    )
    c.stop()
    consults.run(c)
    assert c.status == "stopped" and not c.answer and not client.calls


def researcher_with_tools(home, *tools):
    from conftest import write_role

    write_role(home, "researcher", max_steps=10, tools=list(tools))


def test_a_consult_has_the_room_a_jobs_brief_has(home, tmp_path):
    """16 Dec 2026: a writer asked in a chat ran out of calls at 15, whatever its max_steps and the level said."""
    from conftest import write_role

    write_role(home, "researcher", max_steps=100, tools=["workspace.write"])
    base = load_limits(home)

    def prepared(left, replies=()):
        client = ScriptedClient(list(replies))
        return consults.prepare(
            home,
            tmp_path / "chat",
            "default",
            "researcher",
            "Write it.",
            "",
            base,
            client_factory=lambda s: client,
            left=left,
        )

    writes = [
        {**fake.call("workspace__write", {"path": f"workspace/part-{i}.md", "content": "x"}), "needs": "submit_result"}
        for i in range(30)
    ]
    c = prepared(None, [*writes, crew("Written.")])
    assert c._role.max_steps is None  # no count of model calls unless set by hand
    limits = c.engine.gate.limits
    assert (limits.max_tokens, limits.job_timeout) == (base.max_tokens, base.job_timeout)
    consults.run(c)
    assert c.status == "done" and c.usage.model_calls == 31, c.reason
    # Its tokens count towards the chat's, so it never has more than the chat has left.
    assert prepared(60_000).engine.gate.limits.max_tokens == 60_000


def test_a_consult_that_runs_out_names_what_it_saved(home):
    from conftest import write_role

    write_role(home, "researcher", max_steps=2, tools=["workspace.write"])
    chat = ChatSession(home)
    writes = [
        {**fake.call("workspace__write", {"path": f"workspace/part-{i}.md", "content": "x"}), "needs": "submit_result"}
        for i in range(2)
    ]
    chat(
        [asks(), lead("I've asked the researcher."), *writes, lead("It ran out; here is what it saved.")],
        ["Write it up.", after_consults(chat, "Go on."), "/quit"],
    )
    (c,) = chat.chat.consults.values()
    assert c.status == "stopped" and c.files == ["workspace/part-0.md", "workspace/part-1.md"]
    nxt = [call for call in chat.client.calls if any(t["function"]["name"] == "ask_crew" for t in call["tools"])][-1]
    user = [m for m in nxt["messages"] if m["role"] == "user"][-1]["content"]
    assert "It saved: workspace/part-0.md, workspace/part-1.md" in user


def test_a_consult_edits_a_shared_doc_backed_up_and_says_what_it_changed(home, tmp_path, monkeypatch):
    from ombro import folders

    me = tmp_path / "user"
    (me / "Documents" / "Plans").mkdir(parents=True)
    (me / "Documents" / "Plans" / "launch.md").write_text("# Launch\n\nPrice: TBC.\n")
    monkeypatch.setenv("HOME", str(me))
    folders.add(home, me / "Documents" / "Plans", "plans", "write")
    researcher_with_tools(home, "workspace.read", "workspace.write", "workspace.edit")
    client = ScriptedClient(
        [
            {
                **fake.call(
                    "workspace__edit", {"path": "shared/plans/launch.md", "old": "Price: TBC.", "new": "Price: £38."}
                ),
                "needs": "submit_result",
            },
            crew("Set the price in the launch plan to £38."),
        ]
    )
    c = consults.prepare(
        home,
        tmp_path / "chat",
        "default",
        "researcher",
        "Put the price in the plan.",
        "",
        load_limits(home),
        client_factory=lambda spec: client,
    )
    consults.run(c)
    assert c.status == "done", c.reason
    assert (me / "Documents" / "Plans" / "launch.md").read_text() == "# Launch\n\nPrice: £38.\n"
    assert c.changed == ["shared/plans/launch.md"]
    assert (c.folder / "backup").is_dir()  # backed up first, as a job's folders are


@pytest.mark.parametrize("said", [True, False, None])
def test_a_consult_asks_in_the_chat_before_it_reaches_outside(home, tmp_path, said, monkeypatch):
    from conftest import fake_sent, use_fake_mcp
    from ombro import journal
    from ombro.tools import wire_name
    from ombro.ui import UI

    record = tmp_path / "sent.jsonl"
    use_fake_mcp(home, record)
    researcher_with_tools(home, "mcp.fake.post_message")
    monkeypatch.setattr(consults, "ANSWER_WAIT", 1.0)
    asked = []

    class Window(UI):
        def show(self, event):
            asked.append(getattr(event, "text", ""))

        def post(self, event):
            pass

        def ask(self, f):
            asked.append(f.label)
            return said

    chat = ChatSession(home)
    chat([], ["/quit"])
    chat.chat.ui = Window()
    if said is not None:  # the interface asks on the conversation's thread when the question comes
        chat.chat.on_consult_question = lambda: threading.Thread(target=chat.chat.ask_consult_questions).start()
    post = fake.call(
        wire_name("mcp.fake.post_message"), {"channel": "news", "text": "Price set.", "reason": "To say so."}
    )
    chat.client._queue.extend([{**post, "needs": "submit_result"}, crew("Told the channel.")])
    chat.chat._ask_crew({"role": "researcher", "request": "Tell the channel the price is set.", "why": "telling"})
    (c,) = chat.chat.consults.values()
    c.thread.join(timeout=20)
    actions = [e["action"] for e in journal.read(c.folder / "journal.jsonl")]
    sent = [x["tool"] for x in fake_sent(record)]
    if said:
        assert "The researcher would like to use mcp.fake.post_message: To say so." in asked
        assert "approved" in actions and sent == ["post_message"]
    else:
        assert sent == [] and ("declined" if said is False else "unanswered") in actions
    assert not outbox_files(c.folder)  # never staged: nothing waits in the Hub


def outbox_files(folder):
    return [p for p in (folder / "outbox").iterdir()] if (folder / "outbox").is_dir() else []


def test_a_consult_that_finds_the_work_bigger_stops_and_the_lead_offers_a_brief(home):
    chat = ChatSession(home)
    bigger = crew(f"{consults.BIGGER} the plan needs three sources read and a new 2,000-word draft.")
    chat(
        [asks(), lead("I've asked the researcher."), bigger, lead("It's bigger than it looked; shall I brief it?")],
        ["Rewrite the launch plan.", after_consults(chat, "Go on."), "/quit"],
    )
    (c,) = chat.chat.consults.values()
    assert c.bigger
    nxt = [call for call in chat.client.calls if any(t["function"]["name"] == "ask_crew" for t in call["tools"])][-1]
    user = [m for m in nxt["messages"] if m["role"] == "user"][-1]["content"]
    assert "Offer it as a brief now (offer_work)" in user


def test_a_consult_answers_while_the_chat_turn_goes_on(home, tmp_path):
    """Its answer lands from its own thread: the chat's record takes it, the window is shown it
    with post (which never takes a stop meant for the chat's turn)."""
    from ombro.ui import UI

    shown, posted = [], []

    class Window(UI):
        def show(self, event):
            shown.append(event)

        def post(self, event):
            posted.append((event, threading.current_thread().name))

        def ask(self, f):
            return f.default

    chat = ChatSession(home)
    chat([], ["/quit"])
    chat.chat.ui = Window()
    chat.client._queue.extend([crew()])
    result = chat.chat._ask_crew({"role": "researcher", "request": "Find comparables.", "why": "comparables"})
    assert result["status"] == "started"
    (c,) = chat.chat.consults.values()
    c.thread.join(timeout=10)
    assert [type(e).__name__ for e in shown] == ["ConsultStarted"]
    ((ended, thread),) = posted
    assert type(ended).__name__ == "ConsultEnded" and ended.text == ANSWER and thread.startswith("consult-")
