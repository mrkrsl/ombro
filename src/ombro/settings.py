"""Limits, models and preferences, read from the home directory."""

from __future__ import annotations

import copy
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from ombro import mdfile
from ombro.home import DEFAULT_CREW, LIMITS_META, Home


class SetupError(Exception):
    """Something in the home directory stops a job from starting."""


# ---------------------------------------------------------------------------
# Limits

_DURATION = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(s|sec|secs|m|min|mins|h|hr|hrs)?\s*$")


def parse_duration(value: Any) -> float:
    if isinstance(value, bool):
        raise SetupError(f"not a duration: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    m = _DURATION.match(str(value))
    if not m:
        raise SetupError(f"not a duration: {value!r} (use e.g. 90s, 30m, 2h)")
    n, unit = float(m.group(1)), (m.group(2) or "s")[0]
    return n * {"s": 1, "m": 60, "h": 3600}[unit]


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m"
    if m:
        return f"{m}m {s:02d}s"
    return f"{s}s"


# Allowance levels. One word in limits.md sets the token, round and time caps
# for jobs and interviews, so nothing runs away. Any single value can still be
# set by hand in limits.md or a spec, which wins over the level.
# A chat's window (chat_history_chars) of None fits the model: as much as its context holds (ombro.context).
# 2 Dec 2026: chats were given room to read whole files (200,000 characters and 200,000 tokens a chat
# at moderate until then), and the light level ("conservative") was removed: it stopped most jobs.
# 4 Dec 2026: every level raised. The caps were set early, for fear of cost, and stopped real work: they
# are there to stop a runaway, not to ration what Ombro does. Moderate is what generous was (it was
# 800,000 tokens, 8 rounds and 30 minutes a job); generous gives a job 10,000,000 tokens (2,000,000
# until then), 40 rounds (16) and 4 hours (2). chat_calls_per_message (20 at every level until then) is
# set by the level too, and when it runs out in a chat, Ombro asks whether to carry on.
ALLOWANCES: dict[str, dict[str, Any]] = {
    "moderate": {
        "max_tokens": 2_000_000,
        "max_rounds": 16,
        "job_timeout": "1h",
        "interview_max_tokens": 250_000,
        "chat_max_tokens": 3_000_000,
        "chat_history_chars": 500_000,
        "chat_attach_chars": 100_000,
        "chat_calls_per_message": 40,
    },
    "generous": {
        "max_tokens": 10_000_000,
        "max_rounds": 40,
        "job_timeout": "4h",
        "interview_max_tokens": 1_000_000,
        "chat_max_tokens": 15_000_000,
        "chat_history_chars": None,
        "chat_attach_chars": 150_000,
        "chat_calls_per_message": 100,
    },
    "unlimited": {
        "max_tokens": None,
        "max_rounds": 100,
        "job_timeout": "12h",
        "interview_max_tokens": None,
        "chat_max_tokens": None,
        "chat_history_chars": None,
        "chat_attach_chars": 300_000,
        "chat_calls_per_message": 250,
    },
}
DEFAULT_ALLOWANCE = "generous"  # moderate stopped every real research job
RETIRED_ALLOWANCES = {"conservative": "moderate", "light": "moderate"}  # read as the level that replaced them
LEVEL_KEYS = (
    "max_tokens",
    "max_rounds",
    "job_timeout",
    "interview_max_tokens",
    "chat_max_tokens",
    "chat_history_chars",
    "chat_attach_chars",
    "chat_calls_per_message",
)
# Memory and chat settings, in characters where they bound text. Defaults for
# jobs recorded before they existed, and for limits.md files that leave them out.
MEMORY_CHAT_DEFAULTS: dict[str, Any] = {
    "memory_notes_max_chars": 20_000,
    "memory_index_entries": 20,
    "memory_index_entry_chars": 200,
    "memory_search_max_chars": 12_000,
    "chat_max_tokens": 200_000,
    "chat_history_chars": 200_000,
    "chat_attach_chars": 40_000,
    "fetch_max_query": 1000,
    "chat_calls_per_message": 20,
    "chat_tool_max_calls": {},  # by hand only: a chat counts only what a job does (paid services)
}
# Scheduler settings: how late a tick may start a slot, and how many scheduled
# jobs may start in one tick or be in progress at once.
SCHEDULE_DEFAULTS: dict[str, Any] = {"schedule_grace": "15m", "schedule_max_running": 2, "schedule_max_starts": 3}
# Code execution: limits on each script code.run runs.
CODE_DEFAULTS: dict[str, Any] = {
    "code_timeout": "5m",
    "code_max_memory": "1GB",
    "code_output_chars": 30_000,
    "code_max_total": "2GB",
}
# Skills: the listing in a prompt, a read, a model-written SKILL.md, and proposals waiting.
SKILL_DEFAULTS: dict[str, Any] = {
    "skills_list_chars": 4_000,
    "skill_read_chars": 20_000,
    "skill_max_chars": 10_000,
    "skill_proposals_waiting": 10,
}
# The browser: how long a job or chat waits for the user when it needs them there (a CAPTCHA, or a
# step they finish themselves). Waiting isn't work: it doesn't count towards the job's time limit.
BROWSER_DEFAULTS: dict[str, Any] = {"browser_wait": "30m"}
# Your circle: the most of what people in it said that Ombro is given, in characters.
CIRCLE_DEFAULTS: dict[str, Any] = {"circle_updates_max_chars": 3_000}
# Tool calls are counted against a cap only where each call is billed: web.search and web.fetch through a
# service that charges per call (PROVIDER_CALLS), and any tool given max_calls in tools.md or limits.md.
# Everything else (files, memory, the browser, code.run, a free search engine, MCP and API tools that
# don't say they bill) is bounded only against a runaway: tokens, time, steps, rounds and loop detection.
# (4 Dec 2026. Until then every tool had a cap, 20 a job and 10 a chat by default: a chat ran out of
# edits halfway through changing one document.) A paid service's calls grow with the level; unlimited
# has no cap. Values set by hand still win.
PAID_SCALE: dict[str, int | None] = {"moderate": 1, "generous": 3, "unlimited": None}
FREE_PROVIDERS = {"duckduckgo", "browser", "searxng"}  # no cap: nothing is billed per call
CHAT_MAX_MESSAGES = 10_000  # chat is bounded by tokens, not by how many messages are sent
# Settings from earlier versions that are accepted and ignored.
RETIRED_LIMITS = ("budget_usd", "tool_cost_per_call")
# max_steps, model calls for one brief. Since 21 Dec 2026 there is no count unless you set one by hand: tokens,
# time and loop detection bound a brief. (Before: 17 Nov 15 calls left a specialist four to write a document with;
# 19 Nov Ombro 6 to 40, a helper 20 to 30; 4 Dec 100, 100 and 60; the Red team 30, which still stopped checks.)
# A built-in default written into a role's config.md (by the role interview) or into limits.md (by
# ombro.home.new_limits) counts as unset.
OLD_STEPS = {"lead": (6, 40, 100), "specialist": (15, 40, 100), "helper": (8, 20, 30, 60)}


def upgraded_steps(kind: str, value: Any) -> Any:
    """max_steps for a kind as written in a file: an old built-in default is no count (None)."""
    return None if not isinstance(value, bool) and value in OLD_STEPS.get(kind, ()) else value


# Limits that were renamed: read under their old names too (jobs were once called runs).
RENAMED_LIMITS = {"run_timeout": "job_timeout"}


def hand_set(meta: dict) -> dict:
    """limits.md's values as written, with a retired level's name read as the level that replaced it."""
    if str(meta.get("allowance") or "").strip().lower() in RETIRED_ALLOWANCES:
        meta = {**meta, "allowance": RETIRED_ALLOWANCES[str(meta["allowance"]).strip().lower()]}
    return meta


def _renamed(d: dict) -> dict:
    return {RENAMED_LIMITS.get(k, k): v for k, v in d.items()} if any(k in RENAMED_LIMITS for k in d) else d


INTERVIEW_TIMEOUT = 6 * 3600.0  # interviews wait on a person; the token and turn caps bound them


_SIZE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(b|kb|mb|gb)?\s*$", re.IGNORECASE)


def parse_size(value: Any) -> int:
    """Bytes from 1GB, 512MB, 800kb or a plain number of bytes."""
    if isinstance(value, bool):
        raise SetupError(f"not a size: {value!r}")
    if isinstance(value, (int, float)):
        return int(value)
    m = _SIZE.match(str(value))
    if not m:
        raise SetupError(f"not a size: {value!r} (use e.g. 512MB or 1GB)")
    n, unit = float(m.group(1)), (m.group(2) or "b").lower()
    return int(n * {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3}[unit])


def format_size(n: int) -> str:
    for unit, size in (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024)):
        if n >= size:
            v = n / size
            return f"{v:.0f} {unit}" if v == int(v) else f"{v:.1f} {unit}"
    return f"{n} bytes"


