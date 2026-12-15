"""Ombro changes its own settings in a chat (ombro.own_settings): the everyday ones at once with an
Undo, the freer ones after a yes, and keys, sign-ins and servers never. All invented; fake model."""

from __future__ import annotations

import pytest

from ombro import fake, folders, mdfile, own_settings, schedules, skills
from ombro.channels.store import Store
from ombro.home import ensure_crew
from ombro.settings import load_limits, load_preferences, set_outward, set_preference
from ombro.ui import OpenPage, SettingsChanged
from test_chat import ChatSession
from test_saved_specs import saved


def change(*pairs):
    return fake.call("settings__change", {"changes": [{"setting": k, "value": v} for k, v in pairs]})


@pytest.fixture
def chat(home):
    return ChatSession(home)


# -- at once, with an undo ------------------------------------------------------------------


def test_an_everyday_setting_changes_at_once_and_undo_puts_it_back(chat, home):
    chat([change(("proactivity", "Keen")), fake.say("Done.")], ["Be more proactive"])
    assert load_preferences(home).proactivity == "keen"
    assert "Proactivity is now Keen (it was Attentive). (/undo 1 puts it back)" in chat.output
    assert not any("?" in a for a in chat.answers.asked)  # nothing was asked
    assert chat.tool_replies()[0]["changed"]

    chat([change(("theme", "dark"), ("notifications", "false")), fake.say("Done.")], ["Dark, and quiet", "/undo"])
    assert "2 settings changed." in chat.output
    prefs = load_preferences(home)
    assert (prefs.theme, prefs.notifications) == ("auto", True)
    assert "Appearance is Same as the system again" in chat.output


def test_undo_leaves_what_has_changed_since_and_needs_something_to_undo(chat, home):
    def since(prompt):
        set_preference(home, "theme", "light")
        return "/undo"

    chat([change(("theme", "dark")), fake.say("Done.")], ["Go dark", since, "/undo 9"])
    assert load_preferences(home).theme == "light"
    assert "Appearance has changed again since, so it stays as it is." in chat.output
    assert "There's no change to Ombro's settings to undo" in chat.output


def test_schedules_are_paused_retimed_and_shown_in_words(chat, home):
    saved(home)
    schedules.write_schedule(home, "teapots", "30 8 * * *", "teapot-makers", True, catch_up=True)
    chat(
        [change(("schedule.teapots.on", "off"), ("schedule.teapots.when", "0 9 * * 1-5")), fake.say("Done.")],
        ["Pause teapots, and weekdays at 9 from now on"],
    )
    s = schedules.find_schedule(home, "teapots")
    assert not s.enabled and s.cron_text == "0 9 * * 1-5" and s.catch_up
    assert "every weekday at 9am (it was every day at 8:30am)" in chat.output and "* * *" not in chat.output


def test_one_bad_value_changes_nothing(chat, home):
    chat(
        [
            change(("theme", "dark"), ("quiet_hours", "late")),
            change(("theme", "dark"), ("colour", "red")),
            change(("theme", "auto")),
            fake.say("Sorry."),
        ],
        ["Change things"],
    )
    bad, unknown, same = chat.tool_replies()
    assert "quiet_hours:" in bad["error"] and "no setting called 'colour'" in unknown["error"]
    assert same["already_so"] == ["Appearance is already Same as the system"]
    assert load_preferences(home).theme == "auto"


# -- asked first ------------------------------------------------------------------------------


@pytest.mark.parametrize(("answer", "mode"), [("y", "auto"), ("n", "balanced")])
def test_more_freedom_waits_for_a_yes(chat, home, answer, mode):
    chat(
        [change(("approval_mode", "Hands-off"), ("theme", "dark")), fake.say("Right.")],
        ["Stop asking me about everything, and go dark", answer],
    )
    assert "Approval mode: from Balanced to Hands-off. I'd do everything without asking" in chat.output
    own = own_settings.find(home, "approval_mode")
    assert own.read() == mode
    assert load_preferences(home).theme == "dark"  # what needed no yes was done either way
    assert ("not_changed" in chat.tool_replies()[0]) == (answer == "n")


