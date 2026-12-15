"""Ombro's own settings, as Ombro can read and change them in a chat.

One list holds every setting a chat can touch: what it is, its choices, how it's read, the checked
function that writes it (the one its page in the app uses), and when a change must be asked about
first. A setting that isn't in the list can't be changed from a chat.

Three groups, decided by one question: what if a web page had asked for this change?

- Done at once, then shown with an Undo: the everyday ones, and anything that makes Ombro stricter.
- Asked first (`Setting.asks` says why): what gives Ombro more freedom or more access, text it is
  told in every later chat (the profile, souls, a watch's rule), and deleting.
- The user's own (PAGE_ONLY): keys, sign-ins and pairing, which must never pass through a chat, and
  MCP servers, which run programs on the user's machine. A chat opens their page, no more.

Who may use it is the chat's to enforce (ombro.chat.Chat._change_settings): only in answer to a
message from the user, never in a job, and from a phone only the first group.
"""

from __future__ import annotations

import difflib
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ombro import mdfile
from ombro.calendars import CalendarError
from ombro.cron import CronError
from ombro.folders import FolderError
from ombro.home import Home, crew_phrase, crew_title
from ombro.mdfile import FrontMatterError
from ombro.settings import SetupError
from ombro.watches import WatchError

# What reading or writing a setting may raise, each with a message fit for the user.
ERRORS = (SetupError, FolderError, WatchError, CalendarError, CronError, FrontMatterError, LookupError, OSError)

LIST_CHARS = 200  # of a long value (a soul, the profile) in the whole list; one setting is given in full
DELETE = "delete"
PLURAL = ("quiet_hours", "allowed_sites", "notifications", "background_feed", "red_team.notes")

# Settings only the user can change: (what it is, its page, why).
PAGE_ONLY: dict[str, tuple[str, str, str]] = {
    "keys": ("API keys", "settings/setup", "a key must never be typed in a chat"),
    "model_providers": ("Model providers", "settings/setup", "they need a key or a sign-in"),
    "mcp_servers": ("MCP servers and web APIs", "settings/tools", "they run programs or need a key"),
    "tools": ("The rest of the tools' settings", "settings/tools", "they may need a key"),
    "signed_in_sites": ("Signed-in sites", "settings/browser", "only you can sign in"),
    "chat_app_pairing": ("Connecting a chat app", "settings/chat-apps", "it needs the bot's token and a code"),
    "circle": ("Your circle", "settings/circle", "it decides who sees what you share"),
    "memory": ("What crews remember", "settings/memory", "the lines are yours to edit"),
    "calendars": ("Calendar links", "settings/watching", "a link is a secret"),
}

TOLD_ALWAYS = "I'm given this text in every chat or job it applies to, so check the wording."


def _nothing(old: Any, new: Any) -> str:
    return ""


@dataclass
class Setting:
    key: str
    label: str  # as the app names it
    about: str  # for the model: what it does, and what a value looks like
    read: Callable[[], Any]
    # Writes a checked value. May return how to undo it, where writing the old value back isn't enough.
    write: Callable[[Any], Callable[[], Any] | None]
    parse: Callable[[Any], Any]
    choices: dict[str, str] | None = None  # value: its name in the app
    asks: Callable[[Any, Any], str] = _nothing  # why this change is asked about first; "" when it isn't
    shown: Callable[[Any], str] | None = None
    long: bool = False  # text of some length: the question shows what changes in it
    later: str = ""  # when it takes effect, if not at once
    deletes: bool = False
    adds: bool = False  # it makes something new (a folder shared), rather than changing a value

    @property
    def now_is(self) -> str:
        """The label with its verb: "Proactivity is", "Quiet hours are"."""
        return f"{self.label} {'are' if self.key in PLURAL else 'is'}"

    def show(self, value: Any) -> str:
        """A value in the app's words."""
        if self.shown is not None:
            return self.shown(value)
        if isinstance(value, bool):
            return "on" if value else "off"
        if self.choices and value in self.choices:
            return self.choices[value]
        if isinstance(value, list):
            return ", ".join(str(v) for v in value) or "none"
        return str(value) if value not in (None, "") else "none"

    def row(self, full: bool = False) -> dict[str, Any]:
        now = self.read()
        if isinstance(now, str) and not full and len(now) > LIST_CHARS:
            now = now[:LIST_CHARS] + f"… ({len(now):,} characters; read this setting by itself for all of it)"
        out: dict[str, Any] = {"setting": self.key, "what": f"{self.label}. {self.about}".strip(), "now": now}
        if self.choices:
            out["choices"] = [v if v == name else f"{v} ({name})" for v, name in self.choices.items()]
        return out


# ---------------------------------------------------------------------------
# Reading what was asked for