def format_tokens(n: int | None) -> str:
    return "no cap" if n is None else f"{n:,}"


@dataclass(frozen=True)
class Limits:
    max_tokens: int | None
    max_rounds: int
    job_timeout: float
    max_output_tokens: int
    report_reserve: float
    loop_threshold: int
    allowance: str = DEFAULT_ALLOWANCE
    max_steps: dict[str, int] = field(default_factory=dict)
    tool_max_calls: dict[str, int] = field(default_factory=dict)
    report_max_output_tokens: int = 16000
    report_timeout: float = 300.0
    interview_max_tokens: int | None = 100_000
    interview_max_turns: int = 40
    memory_notes_max_chars: int = 20_000
    memory_index_entries: int = 20
    memory_index_entry_chars: int = 200
    memory_search_max_chars: int = 4_000
    chat_max_tokens: int | None = 200_000
    chat_history_chars: int | None = None  # None: as much as the model's context holds
    chat_attach_chars: int = 100_000  # of an attached file's text, in the message to Ombro
    fetch_max_query: int = 1000  # characters after ? in an address web.fetch will fetch
    chat_calls_per_message: int = 20
    chat_tool_max_calls: dict[str, int] = field(default_factory=dict)
    schedule_grace: float = 900.0
    schedule_max_running: int = 2
    schedule_max_starts: int = 3
    code_timeout: float = 60.0
    code_max_memory: int = 1024**3
    code_output_chars: int = 30_000
    code_max_total: int = 2 * 1024**3  # all the files in workspace/ and scratch/ together
    skills_list_chars: int = 4_000
    circle_updates_max_chars: int = 3_000
    browser_wait: float = 1800.0
    skill_read_chars: int = 20_000
    skill_max_chars: int = 10_000
    skill_proposals_waiting: int = 10

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Limits":
        known = set(cls.__dataclass_fields__)
        # Absent from jobs made before they existed.
        d = {
            "allowance": "custom",
            "interview_max_tokens": ALLOWANCES[DEFAULT_ALLOWANCE]["interview_max_tokens"],
            "interview_max_turns": 40,
            "max_steps": {},  # no count since 21 Dec 2026, unless set by hand
            **copy.deepcopy(MEMORY_CHAT_DEFAULTS),
            **SCHEDULE_DEFAULTS,
            **CODE_DEFAULTS,
            **BROWSER_DEFAULTS,
            **SKILL_DEFAULTS,
            **CIRCLE_DEFAULTS,
            **{k: v for k, v in _renamed(d).items() if k not in RETIRED_LIMITS},
        }
        unknown = set(d) - known
        if unknown:
            raise SetupError(f"unknown limit(s): {', '.join(sorted(unknown))}")
        missing = known - set(d)
        if missing:
            raise SetupError(f"missing limit(s): {', '.join(sorted(missing))}")

        def pos_num(name: str, v: Any, integer: bool = False) -> Any:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0:
                raise SetupError(f"limit {name} must be a positive number, not {v!r}")
            if integer:
                if int(v) != v:
                    raise SetupError(f"limit {name} must be a whole number, not {v!r}")
                return int(v)
            return float(v)

        def token_cap(name: str, v: Any) -> int | None:
            if v is None or (isinstance(v, str) and v.strip().lower() in ("unlimited", "none", "auto")):
                return None
            return pos_num(name, v, integer=True)

        def int_map(name: str, v: Any) -> dict[str, int]:
            if not isinstance(v, dict):
                raise SetupError(f"limit {name} must be a mapping")
            return {str(k): pos_num(f"{name}.{k}", n, integer=True) for k, n in v.items()}

        reserve = d["report_reserve"]
        if isinstance(reserve, bool) or not isinstance(reserve, (int, float)) or not 0 <= reserve <= 0.5:
            raise SetupError("limit report_reserve must be between 0 and 0.5")
        tool_calls = int_map("tool_max_calls", d["tool_max_calls"])
        chat_calls = int_map("chat_tool_max_calls", d["chat_tool_max_calls"])
        return cls(
            allowance=str(d["allowance"]),
            max_tokens=token_cap("max_tokens", d["max_tokens"]),
            max_rounds=pos_num("max_rounds", d["max_rounds"], integer=True),
            job_timeout=pos_num("job_timeout", parse_duration(d["job_timeout"])),
            max_output_tokens=pos_num("max_output_tokens", d["max_output_tokens"], integer=True),
            report_reserve=float(reserve),
            loop_threshold=pos_num("loop_threshold", d["loop_threshold"], integer=True),
            max_steps={
                k: n
                for k, n in int_map("max_steps", d.get("max_steps") or {}).items()
                if upgraded_steps(k, n) is not None
            },
            tool_max_calls=tool_calls,
            report_max_output_tokens=pos_num("report_max_output_tokens", d["report_max_output_tokens"], integer=True),
            report_timeout=pos_num("report_timeout", parse_duration(d["report_timeout"])),
            interview_max_tokens=token_cap("interview_max_tokens", d["interview_max_tokens"]),
            interview_max_turns=pos_num("interview_max_turns", d["interview_max_turns"], integer=True),
            memory_notes_max_chars=pos_num("memory_notes_max_chars", d["memory_notes_max_chars"], integer=True),
            memory_index_entries=pos_num("memory_index_entries", d["memory_index_entries"], integer=True),
            memory_index_entry_chars=pos_num("memory_index_entry_chars", d["memory_index_entry_chars"], integer=True),
            memory_search_max_chars=pos_num("memory_search_max_chars", d["memory_search_max_chars"], integer=True),
            chat_max_tokens=token_cap("chat_max_tokens", d["chat_max_tokens"]),
            chat_history_chars=token_cap("chat_history_chars", d["chat_history_chars"]),
            chat_attach_chars=pos_num("chat_attach_chars", d["chat_attach_chars"], integer=True),
            fetch_max_query=pos_num("fetch_max_query", d["fetch_max_query"], integer=True),
            chat_calls_per_message=pos_num("chat_calls_per_message", d["chat_calls_per_message"], integer=True),
            chat_tool_max_calls=chat_calls,
            schedule_grace=pos_num("schedule_grace", parse_duration(d["schedule_grace"])),
            schedule_max_running=pos_num("schedule_max_running", d["schedule_max_running"], integer=True),
            schedule_max_starts=pos_num("schedule_max_starts", d["schedule_max_starts"], integer=True),
            code_timeout=pos_num("code_timeout", parse_duration(d["code_timeout"])),
            code_max_memory=pos_num("code_max_memory", parse_size(d["code_max_memory"]), integer=True),
            code_output_chars=pos_num("code_output_chars", d["code_output_chars"], integer=True),
            code_max_total=pos_num("code_max_total", parse_size(d["code_max_total"]), integer=True),
            browser_wait=pos_num("browser_wait", parse_duration(d["browser_wait"])),
            **{k: pos_num(k, d[k], integer=True) for k in SKILL_DEFAULTS},
            **{k: pos_num(k, d[k], integer=True) for k in CIRCLE_DEFAULTS},
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def max_calls_for(self, tool: str) -> int | None:
        """The cap on a tool's calls, or None for none (all but paid services, unless set by hand)."""
        return self.tool_max_calls.get(tool, self.tool_max_calls.get("default"))

    def for_interview(self) -> "Limits":
        """The limits one interview runs under: its own token cap, a turn cap, no reserve."""
        from dataclasses import replace

        return replace(
            self,
            max_tokens=self.interview_max_tokens,
            max_rounds=self.interview_max_turns,
            job_timeout=INTERVIEW_TIMEOUT,
            report_reserve=0.0,
        )

    def for_chat(self) -> "Limits":
        """The limits one chat session runs under: its own token cap, and a job's caps on paid services
        (for the whole chat) with any set by hand for chats."""
        from dataclasses import replace

        return replace(
            self,
            max_tokens=self.chat_max_tokens,
            max_rounds=CHAT_MAX_MESSAGES,
            job_timeout=INTERVIEW_TIMEOUT,
            report_reserve=0.0,
            tool_max_calls={**self.tool_max_calls, **self.chat_tool_max_calls},
        )


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _layer(acc: dict, layer: dict) -> dict:
    """Merge one layer of settings. A layer that names an allowance replaces the
    level-set values from earlier layers; values it sets by hand still win."""
    layer = _renamed(layer or {})
    if "allowance" in layer:
        acc = {k: v for k, v in acc.items() if k not in LEVEL_KEYS}
    return _deep_merge(acc, layer)


def resolve_allowance(merged: dict) -> dict:
    level = str(merged.get("allowance") or DEFAULT_ALLOWANCE).strip().lower()
    level = RETIRED_ALLOWANCES.get(level, level)
    if level not in ALLOWANCES:
        raise SetupError(f"allowance must be one of {', '.join(ALLOWANCES)}, not {merged.get('allowance')!r}")
    return {**ALLOWANCES[level], **merged, "allowance": level}


def load_limits(
    home: Home,
    overrides: dict | None = None,
    tools: "ToolSettings | None" = None,
    schedule: dict | None = None,
) -> Limits:
    """limits.md, then per-tool caps from tools.md, then a spec's
    overrides, then a schedule's."""
    meta = hand_set(mdfile.read(home.limits)[0] if home.limits.is_file() else {})
    merged = _layer(copy.deepcopy(LIMITS_META), meta)
    tools = tools if tools is not None else load_tool_settings(home)
    per_tool: dict[str, dict] = {"tool_max_calls": {}}
    level = str(merged.get("allowance") or DEFAULT_ALLOWANCE).strip().lower()
    scale = PAID_SCALE.get(RETIRED_ALLOWANCES.get(level, level), 1)
    for name in PROVIDER_TOOLS:  # only a service that bills for each call is counted
        provider = tools.provider_for(name)
        if provider not in FREE_PROVIDERS and scale is not None:
            per_tool["tool_max_calls"][name] = PROVIDER_CALLS.get((name, provider), 30) * scale
    from ombro.apitool import tool_names

    for api, cfg in tools.apis.items():  # a web API's tools are counted when it says it bills (max_calls)
        if cfg.get("max_calls"):
            for name in tool_names(api, cfg):
                per_tool["tool_max_calls"][name] = cfg["max_calls"]
    for name, cfg in tools.tools.items():
        if "max_calls" in cfg:
            per_tool["tool_max_calls"][name] = cfg["max_calls"]
    merged = _layer(_layer(_layer(merged, per_tool), overrides or {}), schedule or {})
    return Limits.from_dict(resolve_allowance(merged))


# ---------------------------------------------------------------------------
# Tools (tools.md)

# The native tools that use a provider, the providers each may use, and the default.
# web.search: in the browser (a search engine's own page), DuckDuckGo without a browser, a SearXNG
# of your own, the search APIs that need a key (ombro.providers.search_apis), or another by address.
PROVIDER_TOOLS: dict[str, tuple[tuple[str, ...], str]] = {
    "web.search": (
        ("browser", "duckduckgo", "searxng", "brave", "tavily", "exa", "serper", "firecrawl", "custom", "fake"),
        "duckduckgo",
    ),
    "web.fetch": (("browser", "tavily", "exa", "serper", "jina", "firecrawl", "fake"), "browser"),
}
# The key each provider must have, by its usual name (tools.md `providers: <name>: key:` renames it).
PROVIDER_KEYS = {
    "firecrawl": "FIRECRAWL_API_KEY",
    "brave": "BRAVE_SEARCH_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "exa": "EXA_API_KEY",
    "serper": "SERPER_API_KEY",
}
# Keys a provider may have but can work without (used once tools.md names them): another search
# API's, a SearXNG's, and Jina Reader's for a higher rate limit. And Kagi's session token, for
# searching Kagi in the browser.
OPTIONAL_KEYS = {"custom": "SEARCH_API_KEY", "searxng": "SEARXNG_API_KEY", "jina": "JINA_API_KEY"}
KAGI_KEY = "KAGI_SESSION_TOKEN"
# web.search in the browser: the engines offered, each by its results address ({query} is the
# words). `providers: browser: search_engine:` is one of these names, or another engine's home page
# (or results address with %s or {query}). DuckDuckGo's plain page needs no scripts.
SEARCH_ENGINES = {
    "duckduckgo": "https://html.duckduckgo.com/html/?q={query}",
    "bing": "https://www.bing.com/search?q={query}",
    "ecosia": "https://www.ecosia.org/search?q={query}",
    "startpage": "https://www.startpage.com/sp/search?query={query}",
    "kagi": "https://kagi.com/search?q={query}",
    "brave": "https://search.brave.com/search?q={query}",
    "qwant": "https://www.qwant.com/?q={query}",
    "google": "https://www.google.com/search?q={query}",
}
DEFAULT_ENGINE = "duckduckgo"
# Calls a job may make, by tool and provider, unless tools.md says: fewer where each call is billed.
PROVIDER_CALLS = {
    ("web.search", "firecrawl"): 20,
    ("web.fetch", "firecrawl"): 30,
    ("web.search", "duckduckgo"): 60,
    ("web.search", "browser"): 40,
    ("web.search", "searxng"): 60,
    ("web.search", "brave"): 20,
    ("web.search", "tavily"): 20,
    ("web.search", "exa"): 20,
    ("web.search", "serper"): 20,
    ("web.search", "custom"): 20,
    ("web.fetch", "tavily"): 30,
    ("web.fetch", "exa"): 30,
    ("web.fetch", "serper"): 30,
    ("web.fetch", "jina"): 30,
    ("web.fetch", "browser"): 100,
    ("web.search", "fake"): 20,
    ("web.fetch", "fake"): 30,
}
# The browser's tools (ombro.browser): calls a job may make, unless limits.md or tools.md says.
BROWSER_CALLS = {
    "browser.open": 60,
    "browser.click": 100,
    "browser.type": 60,
    "browser.screenshot": 20,
    "browser.submit": 10,
    "browser.hand_over": 10,
}
_TOOL_FIELDS = {"provider", "max_calls", "class", "permission"}
# Accepted in tools.md from earlier versions, and ignored.
_RETIRED_TOOL_FIELDS = {"cost_per_call"}
_SERVER_FIELDS = {
    "command",
    "args",
    "env",
    "pass_env",
    "url",
    "headers",
    "timeout",
    "start_timeout",
    "class",
    "client_id",
    "confirmed_internal",
}
TOOL_CLASSES = ("read-only", "internal", "external")
# A server-wide class covers its tools that are not read-only; reading stays reading.
SERVER_CLASSES = ("internal", "external")
# Earlier names: change and send from early versions, and read and work before the rename.
_OLD_CLASSES = {"change": "internal", "send": "external", "work": "internal", "read": "read-only"}
SERVER_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$")


@dataclass(frozen=True)
class ToolSettings:
    """Per-tool settings from tools.md. `tools` maps a tool name to its settings;
    `providers` maps a provider name to its own settings (such as which key it uses);
    `servers` maps an MCP server's name to how to start or reach it; `apis` maps a web API's
    name to its address, key and what it may do (ombro.apitool)."""

    tools: dict[str, dict[str, Any]] = field(default_factory=dict)
    providers: dict[str, dict[str, Any]] = field(default_factory=dict)
    servers: dict[str, dict[str, Any]] = field(default_factory=dict)
    apis: dict[str, dict[str, Any]] = field(default_factory=dict)
    composio: dict[str, Any] | None = None  # the user's Composio account (ombro.composio), if connected

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None, where: str = "tools.md") -> "ToolSettings":
        d = d or {}
        unknown = set(d) - {"tools", "providers", "servers", "apis", "composio"}
        if unknown:
            raise SetupError(
                f"{where}: unknown setting(s): {', '.join(sorted(unknown))} "
                "(use tools:, providers:, servers:, apis: and composio:)"
            )
        raw_tools = d.get("tools") or {}
        raw_providers = d.get("providers") or {}
        raw_servers = d.get("servers") or {}
        if not all(isinstance(x, dict) for x in (raw_tools, raw_providers, raw_servers)):
            raise SetupError(f"{where}: `tools`, `providers` and `servers` must be mappings")
        tools: dict[str, dict[str, Any]] = {}
        for name, cfg in raw_tools.items():
            name = str(name)
            cfg = cfg or {}
            if not isinstance(cfg, dict):
                raise SetupError(
                    f"{where}: settings for {name} must be a mapping, e.g. {{provider: fake, max_calls: 10}}"
                )
            bad = set(cfg) - _TOOL_FIELDS - _RETIRED_TOOL_FIELDS
            if bad:
                raise SetupError(f"{where}: {name} has unknown setting(s): {', '.join(sorted(bad))}")
            out: dict[str, Any] = {}
            if "provider" in cfg:
                provider = str(cfg["provider"])
                if name == "web.fetch" and provider == "direct":
                    provider = "browser"  # the plain download was retired: pages are read in the browser
                allowed = PROVIDER_TOOLS.get(name, ((), ""))[0]
                if provider not in allowed:
                    choices = ", ".join(allowed) if allowed else "none (this tool has no providers)"
                    raise SetupError(f"{where}: {name} cannot use provider {provider!r}; choose from {choices}")
                out["provider"] = provider
            if "max_calls" in cfg:
                v = cfg["max_calls"]
                if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
                    raise SetupError(f"{where}: max_calls for {name} must be a positive whole number")
                out["max_calls"] = v
            if "class" in cfg or ("permission" in cfg and name != "browser.submit"):
                if not name.startswith(("mcp.", "composio.")):
                    raise SetupError(
                        f"{where}: class and permission apply only to MCP tools (mcp.<server>.<tool>) "
                        f"and Composio's (composio.<toolkit>.<tool>), not {name}"
                    )
            if "class" in cfg:
                if cfg["class"] in _OLD_CLASSES:
                    raise SetupError(
                        f"{where}: class {cfg['class']!r} for {name} has been renamed; use "
                        f"{_OLD_CLASSES[cfg['class']]!r} (classes are read-only, internal and external)"
                    )
                if cfg["class"] not in TOOL_CLASSES:
                    raise SetupError(f"{where}: class for {name} must be one of {', '.join(TOOL_CLASSES)}")
                out["class"] = cfg["class"]
            if "permission" in cfg:
                if cfg["permission"] != "refuse":
                    raise SetupError(
                        f"{where}: permission for {name} can only be `refuse` here; whether a tool "
                        "runs or waits for approval is set by `outward:` in preferences or a spec"
                    )
                out["permission"] = "refuse"
            tools[name] = out
        providers: dict[str, dict[str, Any]] = {}
        for name, cfg in raw_providers.items():
            if not isinstance(cfg, dict):
                raise SetupError(f"{where}: settings for provider {name} must be a mapping")
            providers[str(name)] = dict(cfg)
        engine = (providers.get("browser") or {}).get("search_engine")
        if (
            engine is not None
            and str(engine) not in SEARCH_ENGINES
            and not str(engine).startswith(("http://", "https://"))
        ):
            raise SetupError(
                f"{where}: providers: browser: search_engine is one of {', '.join(SEARCH_ENGINES)}, "
                "or a search engine's address (https://…)"
            )
        servers: dict[str, dict[str, Any]] = {}
        for name, cfg in raw_servers.items():
            name = str(name)
            if not SERVER_NAME.match(name):
                raise SetupError(f"{where}: server name {name!r} must use lower-case letters, digits, - and _")
            if not isinstance(cfg, dict):
                raise SetupError(f"{where}: settings for server {name} must be a mapping")
            bad = set(cfg) - _SERVER_FIELDS
            if bad:
                raise SetupError(f"{where}: server {name} has unknown setting(s): {', '.join(sorted(bad))}")
            if bool(cfg.get("command")) == bool(cfg.get("url")):
                raise SetupError(
                    f"{where}: server {name} needs either `command` (a local server) or `url` (a remote one), not both"
                )
            if cfg.get("url") and not str(cfg["url"]).startswith(("https://", "http://")):
                raise SetupError(f"{where}: the url for server {name} must start with https://")
            for key in ("env", "headers"):
                if key in cfg and not isinstance(cfg[key] or {}, dict):
                    raise SetupError(f"{where}: `{key}` for server {name} must be a mapping")
            if "args" in cfg and not isinstance(cfg["args"] or [], list):
                raise SetupError(f"{where}: `args` for server {name} must be a list")
            if "pass_env" in cfg and (
                not isinstance(cfg["pass_env"] or [], list)
                or not all(
                    isinstance(n, str) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", n) for n in cfg["pass_env"] or []
                )
            ):
                raise SetupError(f"{where}: `pass_env` for server {name} must be a list of variable names")
            if "class" in cfg:
                if cfg["class"] in _OLD_CLASSES:
                    raise SetupError(
                        f"{where}: class {cfg['class']!r} for server {name} has been renamed; use "
                        f"{_OLD_CLASSES[cfg['class']]!r}"
                    )
                if cfg["class"] not in SERVER_CLASSES:
                    raise SetupError(
                        f"{where}: class for server {name} must be internal or external (it covers "
                        "the server's tools that are not read-only)"
                    )
            if "confirmed_internal" in cfg and (
                not isinstance(cfg["confirmed_internal"] or [], list)
                or not all(isinstance(n, str) and n for n in cfg["confirmed_internal"] or [])
            ):
                raise SetupError(
                    f"{where}: `confirmed_internal` for server {name} must be a list of its tools' names "
                    "(those you confirmed stay inside your organisation)"
                )
            for key in ("timeout", "start_timeout"):
                if key in cfg:
                    try:
                        cfg = {**cfg, key: parse_duration(cfg[key])}
                    except SetupError:
                        raise SetupError(f"{where}: {key} for server {name} must be a duration, e.g. 60s") from None
            servers[name] = dict(cfg)
        for name in tools:
            if name.startswith("mcp."):
                parts = name.split(".", 2)
                if len(parts) != 3 or not parts[2]:
                    raise SetupError(f"{where}: {name} should be mcp.<server>.<tool>")
        from ombro.apitool import check_apis

        apis = check_apis(d.get("apis") or {}, where)
        from ombro.composio import check as check_composio

        composio = check_composio(d.get("composio"), where)
        return cls(tools=tools, providers=providers, servers=servers, apis=apis, composio=composio)

    def to_dict(self) -> dict[str, Any]:
        out = {
            "tools": copy.deepcopy(self.tools),
            "providers": copy.deepcopy(self.providers),
            "servers": copy.deepcopy(self.servers),
        }
        if self.apis:
            out["apis"] = copy.deepcopy(self.apis)
        if self.composio:
            out["composio"] = copy.deepcopy(self.composio)
        return out

    def provider_for(self, tool: str) -> str:
        return self.tools.get(tool, {}).get("provider") or PROVIDER_TOOLS[tool][1]

    def key_name(self, provider: str) -> str | None:
        name = self.providers.get(provider, {}).get("key") or PROVIDER_KEYS.get(provider)
        return str(name) if name else None

    def search_engine(self) -> str:
        """web.search in the browser: an engine's name (SEARCH_ENGINES) or another's address."""
        return str((self.providers.get("browser") or {}).get("search_engine") or DEFAULT_ENGINE)


