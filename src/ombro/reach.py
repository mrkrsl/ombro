"""Reach: how what lands in the Inbox gets to you, and when it stays quiet.

Two ways out:
- a banner: a system notification on the computer;
- the chat app (Telegram), when one is paired.

Who sends depends on what is running:
- `ombro serve` running (the desktop app open, or a server): serve publishes a `notice` on its hub;
  the app shows it as a banner and the chat-app bridge sends it on. Jobs ending and approvals
  already reach the app and the bridge as they happen, so serve sends notices for alerts only.
- nothing running (the app quit, a laptop with only the scheduler): each tick sends banners itself
  (`system_banner`) for alerts, finished jobs and new approvals. There is no chat app then: the
  bridge lives in serve, and catches up when it starts.

What an alert gets (`plan`):
- proactivity off: nothing pushed; it waits in the Inbox.
- urgency now: a banner and the chat app.
- urgency today: a banner on keen only.
- urgency whenever: nothing pushed (the morning digest gathers those).
- During quiet hours, pushes wait until they end, unless the alert would expire first.
- No more than BANNERS_PER_HOUR banners in an hour: past that, one "N more" banner an hour.

The ledger (<home>/inbox/.delivered.json) records what went where, so nothing is sent twice by
serve and tick, nor by two ticks. On first use it starts from now: nothing older is announced.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Iterator, Protocol

from ombro import inbox, mdfile
from ombro.home import Home

BANNERS_PER_HOUR = 4
ALIVE_SECONDS = 90  # serve says it is running at least this often
KEEP_DAYS = 14  # how long the ledger remembers what it sent
TITLE = "Ombro"


class Out(Protocol):
    def send(self, title: str, body: str, ref: str, *, banner: bool, chat: bool) -> set[str]:
        """Send what is asked; return the ways it went ("banner", "chat")."""
        ...


# -- is serve running? ------------------------------------------------------------------


def _alive_path(home: Home) -> Path:
    return home.scheduler_dir / "serve-alive.json"


def mark_alive(home: Home, now: datetime | None = None) -> None:
    """Serve says it is running (and so sends the notices itself)."""
    now = now or datetime.now(timezone.utc)
    path = _alive_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    mdfile.write_atomic(path, json.dumps({"pid": os.getpid(), "at": now.timestamp()}))


def mark_gone(home: Home) -> None:
    try:
        data = json.loads(_alive_path(home).read_text())
        if data.get("pid") == os.getpid():
            _alive_path(home).unlink()
    except (OSError, ValueError):
        pass


def serve_alive(home: Home, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    try:
        data = json.loads(_alive_path(home).read_text())
        pid, at = int(data["pid"]), float(data["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    if now.timestamp() - at > ALIVE_SECONDS:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


# -- quiet hours ----------------------------------------------------------------------


def quiet_until(quiet_hours: str, now: datetime) -> datetime | None:
    """If now is inside quiet hours, when they end (as an aware time); else None."""
    from ombro.settings import parse_quiet_hours

    span = parse_quiet_hours(quiet_hours)
    if not span:
        return None
    start, end = span
    local = now.astimezone()
    minute = local.hour * 60 + local.minute
    inside = start <= minute < end if start < end else (minute >= start or minute < end)
    if not inside:
        return None
    ends = local.replace(hour=end // 60, minute=end % 60, second=0, microsecond=0)
    if ends <= local:
        ends += timedelta(days=1)
    return ends


# -- what an alert gets ---------------------------------------------------------------------


@dataclass
class Plan:
    banner: bool = False
    chat: bool = False
    hold_until: datetime | None = None


def plan(item: inbox.Item, *, proactivity: str, banners: bool, quiet_hours: str, now: datetime) -> Plan:
    if proactivity == "off":
        return Plan()
    if item.meta.get("digest"):
        # The morning digest: to the chat app, and a banner only on keen.
        p = Plan(banner=banners and proactivity == "keen", chat=True)
    elif item.urgency == "now":
        p = Plan(banner=banners, chat=True)
    elif item.urgency == "today" and proactivity == "keen":
        p = Plan(banner=banners)
    else:
        return Plan()
    ends = quiet_until(quiet_hours, now)
    if ends is not None:
        expires = inbox.parse_time(item.meta.get("expires"))
        if expires is None or expires > ends:
            p.hold_until = ends
    return p


# -- the ledger -----------------------------------------------------------------------------


@dataclass
class Ledger:
    since: float
    banners: list[float] = field(default_factory=list)  # when each banner went, the last hour's
    sent: dict[str, dict[str, float]] = field(default_factory=dict)  # ref: {"banner": t, "chat": t}
    folded: int = 0  # banners held back by the hourly cap, not yet told
    fold_told: float = 0.0

    def went(self, ref: str, way: str) -> bool:
        return way in self.sent.get(ref, {})

    def mark(self, ref: str, way: str, t: float) -> None:
        self.sent.setdefault(ref, {})[way] = t

    def banners_left(self, t: float) -> int:
        self.banners = [b for b in self.banners if t - b < 3600]
        return BANNERS_PER_HOUR - len(self.banners)


def _ledger_path(home: Home) -> Path:
    return home.inbox_dir / ".delivered.json"


@contextmanager
def _ledger(home: Home, now: datetime) -> Iterator[Ledger]:
    path = _ledger_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl
    except ImportError:  # pragma: no cover - not POSIX
        fcntl = None  # type: ignore[assignment]
    with open(path.parent / ".delivered.lock", "a") as lock:
        if fcntl:
            fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                data = json.loads(path.read_text())
                led = Ledger(
                    since=float(data.get("since") or now.timestamp()),
                    banners=[float(x) for x in data.get("banners") or []],
                    sent={str(k): dict(v) for k, v in (data.get("sent") or {}).items()},
                    folded=int(data.get("folded") or 0),
                    fold_told=float(data.get("fold_told") or 0),
                )
            except (OSError, ValueError, TypeError, AttributeError):
                led = Ledger(since=now.timestamp())
            yield led
            t = now.timestamp()
            led.sent = {k: v for k, v in led.sent.items() if v and t - max(v.values()) < KEEP_DAYS * 86400}
            mdfile.write_atomic(
                path,
                json.dumps(
                    {
                        "since": led.since,
                        "banners": [b for b in led.banners if t - b < 3600],
                        "sent": led.sent,
                        "folded": led.folded,
                        "fold_told": led.fold_told,
                    }
                ),
            )
        finally:
            if fcntl:
                fcntl.flock(lock, fcntl.LOCK_UN)


# -- sending ----------------------------------------------------------------------------------


def run(home: Home, out: Out, *, now: datetime | None = None, everything: bool = False) -> list[str]:
    """Send what is due. `everything` (a tick with no serve running) also covers finished jobs and
    new approvals; serve leaves those to the app and the bridge. Returns lines for the tick log."""
    from ombro.settings import load_preferences

    now = now or datetime.now(timezone.utc)
    t = now.timestamp()
    prefs = load_preferences(home)
    lines: list[str] = []
    with _ledger(home, now) as led:

        def banner_room() -> bool:
            if led.banners_left(t) > 0:
                return True
            led.folded += 1
            return False

        def send(ref: str, title: str, body: str, banner: bool, chat: bool) -> None:
            banner = banner and not led.went(ref, "banner")
            chat = chat and not led.went(ref, "chat")
            if banner and not banner_room():
                led.mark(ref, "banner", t)  # counted in the "more" banner instead
                banner = False
            if not (banner or chat):
                return
            went = out.send(title, body, ref, banner=banner, chat=chat)
            for way in went:
                led.mark(ref, way, t)
                if way == "banner":
                    led.banners.append(t)
            if went:
                lines.append(f"reach: {ref} by {', '.join(sorted(went))}")

        fresh = [it for it in inbox.items(home, now=now) if it.status in ("new", "snoozed")]
        for it in sorted(fresh, key=lambda i: str(i.meta.get("raised") or "")):
            raised = inbox.parse_time(it.meta.get("updated") or it.meta.get("raised"))
            if raised is not None and raised.timestamp() < led.since:
                continue
            p = plan(
                it, proactivity=prefs.proactivity, banners=prefs.notifications, quiet_hours=prefs.quiet_hours, now=now
            )
            if p.hold_until is not None or not (p.banner or p.chat):
                continue
            # The digest goes whole (to the chat app especially); other alerts by their first line.
            body = it.body.replace("**", "") if it.meta.get("digest") else _first_line(it.body)
            send(f"i:{it.ref}", it.title, body, p.banner, p.chat)

        if everything and prefs.notifications:
            _jobs_and_approvals(home, led, t, send)
        elif not everything:
            _note_told(home, led, t)

        if led.folded and t - led.fold_told >= 3600 and led.banners_left(t) > 0:
            n = led.folded
            went = out.send(
                TITLE, f"{n} more thing{'s' if n != 1 else ''} in your Inbox.", "fold", banner=True, chat=False
            )
            if went:
                led.banners.append(t)
                led.folded, led.fold_told = 0, t
                lines.append(f"reach: {n} more, in one banner")
    return lines


def _jobs_and_approvals(home: Home, led: Ledger, t: float, send: Callable[..., None]) -> None:
    from ombro import jobs, outbox

    ended = []
    for d in jobs.unseen_jobs(home):
        ref = f"j:{d.name}"
        if led.went(ref, "banner"):
            continue
        try:
            meta, _ = jobs.read_job(d)
        except (OSError, mdfile.FrontMatterError):
            continue
        finished = inbox.parse_time(meta.get("finished_at"))
        if finished is None or finished.timestamp() < led.since:
            continue
        ended.append((ref, meta))
    if len(ended) == 1:
        ref, meta = ended[0]
        word = "finished" if meta.get("status") == "completed" else "stopped"
        send(ref, f"{jobs.job_name(ref[2:])} {word}", _first_line(str(meta.get("brief") or "")), True, False)
    elif ended:
        for ref, _ in ended[1:]:
            led.mark(ref, "banner", t)
        send(ended[0][0], TITLE, f"{len(ended)} jobs finished. Their handovers are in Jobs.", True, False)

    waiting = [a for a in outbox.waiting(home) if not led.went(f"a:{a.long_ref}", "banner")]
    waiting = [a for a in waiting if (s := inbox.parse_time(a.meta.get("staged_at"))) and s.timestamp() >= led.since]
    if waiting:
        for a in waiting[1:]:
            led.mark(f"a:{a.long_ref}", "banner", t)
        n = len(waiting)
        head = "An approval is requested" if n == 1 else f"{n} approvals are requested"
        send(f"a:{waiting[0].long_ref}", TITLE, f"{head} in your Inbox.", True, False)


def _note_told(home: Home, led: Ledger, t: float) -> None:
    """Serve running: the app and the bridge tell of jobs ending and approvals as they happen. Note
    them as told, so a tick after the app quits doesn't tell them again."""
    from ombro import jobs, outbox

    for d in jobs.unseen_jobs(home):
        if not led.went(f"j:{d.name}", "banner"):
            led.mark(f"j:{d.name}", "banner", t)
    for a in outbox.waiting(home):
        if not led.went(f"a:{a.long_ref}", "banner"):
            led.mark(f"a:{a.long_ref}", "banner", t)