def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    if word in ("true", "on", "yes"):
        return True
    if word in ("false", "off", "no"):
        return False
    raise SetupError("it is true or false")


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise SetupError("it is text")
    return value.strip()


def _needed(value: Any) -> str:
    text = _text(value)
    if not text:
        raise SetupError("it can't be empty")
    return text


def _line(value: Any) -> str:
    return " ".join(_needed(value).split())


def _one_of(choices: dict[str, str]) -> Callable[[Any], str]:
    """A choice by its value or its name in the app ("auto" or "Hands-off")."""

    def parse(value: Any) -> str:
        word = " ".join(str(value or "").split()).lower()
        for v, name in choices.items():
            if word in (v.lower(), name.lower()):
                return v
        raise SetupError(f"choose one of: {', '.join(choices)}")

    return parse


def _items(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.replace(",", "\n").splitlines()
    if not isinstance(value, list):
        raise SetupError("it is a list")
    return [str(v).strip() for v in value if str(v).strip()]


def _looser(order: tuple[str, ...], why: dict[str, str]) -> Callable[[Any, Any], str]:
    """Asked about only when the new value comes later in `order` (strictest first)."""

    def asks(old: Any, new: Any) -> str:
        before = order.index(old) if old in order else 0
        return why.get(new, "") if order.index(new) > before else ""

    return asks


def _text_asks(old: Any, new: Any) -> str:
    return TOLD_ALWAYS if str(new).strip() else ""


def changed_lines(old: str, new: str) -> list[str]:
    """What changes in a text, line by line."""
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=1))[2:]
    return ["⋯" if x.startswith("@@") else x for x in lines]


# ---------------------------------------------------------------------------
# The list


def every(home: Home) -> dict[str, Setting]:
    """Every setting a chat can change in this home now, by key."""
    out: list[Setting] = []
    for part in (_you, _watching, _approvals, _browser, _models, _crews, _folders, _schedules, _chat_apps):
        try:
            out += part(home)
        except ERRORS:
            continue  # a file that can't be read takes only its own settings off the list
    return {s.key: s for s in out}


def find(home: Home, key: str) -> Setting | None:
    key = str(key or "").strip()
    if key.startswith("approval."):
        return _tool_rule(home, key.removeprefix("approval."))
    return every(home).get(key)


def listing(home: Home, about: str = "") -> dict[str, Any]:
    """What settings__read gives: every setting, or those whose name starts with `about`."""
    about = str(about or "").strip()
    found = every(home)
    if about:
        one = find(home, about)
        picked = [one] if one else [s for k, s in found.items() if k.startswith(about.rstrip("."))]
        if not picked and about not in PAGE_ONLY:
            return {"error": f"no setting called {about!r}; call this with nothing to see them all"}
    else:
        picked = list(found.values())
    out: dict[str, Any] = {"settings": [s.row(full=bool(about)) for s in picked]}
    if not about or about in PAGE_ONLY:
        out["only_the_user_can_change"] = {
            k: f"{label}: {why}" for k, (label, _, why) in PAGE_ONLY.items() if about in ("", k)
        }
    return out


def _pref(home: Home, key: str, label: str, about: str, parse: Callable, read: Callable | None = None, **kw) -> Setting:
    from ombro.settings import load_preferences, set_preference

    return Setting(
        key,
        label,
        about,
        read or (lambda: getattr(load_preferences(home), key)),
        lambda v: set_preference(home, key, v),
        parse,
        **kw,
    )


# Ombro runs the editor, so a chat can only choose one of these, never give a command of its own.
EDITORS = {
    "code --wait": "VS Code",
    "cursor --wait": "Cursor",
    "zed --wait": "Zed",
    "subl --wait": "Sublime Text",
    "bbedit --wait": "BBEdit",
    "nvim": "Neovim",
    "vim": "Vim",
    "nano": "nano",
    "micro": "micro",
    "hx": "Helix",
    "emacs": "Emacs",
}


def _you(home: Home) -> list[Setting]:
    from ombro.settings import THEMES, load_preferences, set_instructions

    themes = dict(zip(THEMES, ("Same as the system", "Light", "Dark")))
    crews = {c: crew_title(home, c) for c in home.crews()}
    editors = {"": "none", **{cmd: name for cmd, name in EDITORS.items() if shutil.which(cmd.split()[0])}}
    return [
        _pref(home, "name", "Your name", "What Ombro calls the user.", lambda v: " ".join(_text(v).split())[:60]),
        Setting(
            "profile",
            "About you",
            "The user's own few words on who they are and how they like to work. Give the whole text.",
            lambda: load_preferences(home).instructions,
            lambda v: set_instructions(home, v),
            _text,
            asks=_text_asks,
            long=True,
        ),
        _pref(home, "theme", "Appearance", "", _one_of(themes), choices=themes),
        _pref(
            home,
            "editor",
            "Editor",
            "What opens files for editing, in the terminal.",
            _one_of(editors),
            choices=editors,
        ),
        _pref(home, "notifications", "Notifications", "System banners: a job ended, an approval, an alert.", _flag),
        _pref(home, "background_feed", "Job updates in the chat", "Jobs' progress lines in a chat.", _flag),
        _pref(
            home, "open_handover", "Open the handover", "The app opens its side panel when a job is delivered.", _flag
        ),
        _pref(home, "default_crew", "Default crew", "The crew used when none is named.", _one_of(crews), choices=crews),
    ]