def load_tool_settings(home: Home) -> ToolSettings:
    if not home.tools.is_file():
        return ToolSettings()
    meta, _ = mdfile.read(home.tools)
    return ToolSettings.from_dict(meta, str(home.tools))


# ---------------------------------------------------------------------------
# Models


@dataclass(frozen=True)
class ModelSpec:
    name: str
    api: str
    model: str
    endpoint: str | None = None
    key: str | None = None
    script: str | None = None
    max_output_tokens: int | None = None  # the most this model may write in one reply, if less than the limit
    reasoning_effort: str | None = None  # how hard a thinking model thinks (sent as reasoning_effort), e.g. low
    max_concurrent: int | None = None  # calls in flight to this model's provider at once, across Ombro
    thinking: str | None = None  # this model's own thinking level (ombro.thinking.LEVELS), over the preference


def _positive_int(value, name: str, field: str, home: Home) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SetupError(f"{home.models}: model {name!r} has {field} {value!r}; use a whole number, 1 or more")
    return value


def load_models(home: Home, meta: dict[str, Any] | None = None) -> dict[str, ModelSpec]:
    """Every entry in models.md, resolved. `meta` is its front matter, where the caller has read it."""
    if meta is None:
        if not home.models.is_file():
            raise SetupError(f"{home.models} is missing. Run `ombro init`.")
        meta, _ = mdfile.read(home.models)
    raw = meta.get("models") or {}
    if not isinstance(raw, dict):
        raise SetupError(f"{home.models}: `models` must be a mapping of names")

    def resolve(name: str, seen: tuple[str, ...] = ()) -> ModelSpec:
        if name in seen:
            raise SetupError(f"{home.models}: model names point at each other in a loop: {' -> '.join(seen + (name,))}")
        if name not in raw:
            raise SetupError(f"{home.models}: no model named {name!r}")
        entry = raw[name]
        if isinstance(entry, str):
            target = resolve(entry, seen + (name,))
            return ModelSpec(**{**asdict(target), "name": name})
        if not isinstance(entry, dict):
            raise SetupError(f"{home.models}: model {name!r} must be a mapping or another model's name")
        api = str(entry.get("api", "openai"))
        if api not in ("openai", "anthropic", "chatgpt", "fake"):
            raise SetupError(
                f"{home.models}: model {name!r} has unknown api {api!r} (use openai, anthropic, chatgpt or fake)"
            )
        if api == "anthropic" and not entry.get("endpoint"):
            entry = {**entry, "endpoint": "https://api.anthropic.com/v1"}
        if api == "openai" and not entry.get("endpoint"):
            raise SetupError(f"{home.models}: model {name!r} has no endpoint")
        if api == "fake" and not entry.get("script"):
            raise SetupError(f"{home.models}: fake model {name!r} has no script")
        effort = entry.get("reasoning_effort")
        if effort is False:  # YAML reads `none`-like words such as off and no as false
            effort = "off"
        if effort is not None and not (isinstance(effort, str) and effort.isalpha() and len(effort) <= 20):
            raise SetupError(
                f"{home.models}: model {name!r} has reasoning_effort {effort!r}; use one word the "
                "provider accepts, e.g. none, low, high"
            )
        from ombro.thinking import LABELS, level_of

        thinking = entry.get("thinking")
        if thinking is not None and level_of(thinking) is None:
            raise SetupError(
                f"{home.models}: model {name!r} has thinking {thinking!r}; use one of " + ", ".join(LABELS)
            )
        return ModelSpec(
            name=name,
            api=api,
            model=str(entry.get("model") or name),
            endpoint=entry.get("endpoint"),
            key=entry.get("key") or None,
            script=entry.get("script"),
            max_output_tokens=int(entry["max_output_tokens"]) if entry.get("max_output_tokens") else None,
            reasoning_effort=effort.lower() if effort else None,
            max_concurrent=_positive_int(entry.get("max_concurrent"), name, "max_concurrent", home),
            thinking=level_of(thinking) if thinking is not None else None,
        )

    return {name: resolve(name) for name in raw}


