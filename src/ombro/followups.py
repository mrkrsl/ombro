"""Follow-up tasks: when a job started from a chat ends, Ombro may suggest one next task, offered in
that chat with Brief it / Not now. The ones you said no to are kept in lead/declined-next.md (the
last DECLINED_KEPT), so later suggestions aren't like them."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from ombro import mdfile
from ombro.home import Home

DECLINED_KEPT = 20
DECLINED_BODY = (
    "Next tasks you said no to when Ombro suggested them after a job, newest last. Ombro reads these as "
    "examples of what you don't want suggested. Take a line out to forget it.\n"
)


def declined_path(home: Home) -> Path:
    return home.lead_dir / "declined-next.md"


def _lines(home: Home) -> list[str]:
    path = declined_path(home)
    if not path.is_file():
        return []
    try:
        return [ln for ln in mdfile.read(path)[1].splitlines() if ln.startswith("- ")]
    except (mdfile.FrontMatterError, OSError):
        return []


def declined(home: Home, task: str, today: date | None = None) -> None:
    """You said no to a suggested next task: kept, the last DECLINED_KEPT."""
    short = " ".join(str(task).split())
    short = short if len(short) <= 160 else short[:159] + "…"
    lines = [*_lines(home), f"- {(today or date.today()).isoformat()}: {short}"][-DECLINED_KEPT:]
    mdfile.write(declined_path(home), {}, DECLINED_BODY + "\n" + "\n".join(lines) + "\n")


def declined_text(home: Home) -> str:
    return "\n".join(_lines(home))