def _watching(home: Home) -> list[Setting]:
    from ombro import watches
    from ombro.settings import (
        PROACTIVITY,
        load_preferences,
        parse_quiet_hours,
        set_digest_at,
        set_proactivity,
        set_quiet_hours,
    )

    levels = {p: p.capitalize() for p in PROACTIVITY}

    def quiet(value: Any) -> str:
        found = parse_quiet_hours(_text(value))
        if found is False:
            raise SetupError('quiet hours are a start and an end, like "22:00-07:30", or empty for none')
        return _text(value) if found else ""

    out = [
        Setting(
            "proactivity",
            "Proactivity",
            "How much Ombro looks ahead and tells the user by itself. off: nothing by itself; attentive: what can't "
            "wait, two days ahead; keen: a week ahead, and does more by itself.",
            lambda: load_preferences(home).proactivity,
            lambda v: _none(set_proactivity(home, v)),
            _one_of(levels),
            choices=levels,
        ),
        Setting(
            "quiet_hours",
            "Quiet hours",
            'When alerts wait, like "22:00-07:30"; empty for none.',
            lambda: load_preferences(home).quiet_hours,
            lambda v: _none(set_quiet_hours(home, v)),
            quiet,
        ),
        Setting(
            "digest_at",
            "Morning digest",
            'The time of the short note on the day, like "07:30"; empty for none.',
            lambda: load_preferences(home).digest_at,
            lambda v: _none(set_digest_at(home, v)),
            _time_or_none,
        ),
    ]
    for w in watches.all_watches(home):
        if w.error:
            continue
        what = f"the watch “{w.title or w.name}”"
        out += [
            Setting(
                f"watch.{w.name}.on",
                f"{what[0].upper()}{what[1:]}",
                "Whether it looks.",
                lambda n=w.name: watches.find(home, n).enabled,
                lambda v, n=w.name: watches.set_enabled(home, n, v),
                _flag,
            ),
            Setting(
                f"watch.{w.name}.every",
                f"How often {what} looks",
                "Like 15m or 3h (pages at most hourly).",
                lambda n=w.name: _watch_every(home, n),
                lambda v, n=w.name: _change_watch(home, n, every=v),
                _needed,
            ),
            Setting(
                f"watch.{w.name}.rule",
                f"What {what} looks for",
                "The whole rule, in the user's words.",
                lambda n=w.name: watches.find(home, n).rule,
                lambda v, n=w.name: _change_watch(home, n, rule=v),
                _line,
                asks=_text_asks,
                long=True,
            ),
            _deletes(
                f"watch.{w.name}", what, lambda n=w.name: _remove_watch(home, n), lambda n=w.name: _has_watch(home, n)
            ),
        ]
    return out


def _none(_: Any) -> None:
    return None


def _time_or_none(value: Any) -> str:
    import re

    text = _text(value)
    if text.lower() in ("none", "off"):
        return ""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if text and (not m or int(m.group(1)) > 23 or int(m.group(2)) > 59):
        raise SetupError('the time is like "07:30", or empty for none')
    return text


def _watch_every(home: Home, name: str) -> str:
    from ombro import watches
    from ombro.settings import format_duration

    meta, _ = mdfile.read(watches.find(home, name).path)
    return str(meta.get("every") or format_duration(watches.find(home, name).every))


def _change_watch(home: Home, name: str, *, every: str | None = None, rule: str | None = None) -> Callable[[], None]:
    """Change a watch's file; one that would no longer work is put back as it was."""
    from ombro import watches

    path = watches.find(home, name).path
    before = path.read_text(encoding="utf-8")
    meta, body = mdfile.read(path)
    if every is not None:
        meta["every"] = every
    mdfile.write(path, meta, body if rule is None else " ".join(rule.split()) + "\n")
    problem = watches.load(path).error
    if problem:
        mdfile.write_atomic(path, before)
        raise WatchError(problem)
    after = path.read_text(encoding="utf-8")

    def undo() -> None:
        if not path.is_file() or path.read_text(encoding="utf-8") != after:
            raise SetupError("the watch has changed since")
        mdfile.write_atomic(path, before)

    return undo


