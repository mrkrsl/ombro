"""The Hub: everything that wants your attention, in one place.

Four kinds of item:
- needs-you: approvals, read from each job's outbox (ombro.outbox). Decided there, as ever.
- done: finished jobs whose report you haven't opened yet (jobs' `seen_at`).
- heads-up: alerts, from watches and from schedules that report only what's new.
- idea: things Ombro suggests you might want done.

Approvals and finished jobs are not copied: the Hub reads them where they live. Alerts and
ideas are files of their own in <home>/hub/, one Markdown file each:

    ---
    kind: heads-up            # heads-up | idea
    title: Thursday's 10:00 now clashes with the dentist
    source: watch:calendar    # who raised it
    urgency: now              # now | today | whenever
    key: calendar:evt123:clash   # one item per key, ever
    raised: 2026-12-14T09:30:00Z
    expires: 2026-12-18T10:00:00Z   # optional: gone from view after this
    status: new               # new | seen | done | snoozed | dismissed | expired
    snoozed_until: ...        # with status snoozed
    job_id: ...               # optional: a job it is about, or the look-up that answered it
    action: sign_in           # optional: what the app offers besides Done (with site: …); an idea's
                              # is what it becomes: brief, schedule, watch or calendar; a tip's is
                              # settings (a chat about changing one) or page (with page: … to open),
                              # and button: … is what its button says
    task: ...                 # an idea: what would be done, as a brief starts from it
    ---
    The body, in Ombro's words.

A key is raised once. Raising it again while the item is still open updates it (a meeting that
moved again); once it is closed (done, dismissed, expired) it stays closed, so a watch never
raises the same thing twice. Closed files are tidied away after TIDY_DAYS.
"""

from __future__ import annotations

import json
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from ombro import mdfile
from ombro.home import Home

KINDS = ("needs-you", "done", "heads-up", "idea")
FILE_KINDS = ("heads-up", "idea")
URGENCIES = ("now", "today", "whenever")
OPEN = ("new", "seen", "snoozed")
CLOSED = ("done", "dismissed", "expired")
STATUSES = OPEN + CLOSED
TIDY_DAYS = 30  # how long a closed alert stays under Completed; a starred one stays
KIND_LABELS = {"needs-you": "Approval", "done": "Job", "heads-up": "Alert", "idea": "Idea"}
PREVIEW_CHARS = 240
TITLE_CHARS = 160
BODY_CHARS = 4000


