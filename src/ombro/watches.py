"""Watches: Ombro keeping an eye on things for you.

A watch is one file in <home>/watches/: what it looks at (its source), how often, how far ahead,
and its rule, in your words, in the body:

    ---
    source: calendar        # calendar (more to come: folder, web, upcoming)
    every: 15m
    look_ahead: 2d          # empty: from Proactivity (attentive 2 days, keen 7)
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
3. Act: alerts go to the Hub (ombro.hub), and reach you as Proactivity says (ombro.reach).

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

from ombro import hub, mdfile
from ombro.home import Home

SOURCES = ("calendar", "folder", "upcoming", "web")
FIELDS = (
    "source",
    "every",
    "look_ahead",
    "lead",
    "calendars",
    "folder",
    "rules_note",
    "sites",
    "catch_up",
    "enabled",
    "title",
)
DEFAULT_EVERY = {"calendar": 15 * 60, "folder": 30 * 60, "upcoming": 15 * 60, "web": 6 * 3600}
MIN_EVERY_WEB = 3600  # pages are read in the browser or by a service: never more than hourly
WEB_SITES_MAX = 5
WEB_READ_CHARS = 40_000  # of a page, read each look, and kept to compare with next time
WEB_FINDING_CHARS = 4_000  # of what changed, given to the judge
WEB_TIMEOUT = 90
MIN_EVERY = 5 * 60
LOOK_AHEAD = {"attentive": 2 * 86400, "keen": 7 * 86400}
DEFAULT_LEAD = {"meeting": 86400, "travel": 2 * 86400, "all_day": 86400, "deadline": 3 * 86400}
FOLDER_SUFFIXES = (".md", ".markdown", ".txt")
FOLDER_MAX_FILES = 5_000
FOLDER_MAX_BYTES = 1_000_000  # bigger files aren't read for dates
RULES_NOTE_CHARS = 3_000
OVERDUE_DAYS = 7  # an unticked task this far past its date is still worth a word, once
UPCOMING_RULE = (
    "These are things the person mentioned to Ombro. Tell them in good time about anything they may need to "
    "prepare for, travel to or not forget."
)
ALLOWANCE = {"off": 0, "attentive": 60_000, "keen": 200_000}  # watch tokens a day, look-ups included
LOOKUP_CAP = {"attentive": 30_000, "keen": 100_000}  # tokens for one look-up job
LOOKUPS_PER_DAY = {"attentive": 3, "keen": 10}
LOOKUP_SPEC = """\
A quick look-up Ombro started by itself, for the watch "{watch}". Nobody asked for this job: keep
it small.

What to find out: {question}

Why: {why}

Find it out with search and reading only. Change nothing and send nothing. Finish with the answer
in two or three plain sentences with the facts that matter (times, prices, places, links), written
to the person.
"""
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
    folder: str = ""  # source folder: a shared folder's name
    rules_note: str = ""  # source folder: a note in that folder whose words are added to the rule
    sites: list[str] = field(default_factory=list)  # source web: the pages it reads
    catch_up: bool = True
    enabled: bool = True
    rule: str = ""
    notes: str = ""  # a folder watch's rules note, read when there's something to judge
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
    w.folder = str(meta.get("folder") or "")
    w.rules_note = str(meta.get("rules_note") or "")
    sites = meta.get("sites") or []
    if not isinstance(sites, list) or not all(isinstance(x, str) and re.match(r"^https?://\S+$", x) for x in sites):
        problems.append("sites is a list of web addresses (https://…)")
    else:
        w.sites = list(sites)
    if w.source == "web":
        if not w.sites:
            problems.append("a web watch names the pages it reads (sites: [https://…])")
        elif len(w.sites) > WEB_SITES_MAX:
            problems.append(f"a web watch reads at most {WEB_SITES_MAX} pages")
        if w.every < MIN_EVERY_WEB:
            problems.append("a web watch looks at most hourly (every: 1h or more)")
    if w.source == "folder" and not w.folder:
        problems.append("a folder watch names a shared folder (folder: notes)")
    if w.rules_note and (w.rules_note.startswith("/") or ".." in Path(w.rules_note).parts):
        problems.append("rules_note is a note inside the folder, like Ombro rules.md")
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


def all_watches(home: Home, builtin: bool = False) -> list[Watch]:
    """Every watch file; with builtin, also the `upcoming` watch Ombro keeps without one."""
    folder = watches_dir(home)
    found = [load(p) for p in sorted(folder.glob("*.md"))] if folder.is_dir() else []
    if builtin and not any(w.name == "upcoming" for w in found):
        found.append(upcoming_watch(home))
    return found


def upcoming_watch(home: Home) -> Watch:
    """Ombro's own: it looks ahead at lead/upcoming.md. A watches/upcoming.md file replaces it."""
    return Watch(
        name="upcoming",
        path=watches_dir(home) / "upcoming.md",
        source="upcoming",
        title="What you've mentioned",
        every=DEFAULT_EVERY["upcoming"],
        rule=UPCOMING_RULE,
    )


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
    folder: str = "",
    rules_note: str = "",
    sites: list[str] | None = None,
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
    if folder:
        meta["folder"] = folder
    if rules_note:
        meta["rules_note"] = rules_note
    if sites:
        meta["sites"] = [str(x).strip() for x in sites]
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