# ---------------------------------------------------------------------------
# Preferences


THEMES = ("auto", "light", "dark")


@dataclass
class Preferences:
    name: str = ""
    web_mode: str = "permissive"  # how much Ombro does in the browser by itself (WEB_MODES)
    allowed_sites: list[str] = field(default_factory=list)  # sites where it types and fills forms freely
    # Sites signed in to in Ombro's own browser profile (ombro.signedin): {"site", "added", "used"}.
    signed_in_sites: list[dict[str, str]] = field(default_factory=list)
    theme: str = "auto"
    default_crew: str = DEFAULT_CREW
    editor: str = ""
    instructions: str = ""
    outward: Any = None
    background_feed: bool = True  # jobs' progress lines in the conversation
    notifications: bool = True  # system notifications (banners): a job ended, an approval, an alert
    proactivity: str = "attentive"  # how much Ombro looks ahead and tells you by itself (PROACTIVITY)
    quiet_hours: str = "22:00-07:30"  # alerts wait until it ends; "" for none (DEFAULT_QUIET_HOURS)
    digest_at: str = "07:30"  # the morning digest's time (ombro.digest); "" for none
    open_handover: bool = True  # the desktop app opens its side panel on a job's handover when it's delivered
    thinking: str = ""  # how much models think (ombro.thinking.LEVELS); empty: ombro.thinking.DEFAULT