class HubError(ValueError):
    """Shown to the user as it is."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: Any) -> datetime | None:
    """An ISO time as written in an item; naive times are taken as UTC. None if empty or bad."""
    if isinstance(value, datetime):
        t = value
    elif isinstance(value, str) and value.strip():
        try:
            t = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


@dataclass
class Item:
    """An alert or an idea: one file in the hub folder."""

    path: Path
    meta: dict[str, Any]
    body: str

    @property
    def ref(self) -> str:
        return self.path.stem

    @property
    def kind(self) -> str:
        k = str(self.meta.get("kind") or "heads-up")
        return k if k in FILE_KINDS else "heads-up"

    @property
    def status(self) -> str:
        s = str(self.meta.get("status") or "new")
        return s if s in STATUSES else "new"

    @property
    def key(self) -> str:
        return str(self.meta.get("key") or "")

    @property
    def title(self) -> str:
        return str(self.meta.get("title") or "")

    @property
    def urgency(self) -> str:
        u = str(self.meta.get("urgency") or "today")
        return u if u in URGENCIES else "today"

    def is_open(self, now: datetime | None = None) -> bool:
        """Showing in the Hub: not closed, not expired, and not snoozed for longer."""
        now = now or _now()
        if self.status in CLOSED:
            return False
        expires = parse_time(self.meta.get("expires"))
        if expires is not None and expires <= now:
            return False
        if self.status == "snoozed":
            until = parse_time(self.meta.get("snoozed_until"))
            return until is not None and until <= now
        return True

    def is_unread(self, now: datetime | None = None) -> bool:
        """Showing, and not opened yet: new, or back after its snooze."""
        return self.status in ("new", "snoozed") and self.is_open(now)


# -- the folder ---------------------------------------------------------------------


@contextmanager
def _lock(home: Home) -> Iterator[None]:
    """Watches, jobs, ticks and the app may all raise or change items at once."""
    folder = home.hub_dir
    folder.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:  # pragma: no cover - not POSIX
        yield
        return
    with open(folder / ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _load(path: Path) -> Item | None:
    try:
        meta, body = mdfile.read(path)
    except (OSError, mdfile.FrontMatterError):
        return None
    return Item(path, meta, body.strip())


def _all(home: Home) -> list[Item]:
    folder = home.hub_dir
    if not folder.is_dir():
        return []
    out = [it for p in sorted(folder.glob("*.md")) if (it := _load(p)) is not None]
    return out


def _save(item: Item) -> None:
    mdfile.write(item.path, item.meta, item.body + "\n" if item.body else "")


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:40].rstrip("-") or "item"


def _new_path(home: Home, title: str, now: datetime) -> Path:
    base = f"{now.astimezone(timezone.utc).strftime('%Y-%m-%d-%H%M')}-{_slug(title)}"
    path = home.hub_dir / f"{base}.md"
    n = 2
    while path.exists():
        path = home.hub_dir / f"{base}-{n}.md"
        n += 1
    return path


def _short(text: Any, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def items(home: Home, *, now: datetime | None = None, include_closed: bool = False) -> list[Item]:
    """Alerts and ideas, newest first; only the open ones unless asked."""
    now = now or _now()
    found = [it for it in _all(home) if include_closed or it.is_open(now)]
    return sorted(found, key=lambda it: str(it.meta.get("raised") or ""), reverse=True)


def find(home: Home, ref: str) -> Item:
    ref = str(ref or "").strip()
    if ref.startswith("i:"):
        ref = ref[2:]
    if not ref or "/" in ref or "\\" in ref or ref.startswith("."):
        raise HubError(f"No item {ref!r} in the Hub.")
    item = _load(home.hub_dir / f"{ref}.md")
    if item is None:
        raise HubError(f"No item {ref!r} in the Hub.")
    return item


def raise_item(
    home: Home,
    *,
    title: str,
    body: str = "",
    kind: str = "heads-up",
    source: str = "",
    urgency: str = "today",
    key: str = "",
    expires: datetime | str | None = None,
    job_id: str = "",
    now: datetime | None = None,
    extra: dict[str, Any] | None = None,
) -> tuple[Item, bool]:
    """Put an alert or idea in the Hub. Returns the item and whether it is new.

    With a key already used: an open item is brought up to date (and is new to you again if its
    title changed); a closed one is left closed and nothing is raised."""
    if kind not in FILE_KINDS:
        raise HubError(f"An item raised in the Hub is one of: {', '.join(FILE_KINDS)}.")
    if urgency not in URGENCIES:
        raise HubError(f"Urgency is one of: {', '.join(URGENCIES)}.")
    title = _short(title, TITLE_CHARS)
    if not title:
        raise HubError("An item needs a title.")
    body = str(body or "").strip()[:BODY_CHARS]
    now = now or _now()
    exp = parse_time(expires) if expires is not None else None
    with _lock(home):
        if key:
            for it in _all(home):
                if it.key != key:
                    continue
                if it.status in CLOSED:
                    return it, False
                changed = it.title != title
                it.meta.update({"title": title, "urgency": urgency, "updated": _stamp(now)})
                if exp is not None:
                    it.meta["expires"] = _stamp(exp)
                if job_id:
                    it.meta["job_id"] = job_id
                if changed and it.status == "seen":
                    it.meta["status"] = "new"
                it.body = body or it.body
                _save(it)
                return it, changed
        meta: dict[str, Any] = {
            "kind": kind,
            "title": title,
            "source": source,
            "urgency": urgency,
            "key": key,
            "raised": _stamp(now),
            "status": "new",
        }
        if exp is not None:
            meta["expires"] = _stamp(exp)
        if job_id:
            meta["job_id"] = job_id
        for k, v in (extra or {}).items():  # e.g. action: sign_in, site: … for the app to offer
            if k not in meta:
                meta[k] = v
        item = Item(_new_path(home, title, now), {k: v for k, v in meta.items() if v != ""}, body)
        _save(item)
        return item, True


def set_status(home: Home, ref: str, status: str, *, now: datetime | None = None) -> Item:
    """seen, done, dismissed (or new again)."""
    if status not in ("new", "seen", "done", "dismissed"):
        raise HubError("Status is one of: new, seen, done, dismissed.")
    now = now or _now()
    with _lock(home):
        item = find(home, ref)
        if status == "seen" and not item.is_unread(now):
            return item  # seen only moves on what's unread: it never reopens or closes anything, nor ends a snooze
        item.meta["status"] = status
        item.meta.pop("snoozed_until", None)
        item.meta[f"{status}_at"] = _stamp(now)
        _save(item)
        return item


def snooze(home: Home, ref: str, until: datetime, *, now: datetime | None = None) -> Item:
    now = now or _now()
    if until <= now:
        raise HubError("Snooze until a time that's still to come.")
    with _lock(home):
        item = find(home, ref)
        if item.status in CLOSED:
            raise HubError("That item is already closed.")
        item.meta["status"] = "snoozed"
        item.meta["snoozed_until"] = _stamp(until)
        _save(item)
        return item


def snooze_until(choice: str, now: datetime | None = None) -> datetime:
    """A snooze choice as a time: "1h", "3h", "tomorrow" (09:00 local), or an ISO time."""
    now = now or _now()
    c = str(choice or "").strip().lower()
    m = re.fullmatch(r"(\d+)\s*([mhd])", c)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return now + {"m": timedelta(minutes=n), "h": timedelta(hours=n), "d": timedelta(days=n)}[unit]
    if c == "tomorrow":
        local = now.astimezone()
        return (local + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    t = parse_time(choice)
    if t is None:
        raise HubError('Snooze for "1h", "3h", "tomorrow", or until a time.')
    return t


def not_this_kind(home: Home, ref: str, *, now: datetime | None = None) -> Item:
    """Dismiss it, and keep it in lead/not-interested.md so Ombro raises fewer like it. Said of a tip
    (ombro.tips) it ends the tips, and says nothing about ideas."""
    from ombro import followups, tips

    item = set_status(home, ref, "dismissed", now=now)
    if tips.is_tip(item):
        tips.stop(home)
        return item
    label = "Idea" if item.kind == "idea" else "Alert"
    followups.not_interested(home, item.title, (now or _now()).astimezone().date(), label=label)
    return item


def tidy(home: Home, *, now: datetime | None = None) -> int:
    """Mark expired items so, and delete closed ones older than TIDY_DAYS. Returns how many went."""
    now = now or _now()
    gone = 0
    starred = starred_refs(home)
    with _lock(home):
        for it in _all(home):
            expires = parse_time(it.meta.get("expires"))
            if it.status in OPEN and expires is not None and expires <= now:
                it.meta["status"] = "expired"
                it.meta["expired_at"] = _stamp(expires)
                _save(it)
            if it.status in CLOSED and f"i:{it.ref}" not in starred:
                closed = parse_time(it.meta.get(f"{it.status}_at") or it.meta.get("updated") or it.meta.get("raised"))
                if closed is not None and now - closed > timedelta(days=TIDY_DAYS):
                    try:
                        it.path.unlink()
                        gone += 1
                    except OSError:
                        pass
    return gone


# -- starred, and approvals taken off the list ------------------------------------------------


def _marks_path(home: Home) -> Path:
    return home.hub_dir / ".marks.json"


def _marks(home: Home) -> dict[str, list[str]]:
    try:
        data = json.loads(_marks_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    return {k: [str(r) for r in data.get(k) or []] for k in ("starred", "removed")}


def _mark(home: Home, which: str, ref: str, on: bool) -> None:
    with _lock(home):
        marks = _marks(home)
        marks[which] = [r for r in marks[which] if r != ref] + ([ref] if on else [])
        mdfile.write_atomic(_marks_path(home), json.dumps(marks))


def starred_refs(home: Home) -> set[str]:
    return set(_marks(home)["starred"])


# -- the whole Hub --------------------------------------------------------------------


def feed(home: Home, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Every open item of every kind, as rows: needs-you first, then the rest newest first.

    Each row has a `ref` saying where it lives: `a:<approval>`, `j:<job id>` or `i:<file>`."""
    from ombro import jobs, outbox

    now = now or _now()
    rows: list[dict[str, Any]] = []
    for a in outbox.waiting(home):
        rows.append(
            {
                "ref": f"a:{a.long_ref}",
                "kind": "needs-you",
                "title": a.summary(TITLE_CHARS),
                "body": str(a.meta.get("reason") or ""),
                "when": str(a.meta.get("staged_at") or ""),
                "urgency": "today",
                "status": "new",
                "source": f"job:{a.job_id}",
                "job_id": a.job_id,
                "approval": a.long_ref,
            }
        )
    for d in jobs.unseen_jobs(home):
        try:
            meta, _ = jobs.read_job(d)
        except (OSError, mdfile.FrontMatterError):
            continue
        rows.append(
            {
                "ref": f"j:{d.name}",
                "kind": "done",
                "title": _short(meta.get("brief") or jobs.job_name(d.name), TITLE_CHARS),
                "body": "",
                "when": str(meta.get("finished_at") or ""),
                "urgency": "whenever",
                "status": "new" if meta.get("status") == "completed" else str(meta.get("status") or "new"),
                "source": f"schedule:{meta['schedule']}" if meta.get("schedule") else "job",
                "job_id": d.name,
                "approval": "",
            }
        )
    for it in items(home, now=now):
        rows.append(
            {
                "ref": f"i:{it.ref}",
                "kind": it.kind,
                "title": it.title,
                "body": it.body,
                "when": str(it.meta.get("updated") or it.meta.get("raised") or ""),
                "urgency": it.urgency,
                "status": "new" if it.status == "snoozed" else it.status,
                "source": str(it.meta.get("source") or ""),
                "job_id": str(it.meta.get("job_id") or ""),
                "approval": "",
                **_offers(it),
            }
        )
    needs = [r for r in rows if r["kind"] == "needs-you"]
    rest = sorted((r for r in rows if r["kind"] != "needs-you"), key=lambda r: r["when"], reverse=True)
    return needs + rest


