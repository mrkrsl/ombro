"""Tips: a short series of things worth knowing, each once, as ideas in the Hub (ombro.tips). Invented
data; no model and no network."""

from __future__ import annotations

import os
from datetime import datetime, timedelta

import pytest

from ombro import digest, fake, folders, followups, hub, initiative, mdfile, reach, signedin, skills, tips, upcoming
from ombro import views, watches
from ombro.channels import words
from ombro.client import ModelError
from ombro.settings import set_digest_at, set_proactivity
from ombro.ui import OpenPage
from test_chat import ChatSession
from test_initiative import Thinker, idea, past_job

RUN_DUE = initiative.run_due  # the real one: conftest's home has it switched off
START = datetime(2026, 12, 15, 9, 0).astimezone()  # a Tuesday, after the day's pass
ORDER = ["settings", "folder", "tools", "sign-in", "skills"]


def days(n: float) -> datetime:
    return START + timedelta(days=n)


@pytest.fixture(autouse=True)
def quiet(home, monkeypatch):
    """Ticks as they are, and no digest unless a test asks for one."""
    monkeypatch.setattr(initiative, "run_due", RUN_DUE)
    set_digest_at(home, "")
    return home


def no_model(spec):
    raise AssertionError("a tip asked a model")


def tick(home, at, model=no_model):
    tips.begin(home, at)  # as watches.run_due does, first of all
    return initiative.run_due(home, at, client_factory=model)


def told(home):
    """The tips in the Hub, oldest first."""
    found = [it for it in hub.items(home, include_closed=True) if tips.is_tip(it)]
    return [it.key.removeprefix("tip:") for it in sorted(found, key=lambda i: i.meta["raised"])]


def read(home):
    for it in hub.items(home):
        hub.set_status(home, it.ref, "seen")


def run(home, start, end, every=1 / 4, reading=True):
    """A tick every few hours, each tip read as it comes. When each was raised, in days."""
    at, when = start, {}
    while at <= end:
        before = set(told(home))
        tick(home, days(at))
        when.update({k: at for k in told(home) if k not in before})
        if reading:
            read(home)
        at += every
    return when


def connect_a_tool(home):
    mdfile.write(home.tools, {"servers": {"notes": {"url": "https://notes.invalid/mcp"}}}, "Invented.")


def share_a_folder(home, tmp_path):
    (tmp_path / "Plans").mkdir()
    folders.save(home, {"plans": folders.Grant("plans", str(tmp_path / "Plans"), "read")}, [])


def add_a_skill(home):
    mdfile.write(home.skills_dir / "weekly-note" / "SKILL.md", {"name": "weekly-note", "description": "x"}, "Write it.")


def sign_in(home):
    signedin._keep(home, [{"site": "shop.invalid", "browser": "", "added": "", "used": ""}])


# -- when, and in what order ----------------------------------------------------------------------


def test_the_series_comes_in_order_each_once_at_least_two_days_apart(home):
    when = run(home, 0, 30)
    assert list(when) == ORDER and told(home) == ORDER
    at = list(when.values())
    assert at[0] == 0.25 and [int(a) for a in at] == [0, 2, 4, 6, 8]
    assert all(b - a >= 2 for a, b in zip(at, at[1:]))


def test_the_first_waits_three_hours(home):
    assert tick(home, days(0)) == [] and tick(home, START + timedelta(hours=2, minutes=59)) == []
    assert tick(home, START + timedelta(hours=3)) == ["tips: raised settings"]
    [tip] = hub.items(home)
    assert tip.kind == "idea" and tip.urgency == "whenever" and "pause the Monday report" in tip.body


def test_a_machine_that_was_off_gets_no_burst(home):
    tick(home, START)
    when = run(home, 9, 13.75)
    assert list(when) == ["settings", "folder", "tools"] and list(when.values()) == [9, 11, 13]


def test_after_two_weeks_the_rest_are_dropped(home):
    tick(home, START)
    assert run(home, 13.5, 60) == {"settings": 13.5}


def test_the_next_waits_while_one_is_unread(home):
    run(home, 0, 5, reading=False)
    assert told(home) == ["settings"]
    read(home)
    tick(home, days(5.25))
    assert told(home) == ["settings", "folder"]


def test_one_back_from_its_snooze_is_unread_again(home):
    run(home, 0, 0.25, reading=False)
    [tip] = hub.items(home)
    hub.snooze(home, tip.ref, days(1), now=days(0.5))
    hub.raise_item(home, title="Clash on Thursday", now=START)
    tick(home, days(2.5))
    assert told(home) == ["settings"] and tip.title in digest.build(home, days(2.5))[1]
    hub.set_status(home, tip.ref, "seen", now=days(2.5))
    assert tip.title not in digest.build(home, days(2.5))[1]
    tick(home, days(2.5))
    assert told(home) == ["settings", "folder"]