# Proactivity: how much Ombro keeps an eye on things and tells you by itself.
# off: no watches run and no alert is pushed (the Hub still holds what jobs raise);
# attentive: alerts that can't wait are banners and chat-app messages; looks two days ahead;
# keen: today's alerts are banners too; looks a week ahead and does more by itself.
PROACTIVITY = ("off", "attentive", "keen")
DEFAULT_QUIET_HOURS = "22:00-07:30"


def parse_quiet_hours(text: str) -> tuple[int, int] | None | bool:
    """ "22:00-07:30" as (start, end) minutes after midnight; "" as None (no quiet hours); False if
    it can't be read."""
    import re

    t = " ".join(str(text or "").split())
    if not t or t.lower() in ("none", "off"):
        return None
    m = re.fullmatch(r"(\d{1,2}):(\d{2})\s*(?:-|–|to)\s*(\d{1,2}):(\d{2})", t)
    if not m:
        return False
    h1, m1, h2, m2 = (int(g) for g in m.groups())
    if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59 or (h1, m1) == (h2, m2):
        return False
    return h1 * 60 + m1, h2 * 60 + m2


def set_proactivity(home: Home, level: str) -> str:
    level = (level or "").strip().lower()
    if level not in PROACTIVITY:
        raise SetupError(f"Choose one of: {', '.join(PROACTIVITY)}.")
    set_preference(home, "proactivity", level)
    return level


