"""Tips: a few things worth knowing about Ombro, each told once, as an idea in the Hub.

TIPS is the whole series, in order. Each has its time (how long after the clock started it may
come), its button, and a check for homes that need no telling: a tip about sharing a folder is
skipped when one is shared. The clock starts when a home first runs a version with tips in it, not
when the home was made, so people who already use Ombro get the series too. Each version's tips have
a clock of their own; whatever is left WINDOW after it started is dropped.

They cost nothing and interrupt nobody: no model is called, and their urgency is `whenever`, which
sends no notification (ombro.reach). Real ideas come first: `raise_due` runs after the idea pass
(ombro.initiative), and raises a tip only once the day's pass has had its turn and no idea came that
day. Tips are no part of the limits on ideas. One at a time: none while the last is unread, and at
least GAP after it, so a machine that was off doesn't get several at once.

"Not this kind" on a tip ends them all, and isn't kept in lead/not-interested.md, which would put
Ombro off real ideas. Proactivity Off stops them.

What has been shown is kept with the watches' state, in tips.json, as the Hub's files are tidied away.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from ombro import hub, mdfile
from ombro.home import Home

SOURCE = "tips"  # what a tip's item in the Hub says raised it
GAP = timedelta(days=2)  # between one tip and the next
WINDOW = timedelta(days=14)  # after the clock started, what's left is dropped
USED_FOR = timedelta(days=1)  # a home with a chat or job older than this was in use before its clock started


@dataclass(frozen=True)
class Tip:
    key: str
    since: str  # the version it came in
    after: timedelta  # how long after the clock started
    title: str
    body: str
    button: str
    known: Callable[[Home], bool]  # no need to tell this home
    page: str = ""  # the page its button opens ("settings/folders"); "" for a chat about changing settings
    who: str = "all"  # all | new | existing: which homes it is for


def _changed_by_asking(home: Home) -> bool:
    return bool(_read(home).get("asked"))


def _shares_a_folder(home: Home) -> bool:
    from ombro import folders

    return bool(folders.load(home)[0])


def _has_a_tool(home: Home) -> bool:
    from ombro.settings import load_tool_settings

    t = load_tool_settings(home)
    return bool(t.servers or t.apis or t.composio)


def _has_a_sign_in(home: Home) -> bool:
    from ombro import signedin

    return bool(signedin.sites(home))


def _has_a_skill(home: Home) -> bool:
    from ombro import skills

    return bool(skills.library(home))


TIPS: list[Tip] = [
    Tip(
        key="settings",
        since="0.12.0",
        after=timedelta(hours=3),
        title="You can just ask me to change my settings",
        body="Say “be more proactive” or “pause the Monday report” in a chat and I'll do it. I check with you "
        "first on the bigger ones.",
        button="Change a setting",
        known=_changed_by_asking,
    ),
    Tip(
        key="folder",
        since="0.12.0",
        after=timedelta(days=2),
        title="Share a folder with me",
        body="I can read your files where they are, and save work back there if you allow it.",
        button="Share a folder",
        known=_shares_a_folder,
        page="settings/folders",
    ),
    Tip(
        key="tools",
        since="0.12.0",
        after=timedelta(days=4),
        title="Connect the tools you use",
        body="Connect Notion, Gmail, Google Sheets and others, and I can work in them for you.",
        button="Connect a tool",
        known=_has_a_tool,
        page="settings/tools",
    ),
    Tip(
        key="sign-in",
        since="0.12.0",
        after=timedelta(days=6),
        title="I can use sites you're signed in to",
        body="Sign in to a site once in my own browser, and jobs whose brief names it can work there as you.",
        button="Sign in to a site",
        known=_has_a_sign_in,
        page="settings/browser",
    ),
    Tip(
        key="skills",
        since="0.12.0",
        after=timedelta(days=8),
        title="Teach me how you like things done",
        body="A skill is a way of doing something, written down so I do it the same way each time. I can write one "
        "from how you like things done, or you can add one that's ready made.",
        button="See skills",
        known=_has_a_skill,
        page="settings/skills",
    ),
]


# -- state ------------------------------------------------------------------------------------


def _path(home: Home) -> Path:
    from ombro.watches import state_dir

    return state_dir(home) / "tips.json"


def _read(home: Home) -> dict[str, Any]:
    """{"clocks": {version: {"began", "new"}}, "shown": {tip: when}, "skipped": [tip], "stopped", "asked"}"""
    try:
        data = json.loads(_path(home).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _change(home: Home, change: Callable[[dict[str, Any]], None]) -> None:
    """Ticks, chats and the app each write a part of it, so under the Hub's lock."""
    with hub._lock(home):
        state = _read(home)
        change(state)
        path = _path(home)
        path.parent.mkdir(parents=True, exist_ok=True)
        mdfile.write_atomic(path, json.dumps(state))


