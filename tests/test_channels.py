"""Chat apps: the Telegram bridge inside a real serve, with a fake chat app and the fake model.
All names, numbers and words are invented."""

from __future__ import annotations

import json
import threading
import time

import httpx
import pytest

from ombro import fake, keys, mdfile
from ombro.channels import words
from ombro.channels.fake import FakeChat
from ombro.channels.store import Store
from ombro.channels.telegram import TOKEN_KEY, Telegram
from ombro.fake import ScriptedClient
from test_serve_sessions import APP, TOKEN, Served, loopback  # noqa: F401 - a fixture

MARK = 4242  # an invented Telegram user
STRANGER = 777
BOT_TOKEN = "123456:INVENTED-token-for-tests"


@pytest.fixture
def served(home, loopback):  # noqa: F811
    import uvicorn

    from ombro.serve import bind
    from ombro.serve.app import build_app

    keys.set_key(home, "TEST_MODEL_KEY", "sk-test-INVENTED-0123456789")
    client = ScriptedClient([])
    chat = FakeChat()
    app = build_app(
        TOKEN,
        home=home,
        client_factory=lambda spec: client,
        titles=False,
        poll_seconds=0.2,
        channel_factory=lambda h: chat,
        channel_probe=lambda token: "invented_ombro_bot",
    )
    sock = bind(0)
    server = uvicorn.Server(
        uvicorn.Config(app, log_level="warning", loop="asyncio", http="h11", ws="websockets-sansio", lifespan="on")
    )
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    s = Served(sock.getsockname()[1])
    s.client, s.app, s.chat, s.home = client, app, chat, home
    yield s
    s.http.close()
    server.should_exit = True
    thread.join(timeout=10)


def _setup(s) -> str:
    r = s.http.put("/channels/telegram", json={"token": BOT_TOKEN})
    assert r.status_code == 200, r.text
    v = r.json()["telegram"]
    assert v["set"] and v["running"] and v["bot"] == "invented_ombro_bot" and not v["paired"]
    return v["code"]


def _pair(s) -> None:
    code = _setup(s)
    s.chat.say(MARK, f"/pair {code.lower()}", name="Invented")
    s.chat.wait_for(lambda m: m.get("html", "").startswith("Paired."))
    v = s.get("/channels")["telegram"]
    assert v["paired"] and v["username"] == "" and v["name"] == "Invented" and v["code"] == ""


def test_the_token_is_kept_as_a_key_and_settings_never_show_it(served):
    _setup(served)
    assert keys.get_key(served.home, TOKEN_KEY) == BOT_TOKEN
    assert BOT_TOKEN not in json.dumps(served.get("/channels"))
    assert BOT_TOKEN not in (served.home.secrets / "channels.json").read_text()
    assert "TELEGRAM_BOT_TOKEN" in keys.key_uses(served.home)  # never tidied away as unused
    r = served.http.put("/channels/telegram", json={"token": "not a token"})
    assert r.status_code == 400


def test_strangers_and_groups_are_ignored_without_a_reply(served):
    code = _setup(served)
    served.chat.say(STRANGER, "hello?")
    served.chat.say(STRANGER, "/pair WRNG")
    served.chat.wait_for(lambda m: "isn't right" in m.get("html", ""))
    served.chat.say(MARK, f"/pair {code}", chat=-100, private=False)  # a group: ignored
    time.sleep(0.5)
    assert all(m["chat"] == STRANGER for m in served.chat.sent)  # only the code answer, to the one who tried
    assert not served.get("/channels")["telegram"]["paired"]


def test_too_many_wrong_codes_throw_the_code_away(home):
    store = Store(home)
    code = store.new_code()
    for _ in range(9):
        assert "isn't right" in store.pair("ZZZZ", STRANGER, STRANGER, "")
    assert "no longer works" in store.pair("ZZZZ", STRANGER, STRANGER, "")
    assert "no pairing code" in store.pair(code, MARK, MARK, "")


