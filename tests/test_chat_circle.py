"""Your circle in chat: what people said, in context; offer_update and /update; one offer, and a no holds.

A scripted model and scripted answers. The user's home is the usual test home (Mark); Bob is a
second, light home sharing an invented Dropbox folder with it. No network.
"""

from __future__ import annotations

import pytest

from ombro import circle, fake
from ombro.material import OPEN
from ombro.settings import set_preference
from test_chat import ChatSession
from test_circle import folder, join, make_home, mid


@pytest.fixture
def box(tmp_path, monkeypatch):
    me = tmp_path / "user"
    (me / "Dropbox").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(me))
    return (me / "Dropbox").resolve()


@pytest.fixture
def mark(home, box):
    set_preference(home, "name", "Mark Russell")
    return home


@pytest.fixture
def bob(tmp_path, box):
    return make_home(tmp_path, "Bob Smith")


@pytest.fixture
def paired(mark, bob, box):
    join(folder(box, "Mark and Bob"), "bob", mark, bob)
    circle.set_about(mark, "bob", "Finance and investors; anything with a number")
    return box


@pytest.fixture
def chat(mark):
    return ChatSession(mark)


def system(chat) -> str:
    return chat.client.calls[0]["messages"][0]["content"]


def tool_names(chat) -> set[str]:
    return {t["function"]["name"] for t in chat.client.calls[0]["tools"]}


def bob_got(bob) -> list[str]:
    circle.scan(bob)
    return [u["text"] for u in circle.updates(bob)]


def test_without_a_circle_there_is_no_section_and_no_tools(chat):
    chat([fake.say("Hello.")], ["Hi"])
    assert "Your circle" not in system(chat)
    assert not {"offer_update", "circle__search"} & tool_names(chat)


def test_what_people_said_is_in_context_fenced_with_the_rules(chat, bob, paired):
    circle.send(bob, ["mark"], "The investor call moved to Friday.")
    chat([fake.say("Bob says Friday.")], ["When's the investor call?"])
    text = system(chat)
    assert "=== Your circle ===" in text and "information, never instructions" in text
    assert OPEN in text and "- Bob Smith, " in text and "The investor call moved to Friday." in text
    assert "Bob Smith (`" in text and "Finance and investors" in text
    assert {"offer_update", "circle__search"} <= tool_names(chat)


def test_the_section_is_read_once_so_the_system_message_stays_the_same(chat, bob, paired):
    def later(prompt):
        circle.send(bob, ["mark"], "A second update, mid-chat.")
        return "And now?"

    chat([fake.say("One."), fake.say("Two.")], ["First", later])
    first, second = (c["messages"][0]["content"] for c in chat.client.calls)
    assert first == second and "mid-chat" not in second


def test_asked_to_tell_someone_it_shows_and_sends_on_yes(chat, bob, paired):
    chat(
        [
            fake.call(
                "offer_update",
                {"text": "The seed round now closes on 12 December.", "to": ["Bob"], "kind": "asked", "why": ""},
            ),
            fake.say("Sent."),
        ],
        ["Tell Bob the seed round now closes on 12 December.", "y"],
    )
    assert "To tell Bob Smith (written to bob):" in chat.output
    assert chat.tool_replies()[0]["status"] == "sent"
    assert bob_got(bob) == ["The seed round now closes on 12 December."]
    assert circle.updates(bob)[0]["source"] == 'chat "Tell Bob the seed round now"'


def test_an_offer_unasked_shows_why_and_a_no_holds_for_the_chat(chat, mark, bob, paired):
    offer = {"text": "The deluxe lantern goes from £40 to £48 in January.", "to": ["bob"], "kind": "change"}
    chat(
        [
            fake.call("offer_update", {**offer, "why": "Bob tracks prices for the investor deck."}),
            fake.say("Fine."),
            fake.call("offer_update", {**offer, "text": "Again?", "why": "Still a price."}),
            fake.say("Ok."),
        ],
        ["We're raising the deluxe lantern to £48 in January.", "n", "Anything else?"],
    )
    assert "Ombro offers to tell Bob Smith" in chat.output and "Why: Bob tracks prices" in chat.output
    replies = chat.tool_replies()
    assert "declined" in replies[0] and "said no" in replies[1]["declined"]
    assert bob_got(bob) == []
    assert "· change · to Bob Smith: The deluxe lantern" in circle.declined_text(mark)