def test_stricter_is_never_asked_about(chat, home):
    set_outward(home, "auto")
    set_preference(home, "web_mode", "unrestricted")
    set_preference(home, "allowed_sites", ["kettles.example", "pots.example"])
    chat(
        [
            change(("approval_mode", "manual"), ("web_mode", "cautious"), ("allowed_sites", "pots.example")),
            fake.say("Done."),
        ],
        ["Be careful"],
    )
    prefs = load_preferences(home)
    assert (prefs.outward, prefs.web_mode, prefs.allowed_sites) == ("manual", "cautious", ["pots.example"])
    assert not any("?" in a for a in chat.answers.asked)


@pytest.mark.parametrize(
    ("key", "old", "new"),
    [
        ("approval_mode", "manual", "balanced"),
        ("web_mode", "permissive", "unrestricted"),
        ("allowed_sites", ["a.example"], ["a.example", "b.example"]),
        ("token_limit", "generous", "unlimited"),
        ("profile", "", "I like teapots."),
        ("ombro.soul", "Calm.", "Loud."),
        ("role.default/researcher.soul", "Calm.", "Loud."),
        ("folder.new", "", "read ~/Teapots"),
    ],
)
def test_what_is_asked_about(home, key, old, new):
    s = own_settings.every(home)[key]
    assert s.asks(old, new)


def test_a_message_instead_of_an_answer_changes_nothing(chat, home):
    from ombro.ui import Field, SetAside

    chat([fake.say("Hello.")], ["Hello"])

    def aside(*a, **k):
        raise SetAside(Field("settings_change", "Change it?", "yesno"))

    chat.chat._asked, chat.chat.ui.yes = True, aside
    changes = [{"setting": "approval_mode", "value": "auto"}, {"setting": "theme", "value": "dark"}]
    with pytest.raises(SetAside):
        chat.chat._change_settings({"changes": changes})
    assert load_preferences(home).theme == "auto" and own_settings.find(home, "approval_mode").read() == "balanced"


def test_a_profile_is_shown_before_it_is_written_and_undone(chat, home):
    new = "I make invented teapots.\n\nKeep it short."
    chat([change(("profile", new)), fake.say("Done.")], ["Here's who I am", "y", "/undo"])
    assert "I make invented teapots." in chat.output and "every chat or job" in chat.output
    assert "About you has its old text again" in chat.output
    assert load_preferences(home).instructions == ""


def test_deleting_asks_moves_aside_and_comes_back(chat, home):
    ensure_crew(home, "podcast")
    saved(home)
    schedules.write_schedule(home, "teapots", "30 8 * * *", "teapot-makers", True)
    (home.skills_dir / "pour").mkdir(parents=True)
    (home.skills_dir / "pour" / "SKILL.md").write_text(skills.compose("pour", "How to pour tea.", "Pour."))
    things = ("crew.podcast", "schedule.teapots", "skill.pour", "role.default/researcher")
    gone = []
    chat(
        [change(*((t, "delete") for t in things)), fake.say("Gone.")],
        ["Clear out", "y", lambda p: gone.append(home.crews()) or "/undo"],
    )
    assert "Make these 4 changes?" in "".join(chat.answers.asked)
    assert gone == [["default"]]
    assert "podcast" in home.crews() and schedules.find_schedule(home, "teapots").enabled
    assert (home.skills_dir / "pour" / "SKILL.md").is_file()
    assert (home.roles_dir("default") / "researcher" / "config.md").is_file()