@pytest.mark.parametrize("action", ["dismiss", "done", "remove"])
def test_one_dealt_with_never_comes_again_and_the_next_does(home, action):
    run(home, 0, 0.25, reading=False)
    hub.act(home, hub.items(home)[0].ref, action)
    for it in hub.items(home, include_closed=True):
        it.path.unlink()  # tidied away
    run(home, 0.5, 2.5)
    assert told(home) == ["folder"]


# -- who needs which ------------------------------------------------------------------------------


def test_what_is_set_up_already_is_skipped(home, tmp_path):
    share_a_folder(home, tmp_path)
    sign_in(home)
    when = run(home, 0, 14)
    assert list(when) == ["settings", "tools", "skills"] and when["tools"] == 4 and when["skills"] == 8


def test_one_passed_over_doesnt_come_back_if_that_changes(home, tmp_path):
    share_a_folder(home, tmp_path)
    run(home, 0, 3)
    folders.save(home, {}, [])
    assert "folder" not in run(home, 3.25, 14)


def test_a_home_with_everything_set_up_gets_nothing(home, tmp_path):
    past_job(home, "long-ago", 40)
    share_a_folder(home, tmp_path)
    connect_a_tool(home)
    sign_in(home)
    add_a_skill(home)
    tips.asked_for_a_change(home)
    assert run(home, 0, 14) == {}


@pytest.mark.parametrize("key", ["apis", "composio", "servers"])
def test_any_connected_tool_counts(home, monkeypatch, key):
    from ombro import settings

    monkeypatch.setattr(settings, "load_tool_settings", lambda h: settings.ToolSettings(**{key: {"x": {}}}))
    assert tips._has_a_tool(home)


def test_the_clock_starts_with_the_feature_not_the_home(home):
    past_job(home, "long-ago", 40)
    assert run(home, 0, 1) == {"settings": 0.25}


def test_a_later_version_can_tell_only_new_or_only_existing_homes(home, monkeypatch):
    def tip(key, who):
        return tips.Tip(key, "0.13.0", timedelta(0), key, "", "Go", lambda h: False, who=who)

    run(home, 0, 14)  # the first series, on a home that was new then
    monkeypatch.setattr(tips, "TIPS", [*tips.TIPS, tip("for-new", "new"), tip("for-existing", "existing")])
    past_job(home, "in-between", -20)
    assert list(run(home, 30, 40)) == ["for-existing"]  # its own clock, long after the first one's end


def test_a_new_home_is_told_apart_from_one_in_use(home):
    assert not tips._in_use(home, START)
    past_job(home, "just-now", 0)
    assert not tips._in_use(home, START)
    past_job(home, "last-week", 7)
    assert tips._in_use(home, START)


# -- real ideas first -----------------------------------------------------------------------------


@pytest.fixture
def board(home):
    upcoming.add(home, "2026-12-17 10:00", "Board meeting", "from chat, 14 Dec", START.date())
    return home


def test_no_tip_on_a_day_with_an_idea(board):
    model = Thinker(idea("prepare", "d1"))
    assert tick(board, days(0), model)[0].startswith("ideas: raised 1")
    read(board)
    tick(board, days(0.25), model)
    assert told(board) == []
    model.ideas = []
    assert tick(board, days(1), model)[-1] == "tips: raised settings"


def test_a_tip_takes_no_place_from_an_idea(board):
    model = Thinker()
    tick(board, days(0), model)
    assert tick(board, days(0.25), model) == ["tips: raised settings"]
    assert initiative.room(board, days(0.25)) == 1  # unread, the same day, on Attentive
    assert "just ask me" not in str(initiative.read_state(board))  # nor is the model told of it
    model.ideas = [idea("prepare", "d1")]
    assert tick(board, days(1), model)[0].startswith("ideas: raised 1")


def test_a_tip_waits_for_the_days_pass(board):
    tick(board, days(0), Thinker())
    early = START.replace(hour=6) + timedelta(days=1)
    assert tick(board, early, Thinker()) == []
    failing = Thinker(error=ModelError("busy"))
    assert len(tick(board, days(1), failing)) == 1  # it will be tried again, so no tip yet
    assert tick(board, days(1) + timedelta(minutes=10), failing) == []
    for n in (1, 2):
        tick(board, days(1) + timedelta(hours=1.1 * n), failing)
    assert len(failing.calls) == initiative.PASSES["attentive"]
    assert told(board) == ["settings"]  # today's tries are used up: no idea can come


def test_an_unread_idea_from_before_doesnt_hold_a_tip_back(board):
    tick(board, days(0), Thinker(idea("prepare", "d1")))
    assert tick(board, days(1)) == ["tips: raised settings"]


# -- stopping them --------------------------------------------------------------------------------


def test_off_stops_them_and_the_clock_runs_on(home):
    set_proactivity(home, "off")
    watches.run_due(home, START)
    assert run(home, 0.25, 5) == {}
    set_proactivity(home, "attentive")
    assert run(home, 5, 14) == {"settings": 5, "folder": 7, "tools": 9, "sign-in": 11, "skills": 13}