def _offers(it: Item) -> dict[str, str]:
    """What the app offers on an item besides Done, and what that needs."""
    if not it.meta.get("action"):
        return {}
    more = {k: str(it.meta[k]) for k in ("page", "button") if it.meta.get(k)}
    return {"action": str(it.meta["action"]), "site": str(it.meta.get("site") or ""), **more}


# The argument that shows best what an approval would send: its words before its subject.
_SAYS = ("body", "text", "message", "content", "description", "summary", "subject", "title")
_previews: dict[str, tuple[float, str]] = {}  # a handover's first words, by its path, while it's unchanged


def _first_words(text: Any) -> str:
    """The first line that says something, without its Markdown."""
    for line in str(text or "").splitlines():
        line = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", line)
        line = re.sub(r"^\s*(#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s*)+", "", line)
        line = re.sub(r"(\*\*|__|`)", "", line).strip()
        if re.search(r"\w", line):
            return _short(line, PREVIEW_CHARS)
    return ""


def _job_preview(job_dir: Path, meta: dict[str, Any]) -> str:
    """The start of the handover's summary; a job without one shows its brief."""
    from ombro.report import summary_of

    path = job_dir / "report.md"
    try:
        stamp = path.stat().st_mtime
        kept = _previews.get(str(path))
        if kept is None or kept[0] != stamp:
            kept = (stamp, _first_words(summary_of(path.read_text(encoding="utf-8", errors="replace"))))
            _previews[str(path)] = kept
        if kept[1]:
            return kept[1]
    except OSError:
        pass
    return _first_words(meta.get("brief"))