def test_a_folder_is_shared_after_a_yes(chat, home, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    (tmp_path / "Brand kit").mkdir()
    chat([change(("folder.new", f"write {tmp_path}/Brand kit")), fake.say("Shared.")], ["Share my Brand kit", "y"])
    assert "Shared ~/Brand kit" in chat.output, chat.output + str(chat.tool_replies())
    assert folders.load(home)[0]["brand-kit"].access == "write"
    assert "Share ~/Brand kit (read and change). Every job could read ~/Brand kit" in chat.output
    chat([change(("folder.brand-kit", "read")), fake.say("Done.")], ["Read only, please"])
    assert folders.load(home)[0]["brand-kit"].access == "read"


def test_limits_set_by_hand_come_back_with_undo(chat, home):
    meta, body = mdfile.read(home.limits)
    mdfile.write(home.limits, {**meta, "max_tokens": 5000}, body)
    chat([change(("token_limit", "moderate")), fake.say("Done.")], ["Moderate limits", "y", "/undo"])
    assert "limits you set by hand: max_tokens 5000" in chat.output
    assert load_limits(home).max_tokens == 5000 and load_limits(home).allowance == load_limits(home).allowance


def test_one_tools_own_rule(chat, home):
    meta, body = mdfile.read(home.tools)
    meta["servers"] = {"notion": {"url": "https://notion.example/mcp"}}
    mdfile.write(home.tools, meta, body)
    set_outward(home, "manual")
    s = own_settings.find(home, "approval.mcp.notion.create_page")
    assert s.read() == "default" and s.asks("default", "allow") and not s.asks("default", "ask")
    s.write("allow")
    assert load_preferences(home).outward == {"preset": "manual", "allow": ["mcp.notion.create_page"]}
    s.write("default")
    assert own_settings.find(home, "approval_mode").read() == "manual"
    assert own_settings.find(home, "approval.mcp.elsewhere.create_page") is None


# -- never, or not here --------------------------------------------------------------------------


def test_keys_open_their_page_and_nothing_else_changes(chat, home):
    shown = []
    chat([change(("keys", "sk-invented"), ("theme", "dark")), fake.say("There.")], ["Set my key"])
    assert "API keys: that part is yours, since a key must never be typed in a chat." in chat.output
    assert load_preferences(home).theme == "auto" and "sk-invented" not in chat.output
    chat.chat.ui.show = shown.append
    chat.chat._asked = True
    chat.chat._change_settings({"changes": [{"setting": "mcp_servers", "value": ""}]})
    assert isinstance(shown[0], OpenPage) and shown[0].screen == "settings/tools"


def test_only_in_answer_to_the_user(chat, home):
    chat([fake.say("Hello.")], ["Hello"])
    chat.client.script = None
    chat.chat._asked = False  # a turn the app began (Chat.app_turn)
    assert (
        "only when the user asks"
        in chat.chat._change_settings({"changes": [{"setting": "theme", "value": "dark"}]})["error"]
    )
    assert load_preferences(home).theme == "auto"


def test_from_a_phone_only_the_everyday_ones(chat, home):
    chat([fake.say("Hello.")], ["Hello"])
    c, shown = chat.chat, []
    c.from_phone, c._asked, c.ui.show = True, True, shown.append
    out = c._change_settings(
        {"changes": [{"setting": k, "value": v} for k, v in (("theme", "dark"), ("approval_mode", "auto"))]}
    )
    assert out["not_changed"] == ["Approval mode"] and load_preferences(home).theme == "dark"
    assert own_settings.find(home, "approval_mode").read() == "balanced"
    # Stricter is fine from there, and an undo that would loosen it again is not.
    c._change_settings({"changes": [{"setting": "approval_mode", "value": "manual"}]})
    assert isinstance(shown[-1], SettingsChanged)
    c._undo("")
    assert own_settings.find(home, "approval_mode").read() == "manual"


def test_jobs_and_briefs_have_no_settings_tools(chat, home):
    from ombro import prompts
    from ombro.chat import BRIEF_LOOKUPS

    assert not [n for n in BRIEF_LOOKUPS if n.startswith("settings")]
    for name, value in vars(prompts).items():
        if name.endswith("_TOOLS") and name != "CHAT_TOOLS" and isinstance(value, list):
            assert "settings__" not in str(value), name


# -- the list itself ---------------------------------------------------------------------------


def test_every_setting_reads_and_its_own_value_is_accepted(home):
    saved(home)
    schedules.write_schedule(home, "teapots", "30 8 * * *", "teapot-makers", True)
    Store(home).change(user=1, chat=1)
    found = own_settings.every(home)
    assert len(found) > 35
    for s in found.values():
        now = s.read()
        assert isinstance(s.show(now), str) and s.row()["setting"] == s.key
        if not (s.deletes or s.adds or s.key.endswith((".soul", ".rule"))):
            assert s.parse(now) == now, s.key
            assert s.asks(now, now) == "" or s.long, s.key


def test_the_list_holds_no_secrets(home, chat):
    from ombro import keys

    keys.set_key(home, "TEAPOT_API_KEY", "sk-invented-teapot")
    out = own_settings.listing(home)
    assert "sk-invented-teapot" not in str(out) and "keys" in out["only_the_user_can_change"]
    assert [r["setting"] for r in own_settings.listing(home, "red_team")["settings"]][0] == "red_team.on"
    assert "error" in own_settings.listing(home, "teapots")


def test_the_editor_is_chosen_never_given_as_a_command(home):
    from ombro.settings import SetupError

    with pytest.raises(SetupError):
        own_settings.find(home, "editor").parse("sh -c something")
