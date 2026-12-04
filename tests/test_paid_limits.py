"""Only paid services are counted: a home made before 4 Dec 2026 loses its old caps without an edit,
and values set by hand still win. All invented."""

from __future__ import annotations

from ombro import mdfile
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


def test_an_old_home_loses_its_old_caps(home):
    write(home, OLD)
    lim = load_limits(home)
    for tool in ("memory.search", "workspace.write", "folders.write", "browser.open", "code.run", "anything"):
        assert lim.max_calls_for(tool) is None, tool
    chat = lim.for_chat()
    assert chat.max_calls_for("folders.write") is None and chat.max_calls_for("memory.search") is None
    assert lim.chat_calls_per_message == 100  # generous
    assert lim.max_steps == {"lead": 100, "specialist": 100, "helper": 60}
    assert lim.memory_search_max_chars == 12_000 and lim.code_timeout == 300
    assert lim.max_tokens == 10_000_000 and lim.max_rounds == 40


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