def test_not_this_kind_ends_the_tips_and_only_the_tips(board):
    tick(board, days(0), Thinker())
    tick(board, days(0.25), Thinker())
    [tip] = hub.items(board)
    assert hub.act(board, tip.ref, "not_this_kind")["status"] == "dismissed"
    assert followups.lines(board) == []
    model = Thinker(idea("prepare", "d1"))
    assert tick(board, days(1), model)[0].startswith("ideas: raised 1")
    model.ideas = []
    for n in range(2, 14):
        read(board)
        tick(board, days(n), model)
    assert told(board) == ["settings"]


# -- where they show ------------------------------------------------------------------------------


def test_the_app_is_told_the_button_and_its_page(home):
    run(home, 0, 2.5)
    first, second = sorted(views.hub_page(home)["items"], key=lambda r: r["when"])
    assert (first["type"], first["action"], first["button"]) == ("idea", "settings", "Change a setting")
    assert "page" not in first
    assert (second["action"], second["page"], second["button"]) == ("page", "settings/folders", "Share a folder")
    assert second["source"] == tips.SOURCE


def test_every_page_a_tip_opens_is_one_the_app_has():
    from pathlib import Path

    store = (Path(__file__).parent.parent / "gui/src/store/store.ts").read_text()
    pages = store.split("const SETTINGS_PAGES", 1)[1].split("];", 1)[0]
    for t in tips.TIPS:
        assert not t.page or f'"{t.page.removeprefix("settings/")}"' in pages


@pytest.mark.parametrize("level", ["attentive", "keen"])
def test_a_tip_sends_no_notification_and_makes_no_digest_of_its_own(home, banners_shown, level):
    set_proactivity(home, level)
    reach.run(home, reach.TickOut(), now=START, everything=True)  # the ledger starts here
    run(home, 0, 0.25, reading=False)
    set_digest_at(home, "07:30")
    assert told(home) == ["settings"] and digest.raise_if_due(home, days(1)) is None
    assert reach.run(home, reach.TickOut(), now=days(1), everything=True) == [] and banners_shown == []


def test_the_digest_names_an_unread_tip_beside_other_things(home):
    run(home, 0, 0.25, reading=False)
    hub.raise_item(home, title="Clash on Thursday", now=START)
    assert "**An idea**\n- You can just ask me to change my settings" in digest.build(home, days(1))[1]
    read(home)
    assert "An idea" not in digest.build(home, days(1))[1]


def test_telegram_and_the_terminal_list_it(home, capsys):
    from ombro.cli import main

    run(home, 0, 0.25, reading=False)
    assert "• Idea: You can just ask me to change my settings" in words.hub_list(hub.feed(home), full=True)
    assert os.environ["OMBRO_HOME"] == str(home.root)
    main(["hub"])
    assert "You can just ask me to change my settings" in capsys.readouterr().out


# -- taking one up --------------------------------------------------------------------------------


def test_taking_up_the_first_asks_what_to_change_without_a_model(home):
    run(home, 0, 0.25)
    [tip] = hub.items(home)
    change = fake.call("settings__change", {"changes": [{"setting": "proactivity", "value": "Keen"}]})
    chat = ChatSession(home)
    chat([change, fake.say("Done.")], [f"/take-up i:{tip.ref}", "Be more proactive"])
    assert "What would you like to change?" in chat.output and "Proactivity is now Keen" in chat.output
    assert len(chat.client.calls) == 2  # the message's, not the tip's
    assert "from a tip" in str(chat.client.calls[0]["messages"])
    assert hub.find(home, tip.ref).status == "done"


def test_taking_up_the_others_opens_their_page(home, monkeypatch):
    from ombro.ui import ConsoleUI

    shown = []
    real = ConsoleUI.show
    monkeypatch.setattr(ConsoleUI, "show", lambda self, e: (shown.append(e), real(self, e))[1])
    run(home, 0, 9)
    refs = {it.key: it.ref for it in hub.items(home)}
    chat = ChatSession(home)
    chat([], [f"/take-up i:{refs['tip:folder']}", f"/take-up i:{refs['tip:sign-in']}"])
    assert [e.screen for e in shown if isinstance(e, OpenPage)] == ["settings/folders", "settings/browser"]
    assert "that's in Settings › Folders, or /folder here." in chat.output
    assert "that's in Settings › Browser use." in chat.output and chat.client.calls == []


def test_changing_a_setting_by_asking_is_remembered(home):
    change = fake.call("settings__change", {"changes": [{"setting": "theme", "value": "dark"}]})
    ChatSession(home)([fake.say("Hello.")], ["Hello"])
    assert not tips._changed_by_asking(home)
    ChatSession(home)([change, fake.say("Done.")], ["Go dark"])
    assert tips._changed_by_asking(home)
    assert "settings" not in run(home, 0, 14)


def test_every_skill_check_is_of_the_library(home):
    assert not tips._has_a_skill(home)
    add_a_skill(home)
    assert list(skills.library(home)) == ["weekly-note"] and tips._has_a_skill(home)