def test_a_chat_from_the_phone(served):
    _pair(served)
    served.client._queue.extend([fake.say("Hello from the **invented** Ombro. Here's `code` & <stuff>.")])
    served.chat.say(MARK, "Hello there")
    m = served.chat.wait_for(lambda m: "invented" in m.get("html", "") and "Hello from" in m["html"])
    assert m["html"] == "Hello from the <b>invented</b> Ombro. Here's <code>code</code> &amp; &lt;stuff&gt;."
    # The chat is saved with its mark, and is the one the next message goes to.
    for _ in range(100):
        name = Store(served.home).read().ombro_chat
        if name:
            break
        time.sleep(0.05)
    meta, _ = mdfile.read(served.home.chats_dir / f"{name}.md")
    assert meta["via"] == "telegram"
    assert next(c for c in served.get("/chats") if c["name"] == name)["via"] == "telegram"


def test_brief_it_shows_as_buttons_and_a_tap_answers(served):
    _pair(served)
    served.client._queue.extend(
        [
            fake.call("offer_work", {"summary": "Invented work", "title": "Invented", "task": "Do invented work."}),
            fake.say("Fine, another time."),
        ]
    )
    served.chat.say(MARK, "Do some invented work.")
    q = served.chat.wait_for(lambda m: m.get("buttons") is not None)
    labels = [b.label for row in q["buttons"].rows for b in row]
    keep = next(
        b for row in q["buttons"].rows for b in row if "chatting" in b.label.lower() or "not now" in b.label.lower()
    )
    assert len(labels) >= 2
    served.chat.tap(MARK, keep.data, message=q["message"])
    served.chat.wait_for(lambda m: m.get("html") == "Fine, another time.")
    # The buttons were taken off the question once it closed.
    for _ in range(50):
        if any(e["message"] == q["message"] and e["buttons"] is None for e in served.chat.edits):
            break
        time.sleep(0.05)
    else:
        raise AssertionError(served.chat.edits)


def test_settings_commands_stay_in_the_app(served):
    _pair(served)
    served.chat.say(MARK, "/model")
    served.chat.wait_for(lambda m: "/model is in the Ombro app" in m.get("html", ""))
    served.chat.say(MARK, "/keys")
    served.chat.wait_for(lambda m: "/keys is in the Ombro app" in m.get("html", ""))
    assert not served.client.calls  # none reached Ombro


def test_asked_in_the_chat_ombro_changes_only_the_everyday_settings(served):
    from ombro import own_settings

    _pair(served)
    changes = [{"setting": "theme", "value": "dark"}, {"setting": "approval_mode", "value": "auto"}]
    served.client._queue.extend([fake.call("settings__change", {"changes": changes}), fake.say("That's done.")])
    served.chat.say(MARK, "Go dark, and stop asking me things")
    served.chat.wait_for(lambda m: "Approval mode: make that change in the Ombro app" in m.get("html", ""))
    served.chat.wait_for(lambda m: "Appearance is now Dark" in m.get("html", "") and "Send /undo 1" in m["html"])
    assert own_settings.find(served.home, "approval_mode").read() == "balanced"


def test_status_notify_and_unpair(served):
    _pair(served)
    served.chat.say(MARK, "/status")
    served.chat.wait_for(lambda m: "No jobs are running." in m.get("html", ""))
    served.chat.say(MARK, "/notify")
    served.chat.wait_for(lambda m: m.get("html", "").startswith("Notify only"))
    assert Store(served.home).read().content == "notify"
    served.chat.say(MARK, "/unpair")
    served.chat.wait_for(lambda m: m.get("html", "").startswith("Unpaired."))
    assert not Store(served.home).read().paired
    n = len(served.chat.sent)
    served.chat.say(MARK, "Still there?")
    time.sleep(0.5)
    assert len(served.chat.sent) == n  # no longer paired: ignored