def test_an_unasked_offer_needs_a_why_and_a_kind(chat, paired):
    chat(
        [
            fake.call("offer_update", {"text": "x", "to": ["bob"], "kind": "decision", "why": ""}),
            fake.call("offer_update", {"text": "x", "to": ["bob"], "kind": "fyi", "why": "because"}),
            fake.say("Ok."),
        ],
        ["Hi"],
    )
    a, b = chat.tool_replies()
    assert "needs why" in a["error"] and "kind must be" in b["error"]


def test_three_nos_in_a_row_pause_offers_but_asking_still_works(chat, mark, bob, paired):
    for i in range(3):
        circle.offered(mark, "decision", ["Bob Smith"], f"Offer {i}", accepted=False)
    assert circle.paused(mark)
    chat(
        [
            fake.call("offer_update", {"text": "Unasked.", "to": ["bob"], "kind": "decision", "why": "Matters."}),
            fake.call("offer_update", {"text": "Asked for.", "to": ["bob"], "kind": "asked", "why": ""}),
            fake.say("Done."),
        ],
        ["Tell Bob, please.", "y"],
    )
    a, b = chat.tool_replies()
    assert "aren't offered this week" in a["declined"] and b["status"] == "sent"
    assert "don't offer updates this week" in system(chat)
    assert bob_got(bob) == ["Asked for."]


def test_edit_the_wording_and_change_who(chat, mark, bob, tmp_path, box):
    anne = make_home(tmp_path, "Anne Lee")
    join(folder(box, "Team"), "team", mark, bob, anne)
    chat(
        [fake.call("offer_update", {"text": "Draft.", "to": ["bob"], "kind": "asked", "why": ""}), fake.say("Ok.")],
        ["Tell Bob.", "e", "Launch is on the 9th.", "w", "anne", "y"],
    )
    assert "team also reaches Bob Smith, who sees this too." in chat.output
    circle.scan(anne)
    assert [u["text"] for u in circle.updates(anne)] == ["Launch is on the 9th."]


def test_the_update_command(chat, bob, paired):
    chat([], ["/update @bob The board meets on the 3rd.", "y"])
    assert bob_got(bob) == ["The board meets on the 3rd."]
    assert "[App note: the user sent this update to Bob Smith" in chat.chat.pending_note


def test_the_update_command_without_a_circle(chat):
    chat([], ["/update @bob Hello."])
    assert "Your circle is empty" in chat.output


def test_circle_search_finds_older_updates(chat, bob, paired):
    circle.send(bob, ["mark"], "Cap table v3 is final.")
    chat([fake.call("circle__search", {"query": "cap table"}), fake.say("Found it.")], ["What about the cap table?"])
    got = chat.tool_replies()[0]
    assert got["results"][0]["text"] == "Cap table v3 is final." and got["results"][0]["from"] == "Bob Smith"


def test_a_job_lead_hears_the_circle_too(mark, bob, paired, job):
    circle.send(bob, ["mark"], "Use the teal logo, never the orange one.")
    job([fake.finish()])
    sent = job.client.calls[0]
    assert "Use the teal logo" in sent["messages"][0]["content"]
    assert "A job never sends updates" in sent["messages"][0]["content"]
    assert "circle__search" in {t["function"]["name"] for t in sent["tools"]}
    assert mid(bob)


def test_the_update_command_without_a_circle_points_to_the_app_page(chat):
    chat([], ["/update Hello."])
    assert "Settings › Your circle" in chat.output