def _asks(w: Watch) -> tuple:
    """What it looks at and for: when this changes, what it has judged was for something else."""
    return (w.source, w.rule, w.calendars, w.folder, w.sites)


def change(
    home: Home,
    name: str,
    *,
    source: str,
    rule: str = "",
    calendars: list[str] | None = None,
    folder: str = "",
    sites: list[str] | None = None,
) -> Path:
    """A watch edited: what it looks at and its rule. The rest of its file stays as it is (how often
    too, unless it now looks at another kind of thing). Checked before it's kept. Raises WatchError."""
    old = find(home, name)
    if source not in SOURCES:
        raise WatchError(f"A watch looks at one of: {', '.join(SOURCES)}.")
    try:
        meta, body = mdfile.read(old.path)
    except (OSError, mdfile.FrontMatterError) as e:
        raise WatchError(f"The watch can't be read: {e}") from None
    sites = [str(x).strip() for x in sites or []]
    if old.title == title_for(old.source, old.sites, old.folder) or (old.title and source != old.source):
        meta["title"] = title_for(source, sites, folder)  # named after what it looks at
    if source != old.source:
        for k in ("every", "look_ahead", "lead", "rules_note"):
            meta.pop(k, None)
    meta["source"] = source
    for k, v in (("calendars", list(calendars or [])), ("folder", folder), ("sites", sites)):
        if v:
            meta[k] = v
        else:
            meta.pop(k, None)
    rule = " ".join(str(rule or "").split()) or WATCH_BODY
    if rule != " ".join(old.rule.split()):
        body = mdfile.with_comments(body, rule)
    draft = old.path.with_suffix(".tmp")  # not a .md: no tick takes it for a watch
    try:
        mdfile.write(draft, meta, body)
        new = load(draft)
        if new.error:
            raise WatchError(new.error)
        draft.replace(old.path)
    finally:
        draft.unlink(missing_ok=True)
    if _asks(new) != _asks(old):
        _look_afresh(home, old, new)
    return old.path


def _look_afresh(home: Home, old: Watch, new: Watch) -> None:
    """After an edit: what it let pass under the old rule is judged again under the new one, and
    somewhere new gets a first look. What it already told you about isn't told again."""
    state = read_state(home, old.name)
    if not state:
        return
    if new.source != old.source:
        write_state(home, old.name, {})
        return
    if new.rule != old.rule:
        told = {it.key for it in hub.items(home, include_closed=True)}
        judged = state.get("judged") or {}
        state["judged"] = {k: v for k, v in judged.items() if f"watch:{old.name}:{k}" in told}
        state.pop("pages", None)
    if new.calendars != old.calendars:  # or a calendar taken out would look like events cancelled
        for k in ("events", "until", "looked"):
            state.pop(k, None)
    if new.folder != old.folder:
        state.pop("files", None)
    if new.source != "calendar":  # these look hours apart: look at the next tick instead
        state.pop("looked", None)
    write_state(home, old.name, state)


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