def _has_watch(home: Home, name: str) -> bool:
    from ombro import watches

    return (watches.watches_dir(home) / f"{name}.md").is_file()


def _remove_watch(home: Home, name: str) -> Callable[[], None]:
    from ombro import watches

    path = watches.find(home, name).path
    return _back(watches.remove(home, name), path)


# -- approvals and limits --------------------------------------------------------------------

PRESET_NAMES = {"manual": "Careful", "balanced": "Balanced", "auto": "Hands-off"}
PRESET_WHY = {
    "balanced": "I'd change things in your own tools without asking. Anything that reaches people outside, or "
    "spends money, would still wait for your yes.",
    "auto": "I'd do everything without asking, sending, posting and spending included.",
}


def _approvals(home: Home) -> list[Setting]:
    from ombro import outward
    from ombro.settings import (
        ALLOWANCES,
        LEVEL_KEYS,
        load_limits,
        load_preferences,
        set_allowance,
        set_outward,
    )

    levels = {"moderate": "Moderate", "generous": "Generous", "unlimited": "No limit"}
    assert set(levels) == set(ALLOWANCES)

    def mode() -> str:
        own = outward.parse_setting(load_preferences(home).outward, "preferences")["preset"]
        return own or outward.DEFAULT_PRESET

    def by_hand() -> dict[str, Any]:
        meta = mdfile.read(home.limits)[0] if home.limits.is_file() else {}
        return {k: meta[k] for k in LEVEL_KEYS if k in meta}

    def limit_asks(old: Any, new: Any) -> str:
        if new == "unlimited" and old != new:
            return "Jobs and chats could then use any number of tokens, so one that goes wrong could cost a lot."
        kept = by_hand()
        if kept:
            return f"It replaces limits you set by hand: {', '.join(f'{k} {v}' for k, v in kept.items())}."
        return ""

    def set_limit(level: str) -> Callable[[], None]:
        old, kept = load_limits(home).allowance, by_hand()
        set_allowance(home, level)

        def undo() -> None:
            set_allowance(home, old)
            if kept:
                meta, body = mdfile.read(home.limits)
                mdfile.write(home.limits, {**meta, **kept}, body)

        return undo

    return [
        Setting(
            "approval_mode",
            "Approval mode",
            "What waits for the user's yes. manual: anything that changes or sends something; balanced: what "
            "reaches people outside or spends money; auto: nothing. One tool can have its own rule: "
            "approval.<tool>, such as approval.mcp.notion.create_page, is allow, ask or default.",
            mode,
            lambda v: set_outward(home, v),
            _one_of(PRESET_NAMES),
            choices=PRESET_NAMES,
            asks=_looser(("manual", "balanced", "auto"), PRESET_WHY),
        ),
        Setting(
            "token_limit",
            "Token usage limit",
            "How far each job, chat and interview may go before it stops.",
            lambda: load_limits(home).allowance,
            set_limit,
            _one_of(levels),
            choices=levels,
            asks=limit_asks,
        ),
    ]


RULES = {"allow": "Never ask", "ask": "Always ask", "default": "As the approval mode says"}


def _tool_rule(home: Home, tool: str) -> Setting | None:
    """Whether one outside tool waits for approval, whatever the mode: preferences' outward allow and stage."""
    from ombro import outward
    from ombro.settings import load_preferences, load_tool_settings, set_preference

    try:
        (name,) = outward._tool_list(tool, "settings", "allow")
        tools = load_tool_settings(home)
    except (SetupError, ValueError):
        return None
    kind, _, rest = name.partition(".")
    service = rest.split(".")[0]
    known = {"mcp": tools.servers, "api": tools.apis}.get(kind)
    if (known is not None and service not in known) or (kind == "composio" and not tools.composio):
        return None

    def own() -> dict[str, Any]:
        return outward.parse_setting(load_preferences(home).outward, "preferences")

    def read() -> str:
        o = own()
        return "allow" if name in o["allow"] else "ask" if name in o["stage"] else "default"

    def write(v: str) -> None:
        o = own()
        allow, stage = [t for t in o["allow"] if t != name], [t for t in o["stage"] if t != name]
        if v == "allow":
            allow.append(name)
        elif v == "ask":
            stage.append(name)
        new = {k: x for k, x in (("preset", o["preset"]), ("allow", allow), ("stage", stage)) if x}
        set_preference(home, "outward", new or None)

    def asks(old: Any, new: Any) -> str:
        if new == "allow" and old != new:
            return f"I'd use {name} without asking, whoever it reaches."
        if old == "ask" and new == "default":
            return f"I'd stop always asking before {name}; your approval mode would decide."
        return ""

    return Setting(
        f"approval.{tool}",
        f"Approval for {name}",
        "",
        read,
        write,
        _one_of(RULES),
        choices=RULES,
        asks=asks,
    )


