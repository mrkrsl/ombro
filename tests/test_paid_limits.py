"""Only paid services are counted. A home made before 4 Dec 2026 has limits.md written again, once,
keeping its level; after that, what the file says applies. All invented."""

from __future__ import annotations

from ombro import mdfile
from ombro.home import LIMITS_META, new_limits
from ombro.settings import load_limits

# limits.md as every home was given it until 4 Dec 2026.
OLD = {
    "allowance": "generous",
    "max_steps": {"lead": 40, "specialist": 40, "helper": 30},
    "tool_max_calls": {"default": 20, "memory.search": 8},
    "memory_search_max_chars": 4000,
    "chat_calls_per_message": 20,
    "chat_tool_max_calls": {
        "memory.search": 20,
        "memory.read": 30,
        "memory.list": 30,
        "web.search": 10,
        "web.fetch": 15,
        "folders.list": 30,
        "folders.read": 40,
        "folders.write": 10,
        "default": 10,
    },
    "code_timeout": "60s",
}


def write(home, meta):
    _, body = mdfile.read(home.limits)
    mdfile.write(home.limits, meta, body)


def use_provider(home, tool, provider):
    meta, body = mdfile.read(home.tools)
    meta.setdefault("tools", {}).setdefault(tool, {})["provider"] = provider
    mdfile.write(home.tools, meta, body)


def forget_upgrade(home):
    (home.root / ".upgrades").write_text("")


def test_the_upgrade_writes_limits_md_again_keeping_only_the_level(home):
    write(home, {**OLD, "allowance": "moderate", "loop_threshold": 5})
    tools, body = mdfile.read(home.tools)
    tools["tools"]["workspace.write"] = {"max_calls": 40}
    tools["apis"] = {
        "weather": {"url": "https://api.weather.invalid", "about": "Invented.", "max_calls": 30},
        "paid": {"url": "https://api.paid.invalid", "about": "Invented.", "max_calls": 45},
    }
    mdfile.write(home.tools, tools, body)
    forget_upgrade(home)

    note = new_limits(home)
    assert "your level, moderate, is kept" in note
    meta, text = mdfile.read(home.limits)
    assert meta == {**LIMITS_META, "allowance": "moderate"}  # every other value reset, loop_threshold too
    assert "10,000,000" in text and "only where each one is billed" in text
    tools = mdfile.read(home.tools)[0]
    assert "workspace.write" not in tools["tools"] and "max_calls" not in tools["apis"]["weather"]
    assert tools["apis"]["paid"]["max_calls"] == 45  # not one Ombro wrote: kept
    lim = load_limits(home)
    assert lim.max_tokens == 2_000_000 and lim.chat_calls_per_message == 40
    assert lim.max_calls_for("folders.write") is None and lim.for_chat().max_calls_for("folders.write") is None

    # Once only: an edit made afterwards stays.
    write(home, {"allowance": "moderate", "loop_threshold": 5})
    assert new_limits(home) is None and mdfile.read(home.limits)[0]["loop_threshold"] == 5


def test_a_fresh_home_is_not_upgraded_again(tmp_path):
    from ombro.home import Home, ensure_home

    h = Home(tmp_path / "h")
    ensure_home(h)
    assert "limits-2026-12" in (h.root / ".upgrades").read_text()
    assert new_limits(h) is None


def test_after_the_upgrade_any_value_typed_in_is_what_applies(home):
    """Even one that matches an old default: nothing in limits.md is read as anything but itself."""
    write(home, {**OLD, "memory_notes_max_chars": 10_000, "code_output_chars": 8_000, "chat_history_chars": 30_000})
    lim = load_limits(home)
    assert lim.max_calls_for("memory.search") == 8 and lim.max_calls_for("workspace.read") == 20
    assert lim.for_chat().max_calls_for("folders.write") == 10
    assert lim.chat_calls_per_message == 20 and lim.code_timeout == 60
    assert lim.max_steps == {}  # old built-in step defaults count as unset (21 Dec 2026)
    assert (lim.memory_notes_max_chars, lim.code_output_chars, lim.chat_history_chars) == (10_000, 8_000, 30_000)


def test_a_free_search_is_not_counted_and_a_paid_one_is_by_level(home):
    write(home, {"allowance": "generous"})
    assert load_limits(home).max_calls_for("web.search") is None  # duckduckgo
    use_provider(home, "web.search", "brave")
    assert load_limits(home).max_calls_for("web.search") == 60  # 20, three times at generous
    write(home, {"allowance": "moderate"})
    assert load_limits(home).max_calls_for("web.search") == 20
    write(home, {"allowance": "unlimited"})
    assert load_limits(home).max_calls_for("web.search") is None


def test_values_set_by_hand_still_win(home):
    write(
        home,
        {
            "allowance": "generous",
            "tool_max_calls": {"default": 25, "memory.search": 9},
            "chat_tool_max_calls": {"folders.write": 50},
            "chat_calls_per_message": 30,
        },
    )
    lim = load_limits(home)
    assert lim.max_calls_for("memory.search") == 9 and lim.max_calls_for("workspace.read") == 25
    assert lim.for_chat().max_calls_for("folders.write") == 50
    assert lim.chat_calls_per_message == 30


def test_the_upgrade_writes_tools_md_guide_again_and_keeps_its_settings(home):
    from ombro.home import TOOLS_BODY, new_tools_text

    meta, _ = mdfile.read(home.tools)
    meta["servers"] = {"sheets": {"command": "uvx", "args": ["invented-sheets==1.0.0"]}}
    mdfile.write(home.tools, meta, "- max_calls: calls allowed per job. Tools not named use `default` in limits.md.\n")
    forget_upgrade(home)
    assert new_tools_text(home) is None
    after, body = mdfile.read(home.tools)
    assert after == meta and body.strip() == TOOLS_BODY.strip()
    mdfile.write(home.tools, after, "My own words.\n")  # once only
    new_tools_text(home)
    assert mdfile.read(home.tools)[1] == "My own words.\n"


def test_the_report_gets_room_to_think_once_and_a_hand_set_value_stays(home):
    """9 Dec 2026: 2,000 tokens were all spent thinking and the handover fell back to the harness's."""
    from ombro.home import room_for_report

    write(home, {"allowance": "generous", "report_max_output_tokens": 2000, "report_timeout": "2m"})
    forget_upgrade(home)
    room_for_report(home)
    lim = load_limits(home)
    assert lim.report_max_output_tokens == 16_000 and lim.report_timeout == 300

    write(home, {"allowance": "generous", "report_max_output_tokens": 3000, "report_timeout": "90s"})
    forget_upgrade(home)
    room_for_report(home)
    meta = mdfile.read(home.limits)[0]
    assert meta["report_max_output_tokens"] == 3000 and meta["report_timeout"] == "90s"
