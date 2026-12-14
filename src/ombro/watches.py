"""Watches: Ombro keeping an eye on things for you.

A watch is one file in <home>/watches/: what it looks at (its source), how often, how far ahead,
and its rule, in your words, in the body:

    ---
    source: calendar        # calendar (more to come: folder, web, upcoming)
    every: 15m
    look_ahead: 2d          # empty: from Proactivity (normal 2 days, keen 7)
    lead: {meeting: 1d, travel: 2d}
    calendars: [google]     # ICS links by name (secrets/calendars.env), or composio:googlecalendar
    catch_up: true          # after the machine was asleep, look at what came due meanwhile
    enabled: true
    ---
    Tell me about clashes, anything with prep I haven't done, and travel to book.

Watches belong to Ombro, not to a crew. Each check has three steps, run by `ombro tick`:

1. Look, with no model: read the source and compare with the last look (watches/state/). What
   changed, and what came within its warning time, are findings. Nothing found: done, free.
2. Judge, only when there are findings: the cheap model reads them with the rule and what you've
   said you're not interested in, and says for each: ignore, or alert (how urgent, in its words).
3. Act: alerts go to the Inbox (ombro.inbox), and reach you as Proactivity says (ombro.reach).

Findings trigger by window, not by edge: an event inside its warning time that hasn't been
judged yet counts, so what came due while the machine was asleep is still caught; what is over
is dropped. Each finding is judged once (its key is kept until the event is over).

Tokens: judging counts against a daily allowance for watches (ALLOWANCE by Proactivity). Once
it's used, watches keep looking (that's free) but stop judging, and say so once.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from ombro import inbox, mdfile
from ombro.home import Home

SOURCES = ("calendar",)
FIELDS = ("source", "every", "look_ahead", "lead", "calendars", "catch_up", "enabled", "title")
DEFAULT_EVERY = {"calendar": 15 * 60}
MIN_EVERY = 5 * 60
LOOK_AHEAD = {"normal": 2 * 86400, "keen": 7 * 86400}
DEFAULT_LEAD = {"meeting": 86400, "travel": 2 * 86400, "all_day": 86400}
ALLOWANCE = {"off": 0, "normal": 60_000, "keen": 200_000}  # watch tokens a day
SLEPT = 3  # a gap of this many intervals since the last look means the machine was asleep or off
JUDGE_MAX_OUTPUT = 2_000
JUDGE_TIMEOUT = 90
FINDINGS_PER_CALL = 25

WATCH_BODY = "Tell me about anything that needs me."


class WatchError(ValueError):
    """Shown to the user as it is."""


@dataclass
class Watch:
    name: str
    path: Path
    source: str = "calendar"
    title: str = ""
    every: float = 15 * 60
    look_ahead: float | None = None
    lead: dict[str, float] = field(default_factory=lambda: dict(DEFAULT_LEAD))
    calendars: list[str] = field(default_factory=list)
    catch_up: bool = True
    enabled: bool = True
    rule: str = ""
    error: str | None = None


@dataclass
class Finding:
    key: str  # judged once
    kind: str  # coming_up, clash, moved, cancelled, added
    text: str  # what it is, in plain words, for the judge
    expires: datetime  # after this it no longer matters
    when: datetime | None = None


# -- files ------------------------------------------------------------------------------------


def watches_dir(home: Home) -> Path:
    return home.root / "watches"


def state_dir(home: Home) -> Path:
    return watches_dir(home) / "state"


def _duration(value: Any, what: str) -> float:
    from ombro.settings import SetupError, parse_duration

    try:
        return parse_duration(value)
    except SetupError as e:
        raise WatchError(f"{what}: {e}") from None


def load(path: Path) -> Watch:
    w = Watch(name=path.stem, path=path)
    try:
        meta, body = mdfile.read(path)
    except (OSError, mdfile.FrontMatterError) as e:
        w.error = f"can't be read: {e}"
        return w
    problems = []
    unknown = sorted(set(meta) - set(FIELDS))
    if unknown:
        problems.append(f"unknown field(s): {', '.join(unknown)}")
    w.source = str(meta.get("source") or "calendar")
    if w.source not in SOURCES:
        problems.append(f"source is one of: {', '.join(SOURCES)}")
    w.title = str(meta.get("title") or "")
    try:
        w.every = _duration(meta.get("every") or DEFAULT_EVERY.get(w.source, 900), "every")
        if w.every < MIN_EVERY:
            problems.append("every is at least 5m")
        if meta.get("look_ahead"):
            w.look_ahead = _duration(meta["look_ahead"], "look_ahead")
        lead = meta.get("lead")
        if lead is not None:
            if not isinstance(lead, dict):
                problems.append("lead maps kinds (meeting, travel, all_day) to how early, like 1d")
            else:
                w.lead = {**DEFAULT_LEAD, **{str(k): _duration(v, f"lead {k}") for k, v in lead.items()}}
    except WatchError as e:
        problems.append(str(e))
    cals = meta.get("calendars") or []
    if not isinstance(cals, list) or not all(isinstance(c, str) for c in cals):
        problems.append("calendars is a list of calendar names")
    else:
        w.calendars = list(cals)
    for k in ("catch_up", "enabled"):
        v = meta.get(k, True)
        if not isinstance(v, bool):
            problems.append(f"{k} must be true or false")
        else:
            setattr(w, k, v)
    w.rule = mdfile.prompt_text(body).strip() if body else ""
    if problems:
        w.error = "; ".join(problems)
    return w


def all_watches(home: Home) -> list[Watch]:
    folder = watches_dir(home)
    if not folder.is_dir():
        return []
    return [load(p) for p in sorted(folder.glob("*.md"))]


def find(home: Home, name: str) -> Watch:
    if not re.match(r"^[a-z0-9][a-z0-9_-]{0,39}$", str(name or "")):
        raise WatchError(f"No watch called {name!r}.")
    path = watches_dir(home) / f"{name}.md"
    if not path.is_file():
        raise WatchError(f"No watch called {name!r}.")
    return load(path)


def write(
    home: Home,
    name: str,
    *,
    source: str = "calendar",
    rule: str = "",
    every: str | None = None,
    look_ahead: str | None = None,
    calendars: list[str] | None = None,
    title: str = "",
    enabled: bool = True,
    catch_up: bool = True,
    replace: bool = False,
) -> Path:
    """A new watch, checked. Raises WatchError."""
    name = str(name or "").strip().lower()
    if not re.match(r"^[a-z0-9][a-z0-9_-]{0,39}$", name):
        raise WatchError("A watch's name uses lower-case letters, digits, - and _.")
    if source not in SOURCES:
        raise WatchError(f"A watch looks at one of: {', '.join(SOURCES)}.")
    path = watches_dir(home) / f"{name}.md"
    if path.exists() and not replace:
        raise WatchError(f"There's already a watch called {name}.")
    meta: dict[str, Any] = {"source": source}
    if title:
        meta["title"] = title
    if every:
        meta["every"] = every
    if look_ahead:
        meta["look_ahead"] = look_ahead
    if calendars:
        meta["calendars"] = list(calendars)
    if not catch_up:
        meta["catch_up"] = False
    meta["enabled"] = enabled
    body = " ".join(str(rule or "").split()) or WATCH_BODY
    mdfile.write(path, meta, body + "\n")
    w = load(path)
    if w.error:
        path.unlink()
        raise WatchError(w.error)
    return path


def set_enabled(home: Home, name: str, enabled: bool) -> None:
    w = find(home, name)
    meta, body = mdfile.read(w.path)
    meta["enabled"] = enabled
    mdfile.write(w.path, meta, body)


def remove(home: Home, name: str) -> Path:
    """Move a watch to removed/ (its state goes)."""
    w = find(home, name)
    to = home.removed_dir / "watches" / w.path.name
    to.parent.mkdir(parents=True, exist_ok=True)
    w.path.replace(to)
    for p in state_dir(home).glob(f"{name}.*"):
        try:
            p.unlink()
        except OSError:
            pass
    return to


# -- state ------------------------------------------------------------------------------------


def _state_path(home: Home, name: str) -> Path:
    return state_dir(home) / f"{name}.json"


def read_state(home: Home, name: str) -> dict[str, Any]:
    try:
        return json.loads(_state_path(home, name).read_text())
    except (OSError, ValueError):
        return {}


def write_state(home: Home, name: str, state: dict[str, Any]) -> None:
    path = _state_path(home, name)
    path.parent.mkdir(parents=True, exist_ok=True)
    mdfile.write_atomic(path, json.dumps(state, ensure_ascii=False))


def _usage_path(home: Home) -> Path:
    return state_dir(home) / "usage.json"


def used_today(home: Home, now: datetime) -> int:
    try:
        data = json.loads(_usage_path(home).read_text())
    except (OSError, ValueError):
        return 0
    return int(data.get(now.astimezone().date().isoformat(), 0))


def _add_usage(home: Home, now: datetime, tokens: int) -> None:
    try:
        data = json.loads(_usage_path(home).read_text())
    except (OSError, ValueError):
        data = {}
    day = now.astimezone().date().isoformat()
    data = {k: v for k, v in data.items() if k >= (now.astimezone().date() - timedelta(days=30)).isoformat()}
    data[day] = int(data.get(day, 0)) + int(tokens)
    _usage_path(home).parent.mkdir(parents=True, exist_ok=True)
    mdfile.write_atomic(_usage_path(home), json.dumps(data))


# -- look: calendars --------------------------------------------------------------------------


def _when(t: datetime) -> str:
    local = t.astimezone()
    return local.strftime("%a %d %b %H:%M").replace(" 0", " ")


def _kind_of(e: Any) -> str:
    if e.all_day:
        return "all_day"
    where = e.where.lower()
    if where and not re.search(r"https?://|zoom|teams|meet\.|online|call|phone", where):
        return "travel"
    return "meeting"


def look_calendar(
    home: Home, w: Watch, now: datetime, look_ahead: float, state: dict[str, Any], **kw: Any
) -> tuple[list[Finding], list[str], dict[str, Any]]:
    """What changed in the calendars since the last look, and what came within its warning time."""
    from ombro import calendars

    end = now + timedelta(seconds=look_ahead)
    found, problems = calendars.events(home, w.calendars, now - timedelta(hours=1), end, state_dir(home), **kw)
    events = [e for e in found if e.end > now]
    before = {k: calendars.Event.from_dict(v) for k, v in (state.get("events") or {}).items()}
    # A calendar that couldn't be read this time: its events aren't gone, they're unknown. Kept as
    # they were, and never reported removed.
    failed = {p.split(":", 1)[0] for p in problems}
    kept = {k: b for k, b in before.items() if b.calendar in failed and b.end > now}
    first = not state.get("looked")
    # How far the last look saw: an event beyond that isn't new, it has only come into view.
    seen_until = inbox.parse_time(state.get("until")) or end
    findings: list[Finding] = []
    current = {e.id: e for e in events}
    uid = lambda key: key.rsplit("@", 1)[0]  # noqa: E731 - the event, whichever occurrence

    for e in events:
        if e.cancelled:
            if e.id in before and not before[e.id].cancelled:
                findings.append(Finding(f"cancelled:{e.id}", "cancelled", f"Cancelled: {_line(e)}", e.end, e.start))
            continue
        lead = w.lead.get(_kind_of(e), DEFAULT_LEAD["meeting"])
        soon = e.start - timedelta(seconds=lead) <= now < e.start
        old = before.get(e.id)
        new = not first and old is None and e.start < seen_until
        if soon:
            what = "New, coming up" if new else "Coming up"
            findings.append(
                Finding(f"soon:{e.id}", "coming_up", f"{what} ({_kind_of(e)}): {_line(e)}", e.start, e.start)
            )
        if first:
            continue
        moved_from = next(
            (b for k, b in before.items() if k != e.id and uid(k) == uid(e.id) and k not in current),
            None,
        )
        if old is None and moved_from is not None:
            findings.append(
                Finding(
                    f"moved:{e.id}",
                    "moved",
                    f"Moved: {e.title}, from {_when(moved_from.start)} to {_when(e.start)}"
                    + (f", at {e.where}" if e.where else ""),
                    e.end,
                    e.start,
                )
            )
        elif new and not soon:
            findings.append(Finding(f"added:{e.id}", "added", f"New: {_line(e)}", e.end, e.start))
    if not first:
        for k, b in before.items():
            gone = k not in current and b.end > now and b.start < seen_until and b.calendar not in failed
            if gone and not any(uid(c) == uid(k) for c in current):
                findings.append(Finding(f"cancelled:{k}", "cancelled", f"Removed: {_line(b)}", b.end, b.start))

    busy = [e for e in events if e.busy and not e.all_day and not e.cancelled]
    for i, a in enumerate(busy):
        for b in busy[i + 1 :]:
            if b.start >= a.end:
                break
            if a.start < b.end and b.start < a.end:
                findings.append(
                    Finding(
                        f"clash:{a.id}:{b.id}",
                        "clash",
                        f"Clash: {_line(a)} overlaps {_line(b)}",
                        min(a.end, b.end),
                        max(a.start, b.start),
                    )
                )
    new_state = {
        **state,
        "events": {**{k: b.to_dict() for k, b in kept.items()}, **{e.id: e.to_dict() for e in events}},
        "looked": now.isoformat(),
        "until": end.isoformat(),
    }
    return findings, problems, new_state


def _line(e: Any) -> str:
    when = e.start.astimezone().strftime("%a %d %b") if e.all_day else _when(e.start)
    return f"{e.title}, {when}" + (f", at {e.where}" if e.where else "")


# -- judge ------------------------------------------------------------------------------------

JUDGE_TOOL = {
    "type": "function",
    "function": {
        "name": "decide",
        "description": "Say, for each finding, whether to tell the person.",
        "parameters": {
            "type": "object",
            "properties": {
                "decisions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "key": {"type": "string", "description": "The finding's key, as given."},
                            "action": {"type": "string", "enum": ["ignore", "alert"]},
                            "urgency": {
                                "type": "string",
                                "enum": ["now", "today", "whenever"],
                                "description": "now: it needs them within hours, or today's plans changed. "
                                "today: worth knowing today. whenever: no rush.",
                            },
                            "title": {"type": "string", "description": "One line, under 80 characters."},
                            "body": {"type": "string", "description": "One or two short sentences, if needed."},
                        },
                        "required": ["key", "action"],
                    },
                }
            },
            "required": ["decisions"],
        },
    },
}


def judge_prompt(w: Watch, findings: list[Finding], name: str, not_interested: str, now: datetime) -> list[dict]:
    rows = "\n".join(f"- key {f.key}: {f.text}" for f in findings)
    system = (
        f"You are Ombro, keeping an eye on things for {name or 'the person you work for'}. A watch has noticed "
        "the findings below. Decide, for each, whether it's worth telling them: alert only when it's useful, "
        "something they'd want to know or act on; ignore the routine. Their rule for this watch is what "
        "matters most. Write titles and bodies plainly, as a note from you, in British English, with no "
        "greeting. Call `decide` once."
    )
    user = (
        f"Now: {_when(now)} ({now.astimezone().tzname()}).\n\n"
        f"Their rule for the watch {w.title or w.name}:\n{w.rule or WATCH_BODY}\n\n"
        + (f"Things they've said they're not interested in:\n{not_interested}\n\n" if not_interested else "")
        + f"Findings:\n{rows}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def judge(
    home: Home, w: Watch, findings: list[Finding], now: datetime, client_factory: Callable | None
) -> tuple[list[dict[str, Any]], int]:
    """The cheap model's decisions, and the tokens it used. Raises on a model error."""
    from ombro import followups
    from ombro.client import make_client
    from ombro.settings import load_models, load_preferences

    models = load_models(home)
    spec = models.get("cheap") or models["default"]
    client = (client_factory or (lambda s: make_client(s, home)))(spec)
    messages = judge_prompt(w, findings, load_preferences(home).name, followups.declined_text(home), now)
    reply = client.complete(messages, tools=[JUDGE_TOOL], max_output_tokens=JUDGE_MAX_OUTPUT, timeout=JUDGE_TIMEOUT)
    used = int(reply.usage.input_tokens) + int(reply.usage.output_tokens)
    out: list[dict[str, Any]] = []
    for tc in reply.tool_calls:
        if tc.name == "decide" and isinstance(tc.arguments, dict):
            out += [d for d in tc.arguments.get("decisions") or [] if isinstance(d, dict)]
    return out, used