def test_a_job_ending_is_sent_with_its_report(served):
    _pair(served)
    bridge = served.app.state.serve.bridge
    e = {
        "type": "job_ended",
        "job_id": "20261207-0900-invented",
        "name": "invented",
        "status": "completed",
        "text": "It finished.",
        "summary": "Three **invented** teapots were counted.",
        "files": [],
        "waiting": 1,
    }
    served.app.state.serve.relay.publish({"type": "job", "job_id": e["job_id"], "event": e})
    m = served.chat.wait_for(lambda m: "teapots" in m.get("html", ""))
    assert "<b>invented</b>" in m["html"] and "1 item waiting" in m["html"]
    Store(served.home).change(content="notify")
    served.app.state.serve.relay.publish({"type": "job", "job_id": e["job_id"], "event": e})
    served.chat.wait_for(lambda m: m.get("html") == "A job has ended. Its handover is in Ombro.")
    Store(served.home).change(tell={"approvals": True, "jobs": False, "scheduled": True, "needs_you": True})
    n = len(served.chat.sent)
    served.app.state.serve.relay.publish({"type": "job", "job_id": e["job_id"], "event": e})
    time.sleep(0.5)
    assert len(served.chat.sent) == n
    assert bridge.running


def test_hub_notices_and_the_hub_command(served):
    from ombro import hub

    _pair(served)
    relay = served.app.state.serve.relay
    relay.publish(
        {
            "type": "notice",
            "ref": "i:x",
            "title": "Leave now",
            "body": "Trains are delayed.",
            "banner": True,
            "chat": True,
        }
    )
    served.chat.wait_for(lambda m: m.get("html") == "🔔 <b>Leave now</b>\nTrains are delayed.")
    Store(served.home).change(tell={"alerts": False})
    n = len(served.chat.sent)
    relay.publish({"type": "notice", "ref": "i:y", "title": "Quietly", "body": "", "banner": True, "chat": True})
    time.sleep(0.5)
    assert len(served.chat.sent) == n
    hub.raise_item(served.home, title="Dentist at 10:00", key="d", urgency="today")
    served.chat.say(MARK, "/hub")
    served.chat.wait_for(lambda m: "Alert: Dentist at 10:00" in m.get("html", ""))


def test_a_quiet_run_is_not_sent(served):
    _pair(served)
    e = {
        "type": "job_ended",
        "job_id": "20261207-0900-invented",
        "name": "invented",
        "status": "completed",
        "text": "It finished.",
        "files": [],
        "waiting": 0,
        "quiet": True,
    }
    n = len(served.chat.sent)
    served.app.state.serve.relay.publish({"type": "job", "job_id": e["job_id"], "event": e})
    time.sleep(0.5)
    assert len(served.chat.sent) == n


def test_a_file_sent_is_attached_to_the_next_message(served):
    _pair(served)
    served.chat.files["f1"] = b"Invented notes about teapots.\n"
    served.client._queue.extend([fake.say("I've read your invented notes.")])
    served.chat.say(MARK, "", file_id="f1", file_name="notes.txt", file_size=30)
    served.chat.wait_for(lambda m: "What would you like me to do with it?" in m.get("html", ""))
    served.chat.say(MARK, "Summarise these")
    served.chat.wait_for(lambda m: m.get("html") == "I've read your invented notes.")
    sent = json.dumps(served.client.calls[-1]["messages"])
    assert "Invented notes about teapots." in sent


def test_messages_sent_while_away_get_a_line_first(served):
    _pair(served)
    served.client._queue.extend([fake.say("Here now.")])
    served.chat.say(MARK, "Are you there?", sent=time.time() - 30)  # sent while the app was closed
    served.chat.wait_for(lambda m: m.get("html", "").startswith("Sorry, I was away"))
    served.chat.wait_for(lambda m: m.get("html") == "Here now.")


# -- words ------------------------------------------------------------------------------


def test_long_text_is_split_at_paragraphs_and_never_inside_a_tag():
    text = "\n\n".join(f"Paragraph {n} with <b>bold</b> words." * 20 for n in range(10))
    pieces = words.split(text, 1000)
    assert all(len(p) <= 1000 for p in pieces) and len(pieces) > 3
    assert all(p.count("<b>") == p.count("</b>") for p in pieces)


def test_markdown_becomes_telegram_html():
    assert words.markdown("# Title\n- one\n- [a link](https://example.invalid/x)") == (
        '<b>Title</b>\n• one\n• <a href="https://example.invalid/x">a link</a>'
    )
    assert words.markdown("```\n<x>\n```") == "<pre>&lt;x&gt;</pre>"