def _first_line(text: str, n: int = 200) -> str:
    line = next((ln.strip() for ln in str(text or "").splitlines() if ln.strip()), "")
    return line if len(line) <= n else line[: n - 1] + "…"


# -- banners with nothing running -------------------------------------------------------------


def _app_binary() -> Path | None:
    """The desktop app's own binary, when this is its sidecar: it posts banners as Ombro."""
    override = os.environ.get("OMBRO_APP_BINARY")
    if override:
        p = Path(override)
        return p if p.is_file() else None
    if not getattr(sys, "frozen", False):
        return None
    here = Path(sys.executable).resolve().parent
    for name in ("Ombro", "ombro-gui", "ombro"):
        p = here / name
        if p.is_file() and p.resolve() != Path(sys.executable).resolve():
            return p
    return None


def system_banner(title: str, body: str) -> bool:
    """Show a system notification from a process with no window. True if one was posted."""
    try:
        if sys.platform == "darwin":
            app = _app_binary()
            if app is not None:
                r = subprocess.run([str(app), "--notify", title, body], timeout=20, capture_output=True)
                return r.returncode == 0
            script = f"display notification {json.dumps(body)} with title {json.dumps(title)}"
            return subprocess.run(["osascript", "-e", script], timeout=20, capture_output=True).returncode == 0
        tool = shutil.which("notify-send")
        if tool:
            r = subprocess.run([tool, "--app-name=Ombro", title, body], timeout=20, capture_output=True)
            return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    return False


class TickOut:
    """A tick with no serve running: banners only, posted here."""

    def __init__(self, banner: Callable[[str, str], bool] | None = None):
        self.banner = banner

    def send(self, title: str, body: str, ref: str, *, banner: bool, chat: bool) -> set[str]:
        post = self.banner or system_banner
        return {"banner"} if banner and post(title, body) else set()