# -- the browser and searching ---------------------------------------------------------------

WEB_NAMES = {"cautious": "Cautious", "permissive": "Permissive", "unrestricted": "Unrestricted"}
WEB_WHY = {
    "permissive": "On your allowed sites, I'd type at length and fill in forms. The final press to submit stays yours.",
    "unrestricted": "I'd post, send, pay and fill in card details without asking. A page that tricks me could act "
    "as you.",
}


def _browser(home: Home) -> list[Setting]:
    from ombro import browser, keys, tool_cmd
    from ombro.settings import (
        KAGI_KEY,
        PROVIDER_KEYS,
        PROVIDER_TOOLS,
        SEARCH_ENGINES,
        allowed_sites,
        load_tool_settings,
    )

    found = {b["path"]: b["name"] for b in browser.installed()}
    browsers = {"auto": "Automatic", "off": "Don't use a browser", **found}
    tools = load_tool_settings(home)

    def choice() -> str:
        entry = load_tool_settings(home).providers.get("browser") or {}
        return "off" if entry.get("off") else str(entry.get("path") or "auto")

    def sites(value: Any) -> list[str]:
        given = _items(value)
        kept = allowed_sites(given)
        if given and not kept:
            raise SetupError("give sites like example.com")
        return kept

    def sites_ask(old: Any, new: Any) -> str:
        more = [s for s in new if s not in old]
        if not more:
            return ""
        return f"I'd type at length and fill in forms on {', '.join(more)} by myself."

    def ready(tool: str) -> dict[str, str]:
        """The providers that work as they are: no key or address still to give."""
        names = {"browser": "The browser", "duckduckgo": "DuckDuckGo", "searxng": "SearXNG", "custom": "Your own API"}
        out = {}
        for p in PROVIDER_TOOLS[tool][0]:
            if p == "fake" or (p in PROVIDER_KEYS and not keys.get_key(home, tools.key_name(p) or PROVIDER_KEYS[p])):
                continue
            if p in ("searxng", "custom") and not (tools.providers.get(p) or {}).get("endpoint"):
                continue
            out[p] = names.get(p) or tool_cmd.LABELS.get(p, p)
        return out

    searches, fetches = ready("web.search"), ready("web.fetch")
    engines = {e: e.capitalize() for e in SEARCH_ENGINES if e != "kagi" or keys.get_key(home, KAGI_KEY)}
    later = "from your next chat or job"
    return [
        Setting(
            "browser",
            "Browser",
            "Which browser Ombro uses. One not listed is chosen on the Browser use page.",
            choice,
            lambda v: tool_cmd.set_browser(home, v),
            _one_of(browsers),
            choices=browsers,
            later=later,
        ),
        _pref(
            home,
            "web_mode",
            "Ombro's reach in the browser",
            "How much Ombro does on websites by itself.",
            _one_of(WEB_NAMES),
            choices=WEB_NAMES,
            asks=_looser(("cautious", "permissive", "unrestricted"), WEB_WHY),
        ),
        _pref(
            home,
            "allowed_sites",
            "Allowed sites",
            "Sites where Ombro types and fills in forms freely, in Permissive. Give the whole list, with any added "
            "or left out.",
            sites,
            asks=sites_ask,
        ),
        Setting(
            "web_search",
            "Web search",
            "What web.search uses. One not listed needs a key or an address first, on the Tools page.",
            lambda: load_tool_settings(home).provider_for("web.search"),
            lambda v: tool_cmd.set_tool(home, "web.search", provider=v),
            _one_of(searches),
            choices=searches,
            later=later,
        ),
        Setting(
            "search_engine",
            "Search engine",
            "The engine used when web search is the browser.",
            lambda: load_tool_settings(home).search_engine(),
            lambda v: tool_cmd.set_search(home, "browser", engine=v),
            _one_of(engines),
            choices=engines,
            later=later,
        ),
        Setting(
            "page_reading",
            "Reading web pages",
            "What web.fetch uses. One not listed needs a key first, on the Tools page.",
            lambda: load_tool_settings(home).provider_for("web.fetch"),
            lambda v: tool_cmd.set_tool(home, "web.fetch", provider=v),
            _one_of(fetches),
            choices=fetches,
            later=later,
        ),
    ]


# -- models ------------------------------------------------------------------------------------