# -- the Telegram adapter, against recorded answers -----------------------------------


def test_telegram_reads_updates_and_sends_html():
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "getUpdates":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [
                        {
                            "update_id": 10,
                            "message": {
                                "message_id": 1,
                                "date": 1765000000,
                                "chat": {"id": MARK, "type": "private"},
                                "from": {"id": MARK, "username": "invented_mark"},
                                "text": "hi",
                            },
                        },
                        {
                            "update_id": 11,
                            "callback_query": {
                                "id": "cb1",
                                "from": {"id": MARK},
                                "data": "q:abc:0",
                                "message": {"message_id": 5, "chat": {"id": MARK, "type": "private"}},
                            },
                        },
                    ],
                },
            )
        if method == "sendMessage":
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 99}})
        if method == "getMe":
            return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})
        return httpx.Response(404, json={"ok": False, "description": "Not Found"})

    t = Telegram(lambda: BOT_TOKEN, transport=httpx.MockTransport(answer))
    got = t.receive(9, 1)
    assert [g.id for g in got] == [10, 11] and got[0].text == "hi" and got[1].tap == "q:abc:0"
    assert json.loads(seen[0].content)["offset"] == 10
    assert t.send(MARK, "<b>hi</b>").message == 99
    assert json.loads(seen[-1].content)["parse_mode"] == "HTML"
    from ombro.channels.base import ChannelError

    with pytest.raises(ChannelError) as e:
        t.me()
    assert e.value.retry is False and BOT_TOKEN not in str(e.value)


# -- approvals from the phone -------------------------------------------------------------

POST = "mcp.sheets.post_message"


def _stage(home, text: str, *, effect: str = "external"):
    from ombro import jobs, outbox
    from ombro.schedules import base_limits

    job_dir = jobs.create_job(home, ["default"], {"name": "invented"}, "# Invented\n", base_limits(home), source="test")
    a, _ = outbox.stage(
        job_dir,
        tool=POST,
        effect=effect,
        arguments={"channel": "news", "text": text},
        reason="The invented news is ready.",
        role="poster",
        input_schema={},
    )
    return a


def _approval(s, test=lambda m: True) -> dict:
    return s.chat.wait_for(lambda m: m.get("buttons") is not None and "🔔" in m.get("html", "") and test(m))


def _button(m: dict, label_start: str):
    return next(b for row in m["buttons"].rows for b in row if b.label.startswith(label_start))


def test_an_approval_waiting_comes_as_a_message_and_a_tap_declines_it(served):
    from ombro import outbox

    _pair(served)
    a = _stage(served.home, "Invented reservoir news.")
    m = _approval(served)
    assert "Post message in Sheets" in m["html"] and "Invented reservoir news." in m["html"]
    assert "The invented news is ready." in m["html"]
    assert [b.label for b in m["buttons"].rows[0]] == ["Approve", "Decline"]
    served.chat.tap(MARK, _button(m, "Decline").data, message=m["message"])
    for _ in range(100):
        if outbox.find(served.home, a.long_ref).status == "declined":
            break
        time.sleep(0.05)
    done = outbox.find(served.home, a.long_ref)
    assert done.status == "declined" and done.meta["decided_via"] == "Telegram"
    for _ in range(100):
        if any(e["message"] == m["message"] and "Declined from Telegram" in e["html"] for e in served.chat.edits):
            break
        time.sleep(0.05)
    else:
        raise AssertionError(served.chat.edits)
    assert "from Telegram" in (a.job_dir / "journal.jsonl").read_text()


def test_long_content_is_attached_and_the_yes_says_so(served):
    _pair(served)
    _stage(served.home, "\n".join(f"Line {n} of the invented newsletter." for n in range(200)))
    m = _approval(served)
    assert _button(m, "Approve").label == "Approve (full text attached)"
    sent = served.chat.wait_for(lambda x: x.get("file", "").endswith(".md"))
    assert "Line 199 of the invented newsletter." in open(sent["file"]).read()
    assert "Line 199" not in m["html"]  # only the first lines are in the message