def set_digest_at(home: Home, text: str) -> str:
    """The morning digest's time, like 07:30, or empty for none."""
    import re

    t = str(text or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
    if t and (not m or int(m.group(1)) > 23 or int(m.group(2)) > 59):
        raise SetupError('The digest\'s time is like "07:30", or empty for none.')
    set_preference(home, "digest_at", t)
    return t


def set_quiet_hours(home: Home, text: str) -> str:
    found = parse_quiet_hours(text)
    if found is False:
        raise SetupError('Quiet hours are a start and an end, like "22:00-07:30", or empty for none.')
    value = "" if found is None else str(text).strip()
    set_preference(home, "quiet_hours", value)
    return value


# How much Ombro does in the browser by itself (ombro.browser.WebRules), for the whole web:
# cautious: reads, clicks ordinary buttons and types a little; forms with the user's details and
#   anything that commits them wait for approval (Ombro's rules before 0.7.0);
# permissive: on the user's allowed sites it also types at length and fills in forms; the final press
#   that posts, sends, pays or books is the user's (in chat Ombro asks, then presses it);
# unrestricted: it does whatever the job needs, the final press and card or password fields included.
WEB_MODES = ("cautious", "permissive", "unrestricted")
DEFAULT_WEB_MODE = "permissive"


def allowed_sites(value: Any) -> list[str]:
    """The allowed sites as kept: each a site (example.co.uk), from an address or a name, in order, once."""
    from ombro.carry import site_of

    items = value if isinstance(value, list) else str(value or "").splitlines()
    out: list[str] = []
    for item in items:
        text = str(item or "").strip()
        if not text or text.startswith("#"):
            continue
        site = site_of(text if "//" in text else "https://" + text.lstrip("/"))
        if site and "." in site and site not in out:
            out.append(site)
    return out


def set_preference(home: Home, key: str, value: Any) -> None:
    """Change one setting in preferences/config.md, keeping the rest and its notes. The read, change
    and write happen under a lock, so the terminal and the desktop app changing different settings
    at once both keep their change."""
    import fcntl

    from ombro.home import PREFERENCES_BODY

    path = home.preferences_config
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.parent / ".config.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            meta, body = mdfile.read(path) if path.is_file() else ({}, PREFERENCES_BODY)
            meta[key] = value
            mdfile.write(path, meta, body)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def load_preferences(home: Home) -> Preferences:
    prefs = Preferences()
    if home.preferences_config.is_file():
        meta, _ = mdfile.read(home.preferences_config)
        prefs.name = " ".join(str(meta.get("name") or "").split())[:60]
        theme = str(meta.get("theme") or "auto").strip().lower()
        prefs.theme = theme if theme in THEMES else "auto"
        prefs.default_crew = str(meta.get("default_crew") or DEFAULT_CREW)
        prefs.editor = str(meta.get("editor") or "")
        prefs.outward = meta.get("outward")
        prefs.background_feed = meta.get("background_feed") is not False
        prefs.notifications = meta.get("notifications") is not False
        level = str(meta.get("proactivity") or "attentive").strip().lower()
        prefs.proactivity = level if level in PROACTIVITY else "attentive"
        quiet = str(meta.get("quiet_hours", DEFAULT_QUIET_HOURS) or "")
        prefs.quiet_hours = quiet if parse_quiet_hours(quiet) is not False else DEFAULT_QUIET_HOURS
        at = str(meta.get("digest_at", "07:30") or "").strip()
        prefs.digest_at = at if (not at or re.fullmatch(r"\d{1,2}:\d{2}", at)) else "07:30"
        prefs.open_handover = meta.get("open_handover") is not False
        mode = str(meta.get("web_mode") or DEFAULT_WEB_MODE).strip().lower()
        prefs.web_mode = mode if mode in WEB_MODES else DEFAULT_WEB_MODE
        prefs.allowed_sites = allowed_sites(meta.get("allowed_sites"))
        prefs.signed_in_sites = [
            {
                "site": str(r["site"]),
                "added": str(r.get("added") or ""),
                "used": str(r.get("used") or ""),
                "browser": str(r.get("browser") or ""),
            }
            for r in (meta.get("signed_in_sites") or [])
            if isinstance(r, dict) and r.get("site")
        ]
        from ombro.thinking import level_of

        prefs.thinking = level_of(meta.get("thinking")) or ""
    if home.instructions.is_file():
        _, body = mdfile.read(home.instructions)
        prefs.instructions = mdfile.prompt_text(body)
    return prefs


def set_instructions(home: Home, text: str) -> None:
    """Write the profile, preferences/instructions.md: who you are and how you like to work, as
    the person typed it. Its guidance comment is kept; front matter, if any, too."""
    from ombro.home import INSTRUCTIONS_BODY

    path = home.instructions
    meta, body = mdfile.read(path) if path.is_file() else ({}, INSTRUCTIONS_BODY)
    mdfile.write(path, meta, mdfile.with_comments(body, text))


def set_thinking(home: Home, level: str) -> str:
    """The thinking preference: how much every model thinks, unless models.md gives a model its own."""
    from ombro.thinking import LABELS, level_of

    found = level_of(level)
    if not found:
        raise SetupError("Choose one of: " + ", ".join(LABELS) + ".")
    set_preference(home, "thinking", found)
    return found


def set_outward(home: Home, preset: str) -> None:
    """The approval mode: which outward actions wait for your yes. Per-tool choices are kept."""
    from ombro.outward import PRESETS

    preset = (preset or "").strip().lower()
    if preset not in PRESETS:
        raise SetupError(f"Choose one of: {', '.join(PRESETS)}.")
    current = load_preferences(home).outward
    set_preference(home, "outward", {**current, "preset": preset} if isinstance(current, dict) else preset)


def set_allowance(home, level: str) -> list[str]:
    """Set the allowance level in limits.md for the whole home. Values set by hand
    for what the level decides are removed, so the level applies; returns them."""
    from ombro import mdfile

    level = (level or "").strip().lower()
    level = RETIRED_ALLOWANCES.get(level, level)
    if level not in ALLOWANCES:
        raise SetupError(f"Choose one of: {', '.join(ALLOWANCES)}.")
    meta, body = mdfile.read(home.limits)
    dropped = [k for k in (*LEVEL_KEYS, *RETIRED_LIMITS, *RENAMED_LIMITS) if k in meta]
    for k in dropped:
        del meta[k]
    meta = {"allowance": level, **{k: v for k, v in meta.items() if k != "allowance"}}
    mdfile.write(home.limits, meta, body)
    return dropped


def allowance_table() -> list[str]:
    """One line per level: what each job, chat and interview may use."""
    out = []
    for name, v in ALLOWANCES.items():
        out.append(
            f"{name}: jobs {format_tokens(v['max_tokens'])}, chats {format_tokens(v['chat_max_tokens'])}, "
            f"interviews {format_tokens(v['interview_max_tokens'])} tokens"
        )
    return out