def begin(home: Home, now: datetime) -> None:
    """Start the clock for any version's tips this home hasn't met, whatever its proactivity."""
    clocks = _read(home).get("clocks") or {}
    missing = {t.since for t in TIPS} - set(clocks)
    if not missing:
        return
    clock = {"began": now.isoformat(), "new": not _in_use(home, now)}
    _change(home, lambda s: s.update(clocks={**{v: clock for v in missing}, **(s.get("clocks") or {})}))


def _in_use(home: Home, now: datetime) -> bool:
    """Whether this home was in use before now, by its oldest chat or job."""
    from ombro import jobs

    chats = home.chats_dir.glob("*.md") if home.chats_dir.is_dir() else []
    for path, field in [
        *((p, "started_at") for p in chats),
        *((d / "job.md", "created_at") for d in jobs.all_jobs(home)),
    ]:
        try:
            made = hub.parse_time(mdfile.read(path)[0].get(field))
        except (OSError, mdfile.FrontMatterError):
            continue
        if made is not None and now - made > USED_FOR:
            return True
    return False


def asked_for_a_change(home: Home) -> None:
    """The user changed a setting by asking in a chat: they need no tip about it."""
    if not _changed_by_asking(home):
        _change(home, lambda s: s.update(asked=datetime.now(timezone.utc).isoformat()))


def stop(home: Home) -> None:
    """Not this kind, said of a tip: no more of them."""
    _change(home, lambda s: s.update(stopped=True))


# -- raising ----------------------------------------------------------------------------------


def is_tip(item: hub.Item) -> bool:
    return item.meta.get("source") == SOURCE


def raise_due(home: Home, now: datetime) -> list[str]:
    """The next tip, if it's time for one. Lines for the tick's log. The caller sees to proactivity and
    that no real idea is to come first (ombro.initiative.run_due)."""
    from ombro.own_settings import ERRORS

    begin(home, now)
    state = _read(home)
    if state.get("stopped"):
        return []
    shown = state.get("shown") or {}
    last = max((t for v in shown.values() if (t := hub.parse_time(v))), default=None)
    if last is not None and now - last < GAP:
        return []
    if any(is_tip(it) and it.status == "new" for it in hub.items(home, now=now)):
        return []
    skipped = []
    due = None
    for tip in TIPS:
        if tip.key in shown or tip.key in (state.get("skipped") or []):
            continue
        clock = state["clocks"][tip.since]
        since = now - (hub.parse_time(clock["began"]) or now)
        if not tip.after <= since <= WINDOW or tip.who == ("existing" if clock["new"] else "new"):
            continue
        try:
            known = tip.known(home)
        except ERRORS:  # a settings file that can't be read: wait until it can
            break
        if not known:
            due = tip
            break
        skipped.append(tip.key)
    if due is not None:
        hub.raise_item(
            home,
            kind="idea",
            title=due.title,
            body=due.body,
            source=SOURCE,
            urgency="whenever",
            key=f"tip:{due.key}",
            now=now,
            extra={"action": "page" if due.page else "settings", "page": due.page, "button": due.button},
        )
    if due is None and not skipped:
        return []

    def keep(s: dict[str, Any]) -> None:
        s["skipped"] = [*(s.get("skipped") or []), *skipped]
        if due is not None:
            s["shown"] = {**(s.get("shown") or {}), due.key: now.isoformat()}

    _change(home, keep)
    return [f"tips: raised {due.key}"] if due is not None else []