def add_usage(home: Home, now: datetime, tokens: int, lookups: int = 0) -> None:
    try:
        data = json.loads(_usage_path(home).read_text())
    except (OSError, ValueError):
        data = {}
    day = now.astimezone().date().isoformat()
    data = {k: v for k, v in data.items() if k >= (now.astimezone().date() - timedelta(days=30)).isoformat()}
    data[day] = int(data.get(day, 0)) + int(tokens)
    if lookups:
        data[f"{day}:lookups"] = int(data.get(f"{day}:lookups", 0)) + lookups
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
    seen_until = hub.parse_time(state.get("until")) or end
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


def look(home: Home, w: Watch, now: datetime, look_ahead: float, state: dict[str, Any], **kw: Any):
    if w.source == "folder":
        return look_folder(home, w, now, look_ahead, state)
    if w.source == "upcoming":
        return look_upcoming(home, w, now, look_ahead, state)
    if w.source == "web":
        return look_web(home, w, now, state, read_page=kw.get("read_page"))
    return look_calendar(home, w, now, look_ahead, state, **{k: v for k, v in kw.items() if k != "read_page"})


def _due_findings(
    w: Watch, items: list[tuple[str, str, datetime, bool]], now: datetime, look_ahead: float, overdue: bool
) -> list[Finding]:
    """Dated things (key, text, when, timed): coming up within their warning time; with overdue, an
    unticked task whose day has passed (once, for a week)."""
    out = []
    for key, text, when, timed in items:
        lead = w.lead.get("meeting" if timed else "deadline", DEFAULT_LEAD["deadline"])
        day_end = when if timed else when + timedelta(days=1)
        if when - timedelta(seconds=min(lead, look_ahead)) <= now < day_end:
            when_words = _when(when) if timed else when.astimezone().strftime("%a %d %b")
            out.append(Finding(f"soon:{key}", "coming_up", f"Coming up: {text}, {when_words}", day_end, when))
        elif overdue and day_end <= now < day_end + timedelta(days=OVERDUE_DAYS):
            out.append(
                Finding(
                    f"overdue:{key}",
                    "overdue",
                    f"Not ticked off, was due {when.astimezone().strftime('%a %d %b')}: {text}",
                    day_end + timedelta(days=OVERDUE_DAYS),
                    when,
                )
            )
    return out


def look_upcoming(
    home: Home, w: Watch, now: datetime, look_ahead: float, state: dict[str, Any]
) -> tuple[list[Finding], list[str], dict[str, Any]]:
    """lead/upcoming.md: each dated thing as it comes within its warning time."""
    from ombro import upcoming

    found = [
        (f"upcoming:{i.key}", i.text + (f" ({i.source})" if i.source else ""), i.start, i.at is not None)
        for i in upcoming.items(home)
    ]
    return _due_findings(w, found, now, look_ahead, overdue=False), [], {**state, "looked": now.isoformat()}


# Dates in notes: Obsidian Tasks (📅 2026-12-20), Dataview (due:: 2026-12-20, [due:: …]), and
# plain (due 2026-12-20), @due(2026-12-20).
TASK = re.compile(r"^\s*[-*+] \[ \]\s+(.+)$")
TASK_DATE = re.compile(
    r"(?:📅|\[?due::|@due\(|\(due)\s*(\d{4}-\d{2}-\d{2})\]?\)?",
    re.IGNORECASE,
)
FRONT_DATES = ("due", "deadline")


def _dates_in(rel: str, text: str) -> list[tuple[str, str, str]]:
    """(key, what, YYYY-MM-DD) for each unticked task with a date, and the file's own due date."""
    out = []
    for ln in text.splitlines():
        m = TASK.match(ln)
        if not m:
            continue
        d = TASK_DATE.search(m.group(1))
        if not d:
            continue
        what = " ".join(TASK_DATE.sub("", m.group(1)).replace("[]", "").split()).strip(" -")
        out.append(
            (f"{rel}:{re.sub(r'[^a-z0-9]+', '-', what.lower())[:40]}:{d.group(1)}", f"{what} ({rel})", d.group(1))
        )
    try:
        meta, _ = mdfile.parse(text)
    except mdfile.FrontMatterError:
        meta = {}
    for k in FRONT_DATES:
        v = meta.get(k) if isinstance(meta, dict) else None
        if v:
            day = str(v)[:10]
            title = str(meta.get("title") or Path(rel).stem)
            out.append((f"{rel}:{k}:{day}", f"{title} ({rel}, {k})", day))
    return out