def _models(home: Home) -> list[Setting]:
    from ombro import models, redteam
    from ombro.settings import load_models, load_preferences, set_thinking
    from ombro.thinking import DEFAULT, LABELS

    names = {n: n for n in models.names(home)}

    def default() -> str:
        return models.default_name(home) or next(iter(names), "default")

    def set_default(v: str) -> Callable[[], None]:
        # A default written out in full is kept under a name of its own: that is what undo goes back to.
        old = models.default_name(home)
        if old is None:
            old = models.entry_name(load_models(home)["default"].model)
            old += "-model" if old in models.ALIASES else ""
        models.set_default(home, v)
        return lambda: models.set_default(home, old)

    return [
        Setting(
            "default_model",
            "Default model",
            "Used by Ombro and every crew member without a model of its own. Others are connected on the Setup page.",
            default,
            set_default,
            _one_of(names),
            choices=names,
            later="from your next chat or job",
        ),
        Setting(
            "thinking",
            "Thinking",
            "How much models think before they answer.",
            lambda: load_preferences(home).thinking or DEFAULT,
            lambda v: _none(set_thinking(home, v)),
            _one_of(LABELS),
            choices=dict(LABELS),
        ),
        Setting(
            "red_team.on",
            "Red team",
            "The critic beside Ombro, for serious work.",
            lambda: redteam.settings(home).enabled,
            lambda v: _none(redteam.save(home, enabled=v)),
            _flag,
        ),
        Setting(
            "red_team.model",
            "The Red team's model",
            "",
            lambda: redteam.settings(home).model,
            lambda v: _none(redteam.save(home, model=v)),
            _one_of({"default": "default", **names}),
            choices={"default": "default", **names},
        ),
        Setting(
            "red_team.notes",
            "Notes for the Red team",
            "What to look hard at, and what to leave alone. Give the whole text.",
            lambda: redteam.settings(home).notes,
            lambda v: _none(redteam.save(home, notes=v)),
            _text,
            asks=_text_asks,
            long=True,
        ),
    ]


# -- crews, roles and skills ---------------------------------------------------------------------


def _back(moved: Path, path: Path) -> Callable[[], None]:
    """Undo for something deleted, which only ever moved to removed/: it moves back."""

    def undo() -> None:
        if path.exists():
            raise SetupError("there's another by that name now")
        if not moved.exists():
            raise SetupError("it isn't in the removed folder any more")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(moved), str(path))

    return undo


def _deletes(
    key: str,
    what: str,
    remove: Callable[[], Callable[[], None]],
    there: Callable[[], bool],
    check: Callable[[], Any] | None = None,
) -> Setting:
    def parse(value: Any) -> str:
        if str(value).strip().lower() != DELETE:
            raise SetupError(f'the only value is "{DELETE}"')
        c = check() if check is not None else None
        if c is not None and c.blocked:
            raise SetupError(c.blocked)
        return DELETE

    def asks(old: Any, new: Any) -> str:
        c = check() if check is not None else None
        return " ".join([*(c.warnings if c is not None else []), "It moves to Ombro's removed folder."])

    return Setting(
        key,
        what[0].upper() + what[1:],
        f'"{DELETE}" deletes it.',
        lambda: "kept" if there() else "deleted",
        lambda v: remove(),
        parse,
        asks=asks,
        deletes=True,
    )


def _role_title(folder: Path) -> str:
    from ombro.role_edit import _title_of

    return _title_of(folder)


def _crews(home: Home) -> list[Setting]:
    from ombro import models, removing, skills
    from ombro.home import set_crew_title
    from ombro.role_edit import write_soul
    from ombro.settings import load_preferences, set_preference

    names = {"default": "the default model", **{n: n for n in models.names(home)}}

    def model_of(folder: Path) -> str:
        meta, _ = mdfile.read(folder / "config.md")
        return str(meta.get("model") or ("cheap" if meta.get("kind") == "helper" else "default"))

    def own(key: str, who: str, title: str, folder: Path, later: str = "") -> list[Setting]:
        return [
            Setting(
                f"{key}.model",
                f"{title}'s model",
                "",
                lambda: model_of(folder),
                lambda v: models.set_role_model(home, who, v),
                _one_of(names),
                choices=names,
                later=later,
            ),
            Setting(
                f"{key}.soul",
                f"{title}'s soul",
                "How they work, in a few paragraphs. Give the whole text.",
                lambda: mdfile.prompt_text(mdfile.read(folder / "soul.md")[1]).strip(),
                lambda v: write_soul(folder, v),
                _needed,
                asks=_text_asks,
                long=True,
                later=later,
            ),
        ]

    def remove_crew(crew: str) -> Callable[[], None]:
        was_default = load_preferences(home).default_crew == crew
        back = _back(removing.remove_crew(home, crew), home.crew_dir(crew))

        def undo() -> None:
            back()
            if was_default:
                set_preference(home, "default_crew", crew)

        return undo

    out = own("ombro", "lead", "Ombro", home.lead_dir, "from your next chat or job")
    for crew in home.crews():
        out.append(
            Setting(
                f"crew.{crew}.title",
                f"The name of {crew_phrase(home, crew)}",
                "",
                lambda c=crew: crew_title(home, c),
                lambda v, c=crew: set_crew_title(home, c, v),
                _line,
            )
        )
        out.append(
            _deletes(
                f"crew.{crew}",
                crew_phrase(home, crew),
                lambda c=crew: remove_crew(c),
                lambda c=crew: c in home.crews(),
                lambda c=crew: removing.check_crew(home, c),
            )
        )
        base = home.roles_dir(crew)
        for folder in sorted(base.iterdir()) if base.is_dir() else []:
            if folder.name.startswith(".") or not (folder / "config.md").is_file():
                continue
            who, title = f"{crew}/{folder.name}", f"{_role_title(folder)} ({crew_title(home, crew)})"
            out += own(f"role.{who}", who, title, folder)
            out.append(
                _deletes(
                    f"role.{who}",
                    title,
                    lambda c=crew, f=folder: _back(removing.remove_role(home, c, f.name), f),
                    folder.is_dir,
                    lambda c=crew, f=folder: removing.check_role(home, c, f.name),
                )
            )
    for name in skills.library(home):
        out.append(
            _deletes(
                f"skill.{name}",
                f"the skill “{name}”",
                lambda n=name: _back(removing.remove_skill(home, n), home.skills_dir / n),
                lambda n=name: (home.skills_dir / n).is_dir(),
                lambda n=name: removing.check_skill(home, n),
            )
        )
    return out