# -- the whole check ----------------------------------------------------------------------


@dataclass
class Checked:
    name: str
    findings: int = 0
    judged: int = 0
    raised: list[str] = field(default_factory=list)
    tokens: int = 0
    problems: list[str] = field(default_factory=list)
    skipped: str = ""


def due(w: Watch, state: dict[str, Any], now: datetime) -> bool:
    last = inbox.parse_time(state.get("looked"))
    return last is None or (now - last).total_seconds() >= w.every - 30


def check(
    home: Home,
    w: Watch,
    now: datetime | None = None,
    *,
    client_factory: Callable | None = None,
    composio_read: Callable | None = None,
) -> Checked:
    """One look, judge and act for one watch."""
    from ombro.settings import load_preferences

    now = now or datetime.now(timezone.utc)
    out = Checked(w.name)
    prefs = load_preferences(home)
    state = read_state(home, w.name)
    last = inbox.parse_time(state.get("looked"))
    slept = last is not None and (now - last).total_seconds() > SLEPT * w.every
    look_ahead = w.look_ahead or LOOK_AHEAD.get(prefs.proactivity, LOOK_AHEAD["normal"])
    kw = {"composio_read": composio_read} if composio_read else {}
    findings, problems, new_state = look_calendar(home, w, now, look_ahead, state, **kw)
    out.problems = problems
    judged: dict[str, str] = {
        k: v for k, v in (state.get("judged") or {}).items() if (inbox.parse_time(v) or now) > now
    }
    if slept and not w.catch_up:
        findings = []  # back from sleep and not catching up: start afresh from here
    fresh = [f for f in findings if f.key not in judged and f.expires > now]
    out.findings = len(fresh)
    if fresh:
        allowance = ALLOWANCE.get(prefs.proactivity, ALLOWANCE["normal"])
        if used_today(home, now) >= allowance:
            out.skipped = "the watches' tokens for today are used up"
            _say_used_up(home, now)
        else:
            for batch in (fresh[i : i + FINDINGS_PER_CALL] for i in range(0, len(fresh), FINDINGS_PER_CALL)):
                try:
                    decisions, used = judge(home, w, batch, now, client_factory)
                except Exception as e:  # noqa: BLE001 - a model problem: try again next look
                    out.problems.append(f"couldn't judge: {type(e).__name__}: {str(e)[:200]}")
                    break
                out.tokens += used
                _add_usage(home, now, used)
                by_key = {str(d.get("key")): d for d in decisions}
                for f in batch:
                    d = by_key.get(f.key)
                    judged[f.key] = f.expires.astimezone(timezone.utc).isoformat()
                    out.judged += 1
                    if not d or d.get("action") != "alert":
                        continue
                    item, new = inbox.raise_item(
                        home,
                        title=str(d.get("title") or f.text)[:160],
                        body=str(d.get("body") or ""),
                        kind="heads-up",
                        source=f"watch:{w.name}",
                        urgency=str(d.get("urgency") or "today") if d.get("urgency") in inbox.URGENCIES else "today",
                        key=f"watch:{w.name}:{f.key}",
                        expires=f.expires,
                        now=now,
                    )
                    if new:
                        out.raised.append(item.ref)
    new_state["judged"] = judged
    write_state(home, w.name, new_state)
    return out