def look_folder(
    home: Home, w: Watch, now: datetime, look_ahead: float, state: dict[str, Any]
) -> tuple[list[Finding], list[str], dict[str, Any]]:
    """A shared folder of notes: unticked tasks and notes with a due date, as they come due. Only
    files changed since the last look are read again; nothing is ever written there."""
    from ombro import folders

    grants, _ = folders.load(home)
    g = grants.get(w.folder)
    if g is None:
        return [], [f"{w.folder}: there's no shared folder of that name"], state
    root = folders.expand(g.path)
    if not root.is_dir():
        return [], [f"{w.folder}: the folder isn't there ({folders.display_path(root)})"], state
    seen: dict[str, Any] = state.get("files") or {}
    files: dict[str, Any] = {}
    count = 0
    for p in sorted(root.rglob("*")):
        rel_parts = p.relative_to(root).parts
        if any(part.startswith(".") for part in rel_parts) or p.suffix.lower() not in FOLDER_SUFFIXES:
            continue
        count += 1
        if count > FOLDER_MAX_FILES:
            break
        try:
            st = p.stat()
        except OSError:
            continue
        rel = "/".join(rel_parts)
        old = seen.get(rel)
        if old and old.get("mtime") == st.st_mtime and old.get("size") == st.st_size:
            files[rel] = old
            continue
        dates: list[tuple[str, str, str]] = []
        if st.st_size <= FOLDER_MAX_BYTES:
            try:
                dates = _dates_in(rel, p.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                pass
        files[rel] = {"mtime": st.st_mtime, "size": st.st_size, "dates": dates}
    items = []
    for f in files.values():
        for key, what, day in f.get("dates") or []:
            try:
                when = datetime.combine(datetime.fromisoformat(day).date(), datetime.min.time()).astimezone()
            except ValueError:
                continue
            items.append((f"{w.folder}:{key}", what, when, False))
    findings = _due_findings(w, items, now, look_ahead, overdue=True)
    return findings, [], {**state, "files": files, "looked": now.isoformat()}


# -- look: web pages ----------------------------------------------------------------------

SIGN_IN = re.compile(r"\b(sign|log) ?in\b|\bpassword\b|\bcontinue with (google|apple|email)\b", re.IGNORECASE)


def read_page(home: Home, url: str) -> str:
    """One page as text, the way jobs read pages: the person's chosen reader (the browser, with the
    sign-in of a site in Signed-in sites, or a reading service). Raises ProviderError."""
    from ombro import browser as browser_mod
    from ombro import native, signedin
    from ombro.carry import site_of
    from ombro.providers import ProviderError
    from ombro.settings import load_tool_settings

    settings = load_tool_settings(home)
    site = site_of(url)
    signed = [s for s in (r.get("site") for r in signedin.sites(home)) if s and site_of(f"https://{s}") == site]
    browser = browser_mod.Browser(
        settings.providers.get("browser"),
        profiles=browser_mod.profiles_dir(home),
        web=browser_mod.WebRules.of(home),
        home=home,
        signed_in=signed,
    )
    try:
        name = settings.provider_for("web.fetch")
        if name == "browser" and browser_mod.available(settings.providers.get("browser")) is None:
            raise ProviderError(
                "there's no browser to read it with: set one up in Settings › Browser use, or a reading service "
                "in Settings › Tools"
            )
        page = native.make_provider(name, home, settings, browser=browser).fetch(url, WEB_READ_CHARS, WEB_TIMEOUT)
    finally:
        try:
            browser.close()
        except Exception:  # noqa: BLE001 - closing a browser that never opened
            pass
    return str(page.get("content") or page.get("text") or "")


def _plain(text: str) -> list[str]:
    return [ln for ln in (" ".join(x.split()) for x in str(text).splitlines()) if ln]


def _added(before: list[str], after: list[str], cut: bool = False) -> str:
    """The lines that are new on the page (and, briefly, what went), for the judge; "" if none are.
    `cut`: the page is longer than what's read. Then what follows the last line both have isn't a change:
    something higher up grew or shrank, and the end of what's read moved."""
    import difflib

    diff = [ln for ln in difflib.ndiff(before, after) if ln[:2] in ("+ ", "- ", "  ")]
    if cut:
        last = max((n for n, ln in enumerate(diff) if ln.startswith("  ")), default=len(diff) - 1)
        diff = diff[: last + 1]
    plus = [ln[2:] for ln in diff if ln.startswith("+ ")]
    minus = [ln[2:] for ln in diff if ln.startswith("- ")]
    if not (plus or minus):
        return ""
    text = "New on the page:\n" + "\n".join(plus)
    if minus:
        text += "\n\nNo longer there:\n" + "\n".join(minus[:20])
    return text[:WEB_FINDING_CHARS]


def _looks_signed_out(text: str) -> bool:
    """A login wall rather than the page: short, and asking to sign in."""
    return len(text) < 3_000 and len(SIGN_IN.findall(text)) >= 2


def look_web(
    home: Home, w: Watch, now: datetime, state: dict[str, Any], read_page: Callable[[Home, str], str] | None = None
) -> tuple[list[Finding], list[str], dict[str, Any]]:
    """Each page read and compared with last time: nothing changed costs nothing. A page seen for the
    first time is given whole (up to WEB_FINDING_CHARS), so what already matches the rule is told."""
    import hashlib

    from ombro.carry import site_of

    read = read_page or globals()["read_page"]
    pages: dict[str, Any] = dict(state.get("pages") or {})
    findings: list[Finding] = []
    problems: list[str] = []
    for url in w.sites:
        site = site_of(url)
        try:
            text = read(home, url)
        except Exception as e:  # noqa: BLE001 - a page that can't be read is said plainly, then tried again
            problems.append(f"{site}: couldn't be read: {str(e)[:200]}")
            continue
        if _looks_signed_out(text):
            _ask_sign_in(home, w, site, now)
            problems.append(f"{site}: asked to sign in")
            continue
        lines = _plain(text)
        digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
        old = pages.get(url) or {}
        cut = len(text) >= WEB_READ_CHARS
        if old.get("hash") == digest:
            continue
        key = f"page:{site}:{digest[:16]}"
        if old.get("lines") is None:
            # With the rule: after an edit, the same page may have something else to tell.
            key += ":" + hashlib.sha256(w.rule.encode()).hexdigest()[:8]
            body = f"First look at {url}:\n" + "\n".join(lines)[:WEB_FINDING_CHARS]
        else:
            change = _added(old["lines"], lines, cut or bool(old.get("cut")))
            body = f"{url} has changed. {change}" if change else ""
        if body:
            findings.append(Finding(key, "changed", body, now + timedelta(days=1), now))
        pages[url] = {"hash": digest, "lines": lines, "cut": cut, "at": now.isoformat()}
    return findings, problems, {**state, "pages": pages, "looked": now.isoformat()}


def _ask_sign_in(home: Home, w: Watch, site: str, now: datetime) -> None:
    """A watched page wants a sign-in: said once in the Hub, with Sign in for the app to offer."""
    hub.raise_item(
        home,
        title=f"{site} wants you to sign in",
        body=f"The watch {w.title or w.name} couldn't read it. Sign in once (Settings › Browser use, Signed-in "
        "sites) and it reads it as you from then on.",
        urgency="today",
        source=f"watch:{w.name}",
        key=f"watch:{w.name}:sign-in:{site}",
        expires=now + timedelta(days=7),
        now=now,
        extra={"action": "sign_in", "site": site},
    )


def rules_note_text(home: Home, w: Watch) -> str:
    """The words of the folder's rules note, if it has one."""
    if not (w.source == "folder" and w.rules_note):
        return ""
    from ombro import folders

    grants, _ = folders.load(home)
    g = grants.get(w.folder)
    if g is None:
        return ""
    root = folders.expand(g.path)
    p = (root / w.rules_note).resolve()
    if not str(p).startswith(str(root.resolve())) or not p.is_file():
        return ""
    try:
        return p.read_text(encoding="utf-8", errors="replace")[:RULES_NOTE_CHARS].strip()
    except OSError:
        return ""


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
                            "action": {
                                "type": "string",
                                "enum": ["ignore", "alert", "lookup"],
                                "description": "lookup: tell them, after finding something out first (give "
                                "`question`), when the answer makes the alert useful: the trains for a meeting "
                                "elsewhere, opening hours, a price. Sparingly.",
                            },
                            "question": {"type": "string", "description": "For lookup: what to find out."},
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
        "matters most. When finding something out first would make the note useful (how to get to a meeting "
        "somewhere else, opening hours, a price), use lookup with the question: you'll look it up before "
        "telling them. Write titles and bodies plainly, as a note from you, in British English, with no "
        "greeting. Call `decide` once."
    )
    user = (
        f"Now: {_when(now)} ({now.astimezone().tzname()}).\n\n"
        f"Their rule for the watch {w.title or w.name}:\n{w.rule or WATCH_BODY}\n\n"
        + (f"Their rules note in the folder says:\n{w.notes}\n\n" if w.notes else "")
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
    lookups: list[str] = field(default_factory=list)  # look-up jobs started
    tokens: int = 0
    problems: list[str] = field(default_factory=list)
    skipped: str = ""


def due(w: Watch, state: dict[str, Any], now: datetime) -> bool:
    last = hub.parse_time(state.get("looked"))
    return last is None or (now - last).total_seconds() >= w.every - 30


def check(
    home: Home,
    w: Watch,
    now: datetime | None = None,
    *,
    client_factory: Callable | None = None,
    composio_read: Callable | None = None,
    read_page: Callable | None = None,
    starter: Callable | None = None,
) -> Checked:
    """One look, judge and act for one watch."""
    from ombro.settings import load_preferences

    now = now or datetime.now(timezone.utc)
    out = Checked(w.name)
    prefs = load_preferences(home)
    state = read_state(home, w.name)
    last = hub.parse_time(state.get("looked"))
    slept = last is not None and (now - last).total_seconds() > SLEPT * w.every
    look_ahead = w.look_ahead or LOOK_AHEAD.get(prefs.proactivity, LOOK_AHEAD["attentive"])
    kw: dict[str, Any] = {"composio_read": composio_read} if composio_read else {}
    if read_page:
        kw["read_page"] = read_page
    findings, problems, new_state = look(home, w, now, look_ahead, state, **kw)
    out.problems = problems
    judged: dict[str, str] = {k: v for k, v in (state.get("judged") or {}).items() if (hub.parse_time(v) or now) > now}
    if slept and not w.catch_up:
        findings = []  # back from sleep and not catching up: start afresh from here
    fresh = [f for f in findings if f.key not in judged and f.expires > now]
    out.findings = len(fresh)
    if fresh and w.source == "folder":
        w.notes = rules_note_text(home, w)
    if fresh:
        allowance = ALLOWANCE.get(prefs.proactivity, ALLOWANCE["attentive"])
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
                add_usage(home, now, used)
                by_key = {str(d.get("key")): d for d in decisions}
                for f in batch:
                    d = by_key.get(f.key)
                    judged[f.key] = f.expires.astimezone(timezone.utc).isoformat()
                    out.judged += 1
                    if not d or d.get("action") not in ("alert", "lookup"):
                        continue
                    alert = {
                        "title": str(d.get("title") or f.text)[:160],
                        "body": str(d.get("body") or ""),
                        "source": f"watch:{w.name}",
                        "urgency": str(d.get("urgency")) if d.get("urgency") in hub.URGENCIES else "today",
                        "key": f"watch:{w.name}:{f.key}",
                        "expires": f.expires.astimezone(timezone.utc).isoformat(),
                    }
                    if d.get("action") == "lookup" and str(d.get("question") or "").strip():
                        job = start_lookup(home, w, str(d["question"]), f.text, alert, now, starter=starter)
                        if job:
                            out.lookups.append(job)
                            continue  # the alert is raised with its answer when the look-up ends
                    item, new = hub.raise_item(home, kind="heads-up", now=now, **alert)
                    if new:
                        out.raised.append(item.ref)
    if w.path.is_file() and _asks(load(w.path)) != _asks(w):
        return out  # edited while it looked: the next look is the new watch's
    new_state["judged"] = judged
    write_state(home, w.name, new_state)
    return out


# For Ombro, wherever it might suggest or offer one: the whole of what a watch can look at.
CAN_SEE = (
    "a watch can look only at their calendars, at up to five web pages, or at the due dates of tasks and notes in "
    "a folder they've shared. It can't see Ombro's own jobs, schedules or handovers, nor other changes to files"
)


def title_for(source: str, sites: list[str], folder: str) -> str:
    """What a watch is called when nobody named it: what it looks at."""
    if source == "web" and sites:
        hosts = (re.sub(r"^https?://(www\.)?", "", s).split("/", 1)[0] for s in sites)
        return ", ".join(dict.fromkeys(hosts))[:60]
    if source == "folder" and folder:
        return f"The {folder} folder"
    return source.capitalize()


def free_name(home: Home, title: str) -> str:
    """A watch's file name from its title: unused, lower-case with -."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:36] or "watch"
    name, n = base, 2
    while (watches_dir(home) / f"{name}.md").exists():
        name, n = f"{base}-{n}", n + 1
    return name


DRAFT_TOOL = {
    "type": "function",
    "function": {
        "name": "draft_watch",
        "description": "What kind of thing the person wants kept an eye on.",
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["web", "calendar", "folder", "dated", "search", "other"],
                    "description": "web: a page or a few to watch for a change (give sites); calendar: their "
                    "calendar; folder: a folder of their notes or files; dated: one dated thing to remind them of "
                    "(give when); search: finding things across many sites, like a job search; other: anything else.",
                },
                "title": {"type": "string", "description": "A few words naming it."},
                "rule": {"type": "string", "description": "What to tell them about, in their words."},
                "sites": {"type": "array", "items": {"type": "string"}, "description": "For web: https:// pages."},
                "when": {"type": "string", "description": "For dated: YYYY-MM-DD, or YYYY-MM-DD HH:MM."},
            },
            "required": ["kind", "title", "rule"],
        },
    },
}


def draft(home: Home, said: str, client_factory: Callable | None = None) -> dict[str, Any] | None:
    """One small model call: what kind of watch these words ask for. None if it couldn't be worked out."""
    from ombro.client import make_client
    from ombro.settings import load_models

    try:
        models = load_models(home)
        spec = models.get("cheap") or models["default"]
        client = (client_factory or (lambda s: make_client(s, home)))(spec)
        today = datetime.now().astimezone()
        reply = client.complete(
            [
                {
                    "role": "system",
                    "content": "Someone setting up Ombro, their assistant, says what they'd like kept an eye on. "
                    f"Call draft_watch once. Today is {today.strftime('%A %d %B %Y')}. Only give sites they named "
                    "or that are certain to be right (a named shop's own address).",
                },
                {"role": "user", "content": said[:2000]},
            ],
            tools=[DRAFT_TOOL],
            max_output_tokens=600,
            timeout=60,
        )
    except Exception:  # noqa: BLE001 - no draft: the step says so and goes on
        return None
    for tc in reply.tool_calls:
        if tc.name == "draft_watch" and isinstance(tc.arguments, dict):
            return tc.arguments
    return None


def lookups_today(home: Home, now: datetime) -> int:
    try:
        data = json.loads(_usage_path(home).read_text())
    except (OSError, ValueError):
        return 0
    return int(data.get(f"{now.astimezone().date().isoformat()}:lookups", 0))


def start_lookup(
    home: Home,
    w: Watch,
    question: str,
    why: str,
    alert: dict[str, Any],
    now: datetime,
    *,
    starter: Callable | None = None,
) -> str | None:
    """Start a small read-only job to find something out; its answer becomes the alert's body when it
    ends (Engine._lookup_step). None when Proactivity, today's look-ups or tokens don't allow one."""
    from ombro import jobs
    from ombro.settings import SetupError, load_limits, load_preferences, load_tool_settings

    level = load_preferences(home).proactivity
    cap = LOOKUP_CAP.get(level)
    if not cap or lookups_today(home, now) >= LOOKUPS_PER_DAY.get(level, 0):
        return None
    if used_today(home, now) + cap > ALLOWANCE.get(level, 0):
        return None
    try:
        tools = load_tool_settings(home)
        limits = load_limits(home, {"max_tokens": cap}, tools)
        crews = jobs.spec_crews(home, {})
        job_dir = jobs.create_job(
            home,
            crews,
            {"title": f"Look-up: {question[:60]}"},
            LOOKUP_SPEC.format(watch=w.title or w.name, question=question.strip(), why=why.strip()),
            limits,
            source=f"look-up for the watch {w.name}",
            tools=tools.to_dict(),
            # Read-only whatever the approval mode: anything that would change or send waits.
            outward={"preset": "manual", "source": "look-up", "allow": [], "stage": []},
            extra={"lookup": alert},
        )
    except (SetupError, OSError, mdfile.FrontMatterError):
        return None
    add_usage(home, now, 0, lookups=1)
    try:
        (starter or jobs.start_detached)(home, job_dir)
    except Exception:  # noqa: BLE001 - it couldn't start: the alert goes out without an answer
        hub.raise_item(home, kind="heads-up", now=now, **alert)
        return None
    return job_dir.name


def finish_lookup(home: Home, job_dir: Path, status: str, summary: str, tokens: int) -> None:
    """A look-up has ended: its alert goes to the Hub with the answer, and the job counts as seen
    (the alert is how the person hears of it). Its tokens count against the watches' allowance."""
    from ombro import jobs
    from ombro.journal import utc_now

    meta, _ = jobs.read_job(job_dir)
    alert = meta.get("lookup")
    if not isinstance(alert, dict):
        return
    now = datetime.now(timezone.utc)
    body = str(alert.get("body") or "")
    if status == "completed" and summary.strip():
        body = (body + "\n\n" if body else "") + summary.strip()
    hub.raise_item(
        home,
        title=str(alert.get("title") or "Something from a watch"),
        body=body,
        kind="heads-up",
        source=str(alert.get("source") or "watches"),
        urgency=str(alert.get("urgency") or "today"),
        key=str(alert.get("key") or ""),
        expires=alert.get("expires"),
        job_id=job_dir.name,
        now=now,
    )
    add_usage(home, now, tokens)
    jobs.update_job(job_dir, seen_at=utc_now())


def _say_used_up(home: Home, now: datetime) -> None:
    day = now.astimezone().date().isoformat()
    hub.raise_item(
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
    starter: Callable | None = None,
) -> list[str]:
    """Every enabled watch that's due: one check each. Lines for the tick's log."""
    from ombro import tips
    from ombro.settings import load_preferences

    now = now or datetime.now(timezone.utc)
    tips.begin(home, now)
    if load_preferences(home).proactivity == "off":
        return []
    lines = []
    for w in all_watches(home, builtin=True):
        if not w.enabled or w.error:
            continue
        if not due(w, read_state(home, w.name), now):
            continue
        try:
            c = check(home, w, now, client_factory=client_factory, composio_read=composio_read, starter=starter)
        except Exception as e:  # noqa: BLE001 - one watch never stops the others
            lines.append(f"watch {w.name}: failed: {type(e).__name__}: {str(e)[:200]}")
            continue
        bits = [f"{c.findings} new finding{'s' if c.findings != 1 else ''}"]
        if c.raised:
            bits.append(f"raised {len(c.raised)}")
        if c.lookups:
            bits.append(f"started {len(c.lookups)} look-up{'s' if len(c.lookups) != 1 else ''}")
        if c.tokens:
            bits.append(f"{c.tokens:,} tokens")
        if c.skipped:
            bits.append(c.skipped)
        bits += c.problems
        lines.append(f"watch {w.name}: " + "; ".join(bits))
    from ombro import digest, initiative

    try:
        lines.extend(
            initiative.run_due(home, now, client_factory=client_factory)
        )  # before the digest, which tells them
    except Exception as e:  # noqa: BLE001 - ideas never stop the digest
        lines.append(f"ideas: failed: {type(e).__name__}: {str(e)[:200]}")
    try:
        if digest.raise_if_due(home, now):
            lines.append("digest: raised")
    except OSError as e:
        lines.append(f"digest: {e}")
    return lines
