"""Ombro's own research in a chat: after six lookups for one message it must choose how to go on, and a
brief's task says what to do rather than doing it. Invented work, scripted models, no network."""

from __future__ import annotations

from ombro import chat as chat_mod
from ombro import fake
from test_chat import ChatSession


def _chat(home):
    chat = ChatSession(home)
    chat([], ["/quit"])
    return chat.chat


def _look(c, n: int) -> list[dict]:
    """`n` lookups, each with a name of its own so none is a repeat."""
    from types import SimpleNamespace

    out = []
    for i in range(n):
        args = {"query": f"invented lanterns {c._looked} {i}"}
        out.append(c._tool(SimpleNamespace(name="web__search", arguments=args, raw_arguments=str(args)))[0])
    return out


def _stub_search(c, monkeypatch):
    tool = c.registry.get("web.search")
    monkeypatch.setattr(tool, "handler", lambda args, ctx: {"results": []})


def test_the_seventh_lookup_is_held_while_it_chooses(home, monkeypatch):
    c = _chat(home)
    _stub_search(c, monkeypatch)
    out = _look(c, 8)
    assert all("held" not in r for r in out[:6]) and all("held" in r for r in out[6:])
    assert "ask_crew" in out[6]["held"] and "offer_work" in out[6]["held"]
    assert sum("paused after 6 lookups" in e for e in c.transcript.entries) == 1


def _run(home, monkeypatch, replies, said):
    """Play a chat whose searches find nothing, and return it with what became of each lookup."""
    became = []
    chat = ChatSession(home)
    real = chat_mod.Chat._checkpoint

    def watched(self):
        out = real(self)
        became.append("held" if out else "ran")
        if not out:  # nothing is looked up for real
            _stub_search(self, monkeypatch)
        return out

    monkeypatch.setattr(chat_mod.Chat, "_checkpoint", watched)
    chat(replies, [*said, "/quit"])
    return chat, became


def _searches(n: int, about: str = "maker") -> list[dict]:
    return [fake.call("web__search", {"query": f"invented lantern {about} {i}"}) for i in range(n)]


def test_it_can_go_on_once_then_must_answer_or_hand_over(home, monkeypatch):
    answer = fake.say("Here is what I found.")
    chat, became = _run(home, monkeypatch, [*_searches(16), answer], ["Who makes paper lanterns?"])
    assert became == ["ran"] * 6 + ["held"] + ["ran"] * 6 + ["held"] * 3
    assert "Here is what I found." in chat.output and "stopped looking things up after 12" in chat.transcript


def test_your_next_message_starts_the_count_afresh(home, monkeypatch):
    replies = [*_searches(14), fake.say("So far."), *_searches(3, "seller"), fake.say("And more.")]
    _, became = _run(home, monkeypatch, replies, ["Who makes lanterns?", "Carry on."])
    assert became[-3:] == ["ran"] * 3


def test_choosing_to_have_it_done_here_lifts_the_stop(home, monkeypatch):
    offer = fake.call("offer_work", {"summary": "finding every lantern maker", "task": "List the makers."})
    replies = [*_searches(14), offer, *_searches(9, "shop"), fake.say("All of them.")]
    chat, became = _run(home, monkeypatch, replies, ["Find every lantern maker.", "do it here now"])
    assert became[-9:] == ["ran"] * 9 and "All of them." in chat.output


def test_work_you_chose_to_have_done_here_is_never_held(home, monkeypatch):
    c = _chat(home)
    _stub_search(c, monkeypatch)
    c._do_here = True
    assert not any("held" in r for r in _look(c, 9))


def test_reading_your_own_files_isnt_counted():
    assert not {"folders.read", "memory.read", "folders.list", "code.run"} & set(chat_mod.LOOKUPS)


def test_a_task_that_does_the_work_is_sent_back_once(home):
    c = _chat(home)
    long = {"summary": "a lantern report", "task": "An invented finding about lanterns. " * 120}
    out, request = c._offer_work(long)
    assert request is None and "Not offered yet" in out["error"] and "what to deliver" in out["error"]
    c.ui.ask = lambda field: "brief"
    out, request = c._offer_work(long)  # it really has to be that long
    assert request and request[3].startswith("An invented finding")


def test_a_substantial_document_brings_the_red_team_to_mind_once(home):
    from ombro import redteam

    c = _chat(home)
    long, short = {"path": "shared/n/a.md", "content": "Invented. " * 300}, {"path": "shared/n/b.md", "content": "Hi."}
    assert "Red team" in c._worth_checking(long, {"ok": True})["red_team"]
    assert "red_team" not in c._worth_checking(long, {"ok": True})  # once for each file
    assert "red_team" not in c._worth_checking(short, {"ok": True})
    other = {**long, "path": "shared/n/c.md"}
    assert "red_team" not in c._worth_checking(other, {"error": "refused"})
    redteam.save(home, enabled=False)
    assert "red_team" not in c._worth_checking(other, {"ok": True})