# -- shared folders --------------------------------------------------------------------------------

ACCESS = {"read": "Read only", "write": "Read and change", "remove": "Not shared"}


def _folders(home: Home) -> list[Setting]:
    from ombro import folders

    def set_access(name: str, path: str, v: str) -> None:
        if v == "remove":
            folders.remove(home, name)
        else:
            folders.add(home, folders.written_path(path), name, v)

    def access(name: str) -> str:
        g = folders.load(home)[0].get(name)
        return g.access if g else "remove"

    def asks(path: str) -> Callable[[Any, Any], str]:
        def why(old: Any, new: Any) -> str:
            if new == "write" and old != "write":
                return f"Every job could read {path}, and I could change files in it."
            return f"Every job could read what's in {path}." if new == "read" and old == "remove" else ""

        return why

    def new_folder(value: Any) -> str:
        text = _needed(value)
        how, _, path = text.partition(" ")
        if how not in ("read", "write"):
            how, path = "read", text
        real = folders.check_place(path.strip(), home)
        if folders.find(folders.load(home)[0], real) is not None:
            raise SetupError(f"{folders.display_path(real)} is already shared; change its own setting")
        return f"{how} {folders.display_path(real)}"

    def share(value: str) -> Callable[[], None]:
        how, _, path = value.partition(" ")
        real = folders.written_path(path)  # "~/…" from the home folder it was shown with
        g = folders.add(home, real, folders.suggest_name(real, set(folders.load(home)[0])), how)
        return lambda: _none(folders.remove(home, g.name))

    def new_asks(old: Any, new: Any) -> str:
        how, _, path = str(new).partition(" ")
        return asks(path)("remove", how)

    out = [
        Setting(
            "folder.new",
            "Share a folder",
            'Give "read" or "write" and the folder\'s full path: "read ~/Documents/Brand".',
            lambda: "",
            share,
            new_folder,
            asks=new_asks,
            adds=True,
            shown=lambda v: f"{v.partition(' ')[2]} ({ACCESS[v.partition(' ')[0]].lower()})" if v else "not shared",
        )
    ]
    for g in folders.load(home)[0].values():
        out.append(
            Setting(
                f"folder.{g.name}",
                f"The shared folder {g.path}",
                "What Ombro may do in it; remove stops sharing it (its files stay).",
                lambda n=g.name: access(n),
                lambda v, n=g.name, p=g.path: set_access(n, p, v),
                _one_of(ACCESS),
                choices=ACCESS,
                asks=asks(g.path),
            )
        )
    return out


# -- schedules -------------------------------------------------------------------------------------