def _say_used_up(home: Home, now: datetime) -> None:
    day = now.astimezone().date().isoformat()
    inbox.raise_item(
        home,
        title="Watches paused their judging for today",
        body="They've used today's tokens for watches, so they're still looking but won't tell you more until "
        "tomorrow. Keen gives them more (Settings › Watching).",
        urgency="whenever",
        source="watches",
        key=f"watches:allowance:{day}",
        expires=(now.astimezone() + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0),
        now=now,
    )


def run_due(
    home: Home,
    now: datetime | None = None,
    *,
    client_factory: Callable | None = None,
    composio_read: Callable | None = None,
) -> list[str]:
    """Every enabled watch that's due: one check each. Lines for the tick's log."""
    from ombro.settings import load_preferences

    now = now or datetime.now(timezone.utc)
    if load_preferences(home).proactivity == "off":
        return []
    lines = []
    for w in all_watches(home):
        if not w.enabled or w.error:
            continue
        if not due(w, read_state(home, w.name), now):
            continue
        try:
            c = check(home, w, now, client_factory=client_factory, composio_read=composio_read)
        except Exception as e:  # noqa: BLE001 - one watch never stops the others
            lines.append(f"watch {w.name}: failed: {type(e).__name__}: {str(e)[:200]}")
            continue
        bits = [f"{c.findings} new finding{'s' if c.findings != 1 else ''}"]
        if c.raised:
            bits.append(f"raised {len(c.raised)}")
        if c.tokens:
            bits.append(f"{c.tokens:,} tokens")
        if c.skipped:
            bits.append(c.skipped)
        bits += c.problems
        lines.append(f"watch {w.name}: " + "; ".join(bits))
    return lines