def _approval_preview(args: Any, reason: str) -> str:
    if isinstance(args, dict):
        for key in _SAYS:
            if isinstance(args.get(key), str) and (said := _first_words(args[key])):
                return said
    return _first_words(reason)


def page(home: Home, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """Everything the Hub lists, newest first: jobs, approvals, alerts and ideas, each `running`, `new` or
    `completed`, with whether it is starred.

    New is what hasn't been dealt with: a finished job whose handover nobody has opened, an approval
    still to decide, an alert not yet opened. Completed is the rest. Not listed: what was removed
    (cleared jobs, removed approvals, dismissed alerts) and alerts snoozed for later."""
    from ombro import jobs, outbox, views

    now = now or _now()
    marks = _marks(home)
    starred, removed = set(marks["starred"]), set(marks["removed"])
    rows: list[dict[str, Any]] = []

    def add(ref: str, **row: Any) -> None:
        base = {"preview": "", "body": "", "source": "", "job_id": "", "approval": "", "tool": ""}
        rows.append({**base, **row, "ref": ref, "starred": ref in starred})

    for d in jobs.all_jobs(home):
        try:
            j = views.job_row(d)
            meta, _ = jobs.read_job(d)
        except (OSError, mdfile.FrontMatterError):
            continue
        running = bool(j["active"])
        if not j.get("cleared_at"):
            add(
                f"j:{d.name}",
                type="job",
                state="running" if running else "new" if views.is_unseen(j) else "completed",
                title=j["name"],
                preview="" if running else _job_preview(d, meta),
                when=str((j["started_at"] if running else j["finished_at"]) or j["created_at"] or ""),
                status=str(j["status"] or ""),
                source=str(j["source"] or ""),
                job_id=d.name,
                removable=not running,
            )
        for a in outbox.actions(d):
            ref = f"a:{a.long_ref}"
            if ref in removed:
                continue
            waiting = a.status in outbox.WAITING
            add(
                ref,
                type="approval",
                state="new" if waiting else "completed",
                title=a.summary(TITLE_CHARS),
                preview=_approval_preview(a.arguments, str(a.meta.get("reason") or "")),
                when=str(a.meta.get("staged_at") or ""),
                status=a.status,
                source=f"job:{a.job_id}",
                job_id=a.job_id,
                approval=a.long_ref,
                tool=a.tool,
                removable=not waiting,  # one still to decide is declined, not hidden
            )
    for it in _all(home):
        if it.status == "dismissed" or (it.status == "snoozed" and not it.is_open(now) and not _expired(it, now)):
            continue
        fresh = it.is_unread(now)
        add(
            f"i:{it.ref}",
            type="idea" if it.kind == "idea" else "alert",
            state="new" if fresh else "completed",
            title=it.title,
            preview=_first_words(it.body),
            body=it.body,
            when=str(it.meta.get("updated") or it.meta.get("raised") or ""),
            status="new" if fresh else it.status,
            source=str(it.meta.get("source") or ""),
            job_id=str(it.meta.get("job_id") or ""),
            removable=True,
            **_offers(it),
        )
    return sorted(rows, key=lambda r: r["when"], reverse=True)


def _expired(it: Item, now: datetime) -> bool:
    expires = parse_time(it.meta.get("expires"))
    return expires is not None and expires <= now


def _remove(home: Home, ref: str, now: datetime) -> dict[str, Any]:
    """Take one item off the list. Nothing is deleted: a job's handover and files stay, as do an
    approval's record and what it did."""
    from ombro import jobs, outbox

    if ref.startswith("j:"):
        try:
            jobs.clear_job(jobs.find_job(home, ref[2:]))
        except jobs.StillRunning as e:
            raise HubError(str(e)) from None
    elif ref.startswith("a:"):
        if outbox.find(home, ref[2:]).status in outbox.WAITING:
            raise HubError("It still waits for you: approve or decline it.")
        _mark(home, "removed", ref, True)
    else:
        with _lock(home):
            item = find(home, ref)
            item.meta.update({"status": "dismissed", "dismissed_at": _stamp(now), "was": item.status})
            _save(item)
    _mark(home, "starred", ref, False)
    return {"ref": ref, "status": "removed"}


def counts(home: Home, *, now: datetime | None = None) -> dict[str, int]:
    """Open items by kind, and `new`: what you haven't seen yet (approvals and unread jobs count)."""
    now = now or _now()
    from ombro import jobs, outbox

    c = {k: 0 for k in KINDS}
    c["needs-you"] = len(outbox.waiting(home))
    c["done"] = len(jobs.unseen_jobs(home))
    fresh = 0
    for it in items(home, now=now):
        c[it.kind] += 1
        if it.status in ("new", "snoozed"):
            fresh += 1
    return {**c, "total": sum(c[k] for k in KINDS), "new": c["needs-you"] + c["done"] + fresh}


def act(home: Home, ref: str, action: str, *, until: str = "", now: datetime | None = None) -> dict[str, Any]:
    """Do one of an item's actions: star, unstar, remove and restore, for any item; seen, done, dismiss,
    not_this_kind, snooze.

    Approvals are decided on the approvals routes, not here. For a finished job, seen, done and
    dismiss all mark its report seen."""
    from ombro import jobs, outbox

    now = now or _now()
    ref = str(ref or "").strip()
    if not re.match(r"^[aji]:.", ref):
        ref = f"i:{ref}"
    if action in ("star", "unstar"):
        if ref.startswith("i:"):
            find(home, ref)
        elif ref.startswith("j:"):
            jobs.find_job(home, ref[2:])
        else:
            outbox.find(home, ref[2:])
        _mark(home, "starred", ref, action == "star")
        return {"ref": ref, "status": "starred" if action == "star" else "not starred"}
    if action == "remove":
        return _remove(home, ref, now)
    if action == "restore":  # back on the list, after Remove
        if ref.startswith("j:"):
            jobs.restore_job(jobs.find_job(home, ref[2:]))
        elif ref.startswith("a:"):
            _mark(home, "removed", ref, False)
        else:
            with _lock(home):
                item = find(home, ref)
                item.meta["status"] = item.meta.pop("was", "seen")
                _save(item)
        return {"ref": ref, "status": "restored"}
    if ref.startswith("a:"):
        raise HubError("Approve or decline it: approvals are decided on their own.")
    if ref.startswith("j:"):
        if action not in ("seen", "done", "dismiss"):
            raise HubError("A finished job can be marked seen.")
        job_dir = jobs.find_job(home, ref[2:])
        return {"ref": ref, "seen": jobs.mark_seen(job_dir)}
    if action == "snooze":
        item = snooze(home, ref, snooze_until(until or "1h", now), now=now)
    elif action == "not_this_kind":
        item = not_this_kind(home, ref, now=now)
    elif action in ("seen", "done"):
        item = set_status(home, ref, action, now=now)
    elif action == "dismiss":
        item = set_status(home, ref, "dismissed", now=now)
    else:
        raise HubError("The actions are: star, unstar, remove, restore, seen, done, dismiss, not_this_kind, snooze.")
    return {"ref": f"i:{item.ref}", "status": item.status}