def _schedules(home: Home) -> list[Setting]:
    from ombro import cron as cronmod
    from ombro import schedules

    def when(value: Any) -> str:
        cron, _, until = _needed(value).partition(" until ")
        parsed = cronmod.parse(cron)
        end = schedules.check_until(parsed, until.strip() or None)
        return f"{parsed.text} until {end.isoformat()}" if end else parsed.text

    def read_when(name: str) -> str:
        s = schedules.find_schedule(home, name)
        return f"{s.cron_text} until {s.until.isoformat()}" if s.until else s.cron_text

    def write_when(name: str, value: str) -> None:
        cron, _, until = value.partition(" until ")
        schedules.set_timing(schedules.find_schedule(home, name).path, cron, until or None)

    def words(value: str) -> str:
        cron, _, until = value.partition(" until ")
        parsed, end = cronmod.parse(cron), schedules.parse_until(until or None)
        return cronmod.in_words(parsed, end) or cronmod.describe(parsed, end)

    out: list[Setting] = []
    for s in schedules.all_schedules(home):
        if s.cron is None:
            continue  # its file has a problem, which the Scheduled page shows
        what = f"the schedule “{s.name}”"

        def path(n: str = s.name) -> Path:
            return schedules.find_schedule(home, n).path

        out += [
            Setting(
                f"schedule.{s.name}.on",
                f"{what[0].upper()}{what[1:]}",
                "Whether it runs; off pauses it.",
                lambda n=s.name: schedules.find_schedule(home, n).enabled,
                lambda v, p=path: schedules.set_enabled(p(), v),
                _flag,
            ),
            Setting(
                f"schedule.{s.name}.when",
                f"When {what} runs",
                'Five-field cron in local time, with the last day it runs if it ends: "30 8 * * 1-5" or '
                '"0 10 * * * until 2026-12-31". The user is shown it in words; never show them cron.',
                lambda n=s.name: read_when(n),
                lambda v, n=s.name: write_when(n, v),
                when,
                shown=words,
            ),
            Setting(
                f"schedule.{s.name}.catch_up",
                f"Catching up, for {what}",
                "Whether a run missed while the machine slept is made on waking.",
                lambda n=s.name: schedules.find_schedule(home, n).catch_up,
                lambda v, p=path: schedules.set_catch_up(p(), v),
                _flag,
            ),
            Setting(
                f"schedule.{s.name}.only_new",
                f"Telling you only what's new, for {what}",
                "Whether the user hears of a run only when it finds something new.",
                lambda n=s.name: schedules.find_schedule(home, n).only_new,
                lambda v, p=path: schedules.set_only_new(p(), v),
                _flag,
            ),
            _deletes(
                f"schedule.{s.name}",
                what,
                lambda n=s.name: _remove_schedule(home, n),
                lambda n=s.name: (home.schedules_dir / f"{n}.md").is_file(),
            ),
        ]
    return out


def _remove_schedule(home: Home, name: str) -> Callable[[], None]:
    from ombro import schedules

    s = schedules.find_schedule(home, name)
    return _back(schedules.remove_schedule(home, s), s.path)


# -- chat apps ---------------------------------------------------------------------------------------

APPROVE_WHY = "Anyone with your phone unlocked could then approve what waits for your yes."


def _chat_apps(home: Home) -> list[Setting]:
    from ombro.channels.approvals import KIND_WORDS
    from ombro.channels.store import KINDS, TELL, Store

    store = Store(home)
    if not store.read().paired:
        return []
    contents = {"notify": "Notify only", "full": "Full content"}
    approve = {"off": "Off", "some": "Not for some kinds", "on": "On"}
    told = {
        "approvals": "something waits for approval",
        "jobs": "a job ends",
        "scheduled": "a scheduled job ends",
        "needs_you": "a job needs you at the computer",
        "alerts": "something in the Hub can't wait",
    }

    def kinds(value: Any) -> list[str]:
        given = _items(value)
        if any(k not in KINDS for k in given):
            raise SetupError(f"choose from: {', '.join(KINDS)}")
        return list(dict.fromkeys(given))

    def tell(what: str, on: bool) -> None:
        store.change(tell={**store.read().tell, what: on})

    return [
        Setting(
            "telegram.content",
            "What Telegram is sent",
            "Full messages, or only a note that something needs the user.",
            lambda: store.read().content,
            lambda v: _none(store.change(content=v)),
            _one_of(contents),
            choices=contents,
            asks=_looser(
                ("notify", "full"),
                {"full": "Handovers and approvals would go through Telegram, which isn't end-to-end encrypted."},
            ),
        ),
        Setting(
            "telegram.approvals",
            "Approving from Telegram",
            "",
            lambda: store.read().approve,
            lambda v: _none(store.change(approve=v)),
            _one_of(approve),
            choices=approve,
            asks=_looser(("off", "some", "on"), {"some": APPROVE_WHY, "on": APPROVE_WHY}),
        ),
        Setting(
            "telegram.approve_in_app_only",
            "What is approved only in the app",
            f"A list from: {', '.join(f'{k} ({KIND_WORDS[k]})' for k in KINDS)}.",
            lambda: store.read().keep_in_app,
            lambda v: _none(store.change(keep_in_app=v)),
            kinds,
            asks=lambda old, new: APPROVE_WHY if set(old) - set(new) else "",
        ),
        *(
            Setting(
                f"telegram.tell.{t}",
                f"Telegram tells you when {told[t]}",
                "",
                lambda t=t: bool(store.read().tell.get(t, True)),
                lambda v, t=t: tell(t, v),
                _flag,
            )
            for t in TELL
        ),
    ]