def test_a_tap_on_something_changed_since_is_refused_and_it_is_sent_again(served):
    from ombro import outbox

    _pair(served)
    a = _stage(served.home, "First invented words.")
    m = _approval(served)
    outbox.edit(served.home, a, {"channel": "news", "text": "Second invented words."})  # in the app
    served.chat.tap(MARK, _button(m, "Approve").data, message=m["message"])
    again = _approval(served, lambda x: "Second invented words." in x["html"])
    assert again["message"] != m["message"]
    assert outbox.find(served.home, a.long_ref).status == "pending"  # nothing ran
    assert any("changed since" in t for _, t in served.chat.taps)


def test_decided_in_the_app_the_message_says_so(served):
    from ombro import outbox

    _pair(served)
    a = _stage(served.home, "Invented words.")
    m = _approval(served)
    outbox.decline(served.home, a)
    for _ in range(100):
        if any(e["message"] == m["message"] and "Declined in Ombro" in e["html"] for e in served.chat.edits):
            break
        time.sleep(0.05)
    else:
        raise AssertionError(served.chat.edits)


def test_approving_from_the_chat_can_be_kept_to_the_app(served):
    _pair(served)
    served.http.put("/channels/telegram/settings", json={"approve": "some", "keep_in_app": ["external"]})
    _stage(served.home, "Invented outside words.")
    m = _approval(served)
    assert [b.label for b in m["buttons"].rows[0]] == ["Decline"] and "Approve this one in Ombro" in m["html"]
    r = served.http.put("/channels/telegram/settings", json={"keep_in_app": ["nonsense"]})
    assert r.status_code == 400


def test_what_waited_before_pairing_is_not_sent_but_approvals_lists_it(served):
    _stage(served.home, "An invented old item.")
    _pair(served)
    time.sleep(0.6)
    assert not any("🔔" in t for t in served.chat.texts())
    served.chat.say(MARK, "/approvals")
    assert "An invented old item." in _approval(served)["html"]


def test_chats_lists_them_and_a_tap_carries_on_in_one(served):
    _pair(served)
    mdfile.write(
        served.home.chats_dir / "invented-plans-20261201-0900.md",
        {"kind": "chat", "labels": 2, "title": "Invented plans", "updated_at": "2026-12-01T09:00:00Z"},
        "**You (Chat):** What are the invented plans?\n\n**Ombro:** The **invented** plans are ready.\n",
    )
    served.chat.say(MARK, "/chats")
    m = served.chat.wait_for(lambda x: x.get("buttons") is not None and "recent chats" in x["html"])
    pick = next(b for row in m["buttons"].rows for b in row if b.label.startswith("Invented plans"))
    served.chat.tap(MARK, pick.data, message=m["message"])
    said = served.chat.wait_for(lambda x: "Carrying on in" in x.get("html", ""))
    assert "<b>Invented plans</b>" in said["html"] and "The <b>invented</b> plans are ready." in said["html"]
    assert Store(served.home).read().ombro_chat == "invented-plans-20261201-0900"
    # The next message goes to that chat, which keeps its own (app) mark.
    served.client._queue.extend([fake.say("Still on the invented plans.")])
    served.chat.say(MARK, "Where were we?")
    served.chat.wait_for(lambda x: x.get("html") == "Still on the invented plans.")
    text = (served.home.chats_dir / "invented-plans-20261201-0900.md").read_text()
    assert "Where were we?" in text
    meta, _ = mdfile.read(served.home.chats_dir / "invented-plans-20261201-0900.md")
    assert not meta.get("via")


def test_scheduled_lists_schedules_by_any_of_its_names(served):
    _pair(served)
    for word in ("/scheduled", "/schedules", "/schedule"):
        n = len(served.chat.sent)
        served.chat.say(MARK, word)
        served.chat.wait_for(lambda m, n=n: served.chat.sent.index(m) >= n and m.get("html") == "No scheduled jobs.")
    assert not served.client.calls  # none went to Ombro
