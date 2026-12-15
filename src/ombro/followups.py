"""Follow-up tasks: when a job started from a chat ends, Ombro may suggest one next task, offered in
that chat with Brief it / Not now.

What you said no to is kept in lead/not-interested.md (the last KEPT lines), together with the
alerts and ideas you told Ombro you don't want more of (ombro.inbox), so later suggestions aren't
like them. Before 0.12.0 the next tasks alone were kept in lead/declined-next.md: it is moved
across the first time either is written or read."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from ombro import mdfile
from ombro.home import Home

KEPT = 40
DECLINED_KEPT = KEPT  # the old name
BODY = (
    "What you told Ombro you don't want suggested: next tasks you said no to after a job, and alerts "
    'or ideas you marked "not this kind". Newest last. Ombro reads these as examples of what not to '
    "suggest. Take a line out to forget it.\n"
)


def not_interested_path(home: Home) -> Path:
    return home.lead_dir / "not-interested.md"


def _old_path(home: Home) -> Path:
    return home.lead_dir / "declined-next.md"


declined_path = not_interested_path  # the old name


def _move_old(home: Home) -> None:
    """Bring lead/declined-next.md (before 0.12.0) into not-interested.md, once."""
    old, new = _old_path(home), not_interested_path(home)
    if not old.is_file() or new.is_file():
        return
    try:
        lines = [ln for ln in mdfile.read(old)[1].splitlines() if ln.startswith("- ")]
    except (mdfile.FrontMatterError, OSError):
        return
    _write(home, lines)
    try:
        old.unlink()
    except OSError:
        pass


def _lines(home: Home) -> list[str]:
    _move_old(home)
    path = not_interested_path(home)
    if not path.is_file():
        return []
    try:
        return [ln for ln in mdfile.read(path)[1].splitlines() if ln.startswith("- ")]
    except (mdfile.FrontMatterError, OSError):
        return []


def _write(home: Home, lines: list[str]) -> None:
    mdfile.write(not_interested_path(home), {}, BODY + "\n" + "\n".join(lines[-KEPT:]) + "\n")


def _short(text: str) -> str:
    short = " ".join(str(text).split())
    return short if len(short) <= 160 else short[:159] + "…"


def not_interested(home: Home, what: str, today: date | None = None, label: str = "") -> None:
    """Keep one thing you don't want suggested again, the last KEPT."""
    text = (f"{label}: " if label else "") + _short(what)
    _write(home, [*_lines(home), f"- {(today or date.today()).isoformat()}: {text}"])


def lines(home: Home) -> list[str]:
    """What's kept, as written ("2026-12-14: Alert: …"), newest last."""
    return [ln[2:] for ln in _lines(home)]


def keep_only(home: Home, kept: list[str]) -> None:
    """Keep only these lines (as `lines` gave them): the rest are forgotten."""
    wanted = set(kept)
    _write(home, [ln for ln in _lines(home) if ln[2:] in wanted])


def declined(home: Home, task: str, today: date | None = None) -> None:
    """You said no to a suggested next task."""
    not_interested(home, task, today)


def declined_text(home: Home) -> str:
    return "\n".join(_lines(home))
