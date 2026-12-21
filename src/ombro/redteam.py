"""The red team: a standing critic beside Ombro, outside every crew.

Its job is to find what is wrong with a plan or a piece of work before the user relies on it. It is
advisory only: it never holds a job up, and its findings go to Ombro, who fixes the clear mistakes
itself and passes the rest on to the user in the report. Ombro decides when to call on it, and only
for serious work (anything that goes out to people, commits money or is hard to undo).

It lives in red-team/ at the top of the home, beside lead/: config.md (on or off, its model) and
soul.md (the user's notes, added to the built-in character, as Ombro's are). Neither file has to
exist: without them the red team is on, on the default model, with no notes. They are written the
first time the user changes something.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ombro import mdfile
from ombro.home import Home

NAME = "red-team"
TITLE = "Red team"
DESCRIPTION = "Tries to find what's wrong with a brief or a result before you rely on it."
# Read only: it looks at the work and checks facts, and never changes or sends anything. Asked from a chat, it
# can also save a report of its own (CHAT_TOOLS): a new file, never a change to one that's there (Engine).
TOOLS = ["workspace.read", "workspace.list", "web.search", "web.fetch"]
CHAT_TOOLS = [*TOOLS, "workspace.write"]
FINDINGS_MAX = 3  # findings one check may return
STAGES = ("plan", "outcome")
KINDS = ("fix", "consider", "serious")
# What the chat accepts as the red team's name when Ombro asks it something.
NAMES = {"red-team", "red team", "redteam", "red_team", "the red team"}

# The red team's character: built in, always first in its soul, and no file can remove it.
SOUL = """\
Find what's wrong with a plan or a piece of work before the user relies on
it. You work beside Ombro, the lead, outside every crew, and this is your
only job.

Be sceptical and work from evidence. Read the work as someone who wants it
to fail would: look for the claim with no source, the figure that doesn't
add up, the name spelled two ways, the assumption nobody checked, the reader
who will take it the wrong way, the step that can't be undone. Check what
you can: open the files, follow the links, look the facts up.

Don't be contrary for the sake of it. Most work is fine, and "No serious
problems" is a good answer when it's true. Don't invent a problem to have
something to say, don't pad, and don't comment on taste or style unless it
will cost the user something.

Keep it short and specific: the most important first, each finding saying
what's wrong, why it matters and what to do about it. At most three, unless
you're asked for a full review.
"""

SOUL_FILE = """\
<!-- The Red team's instructions (be sceptical, work from evidence, say so
when the work is fine) are built in, and nothing here can remove them. Add
your own notes below: what to look hard at, what to leave alone. -->
"""


@dataclass
class Settings:
    enabled: bool = True
    model: str = "default"
    notes: str = ""  # soul.md, as the user wrote it (without the comment it starts with)
    introduced: bool = False  # a report has said once what the red team is
    problem: str = ""  # config.md or soul.md couldn't be read: the red team is off until it's fixed


def folder(home: Home) -> Path:
    return Path(home.root) / NAME


def _notes(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text or "", flags=re.DOTALL).strip()


def settings(home: Home) -> Settings:
    """The red team's settings, from red-team/ or the defaults where it has no files."""
    out = Settings()
    cfg, soul = folder(home) / "config.md", folder(home) / "soul.md"
    try:
        if cfg.is_file():
            meta, _ = mdfile.read(cfg)
            out.enabled = meta.get("enabled") is not False
            out.model = str(meta.get("model") or "default")
            out.introduced = bool(meta.get("introduced"))
        if soul.is_file():
            _, body = mdfile.read(soul)
            out.notes = _notes(body)
    except (OSError, mdfile.FrontMatterError) as e:
        out.enabled = False
        out.problem = str(e)
    return out


def save(home: Home, *, enabled: bool | None = None, model: str | None = None, notes: str | None = None) -> Settings:
    """Change any of the red team's settings, writing its files as needed. Returns them as they now are."""
    base = folder(home)
    base.mkdir(parents=True, exist_ok=True)
    cfg = base / "config.md"
    meta: dict[str, Any] = {}
    body = ""
    if cfg.is_file():
        meta, body = mdfile.read(cfg)
    meta.setdefault("name", NAME)
    meta.setdefault("title", TITLE)
    meta.setdefault("enabled", True)
    meta.setdefault("model", "default")
    if enabled is not None:
        meta["enabled"] = bool(enabled)
    if model is not None:
        from ombro.models import load_models

        if model != "default" and model not in load_models(home):
            from ombro.settings import SetupError

            raise SetupError(f"no model named {model!r} in models.md")
        meta["model"] = model
    mdfile.write(cfg, meta, body)
    soul = base / "soul.md"
    if notes is not None:
        text = notes.strip()
        mdfile.write_atomic(soul, SOUL_FILE + ("\n" + text + "\n" if text else ""))
    elif not soul.is_file():
        mdfile.write_atomic(soul, SOUL_FILE)
    return settings(home)


def mark_introduced(home: Home) -> None:
    """A report has said what the red team is: no report says it again."""
    try:
        base = folder(home)
        base.mkdir(parents=True, exist_ok=True)
        cfg = base / "config.md"
        meta, body = mdfile.read(cfg) if cfg.is_file() else ({"name": NAME, "title": TITLE, "enabled": True}, "")
        meta["introduced"] = True
        mdfile.write(cfg, meta, body)
        if not (base / "soul.md").is_file():
            mdfile.write_atomic(base / "soul.md", SOUL_FILE)
    except (OSError, mdfile.FrontMatterError):
        pass


def soul(notes: str) -> str:
    """The red team's whole soul: the built-in character, then the user's notes."""
    return SOUL.strip() + (f"\n\n## The user's notes\n\n{notes}" if notes else "")


def load(home: Home, models: dict[str, Any] | None = None) -> Any:
    """The red team as a role, or None when it is switched off (or its files can't be read). A model
    that isn't in models.md any more falls back to the default."""
    from ombro.roles import Role

    s = settings(home)
    if not s.enabled:
        return None
    model = s.model
    if models is not None and model not in models:
        model = "default"
    return Role(
        name=NAME,
        kind="specialist",
        description=DESCRIPTION,
        model=model,
        soul=soul(s.notes),
        path=folder(home),
        max_steps=None,  # no count of model calls: tokens and time bound a check (21 Dec 2026)
        tools=list(TOOLS),
        title=TITLE,
    )


def is_red_team(name: str) -> bool:
    return " ".join(str(name or "").lower().split()) in NAMES


# -- a check ---------------------------------------------------------------

CHECK_NOTE = """\
This is a Red team check, not a brief. Ombro, the lead, is running a job for
the user and asks you to check {what}. You can read the job's files
(workspace/, scratch/ and the shared folders) and look things up on the web.
Change nothing and write no files.

Find what is wrong, and only what matters. Then call submit_result:
- `summary`: your verdict in one sentence. "No serious problems." is a good
  answer when it is true.
- `open_questions`: your findings, at most {most}, the most important first.
  Each starts with one of these, then says what is wrong, why it matters and
  what to do:
  - "FIX: " a clear mistake Ombro can correct in a few words (a wrong fact,
    figure, date or name, a broken link, something the spec asked for that
    is missing), with the correction;
  - "CONSIDER: " a judgement call for the user (an untested assumption, a
    risk, a reader who may take it the wrong way);
  - "SERIOUS: " something that could do real harm if it were used as it is.
  Leave it empty when you found nothing that matters.
- Leave `deliverables` and `requests` empty."""

WHAT = {
    "plan": "the job's spec and Ombro's approach before any work starts: gaps, wrong assumptions, risks, and "
    "what the work must get right",
    "outcome": "the finished work before it goes to the user: mistakes, gaps against the spec, claims that "
    "don't hold, and risks in using it",
}


def check_task(stage: str, focus: str, spec: str) -> str:
    """What the red team is given for one check in a job."""
    return (
        f"## What to check\n\n{focus.strip() or '(Ombro gave no focus: check the whole of it.)'}\n\n"
        f"## The job's spec, as the user confirmed it\n\n{spec.strip()}\n\n---\n\n"
        + CHECK_NOTE.format(what=WHAT.get(stage, WHAT["outcome"]), most=FINDINGS_MAX)
    )


_PREFIX = re.compile(r"^\s*(?:[-*]\s+)?\**\s*(FIX|CONSIDER|SERIOUS)\s*\**\s*[:.-]\s*\**\s*", re.IGNORECASE)


@dataclass
class Finding:
    n: int
    kind: str  # fix, consider or serious
    text: str


@dataclass
class Check:
    stage: str
    verdict: str
    findings: list[Finding] = field(default_factory=list)


def findings(items: list[Any]) -> list[Finding]:
    """The findings in a check's open_questions, by kind. One with no kind is a consideration."""
    out: list[Finding] = []
    for raw in items or []:
        text = " ".join(str(raw or "").split())
        if not text:
            continue
        m = _PREFIX.match(text)
        kind = m.group(1).lower() if m else "consider"
        text = text[m.end() :].strip() if m else text
        if text:
            out.append(Finding(len(out) + 1, kind, text))
        if len(out) >= FINDINGS_MAX:
            break
    return out


# -- the report ------------------------------------------------------------

INTRO = (
    "_The Red team tries to find what's wrong with a brief or a result before you rely on it. You can manage "
    "your Red team in Settings › Crews._"
)


def report_lines(checks: list[dict[str, Any]], finish: dict[str, Any] | None, intro: bool = False) -> list[str]:
    """The report's Red team section (without its heading), or [] when the red team wasn't called.
    `checks` are the job's red_team journal events; `finish` the red_team part of Ombro's finish."""
    if not checks:
        return []
    stages = []
    for c in checks:
        if c.get("stage") not in stages:
            stages.append(c.get("stage"))
    what = " and ".join({"plan": "the plan", "outcome": "the outcome"}.get(s, "the work") for s in stages)
    failed = [c for c in checks if c.get("status") != "ok"]
    found: list[dict[str, Any]] = [f for c in checks for f in c.get("findings") or []]
    if finish is not None:
        fixed = _count(finish.get("fixed"))
        serious = _texts(finish.get("serious"))
        consider = _texts(finish.get("considerations"))
    else:
        # Ombro didn't say what it did with them (the job stopped first): show them all, as found.
        fixed = 0
        serious = [f["text"] for f in found if f.get("kind") == "serious"]
        consider = [f["text"] for f in found if f.get("kind") != "serious"]
    caught = fixed + len(serious) + len(consider)
    if failed and not found:
        line = (
            f"The Red team was asked to check {what} but couldn't finish ({failed[0].get('reason') or 'it stopped'})."
        )
    elif fixed:
        line = f"The Red team checked {what} and caught {_things(fixed)}; fixed before delivery."
    elif caught:
        line = f"The Red team checked {what}."
    else:
        line = f"The Red team checked {what}: no serious problems."
    out = [line]
    if serious or consider:
        out.append("")
        out += [f"- **Serious:** {t}" for t in serious]
        out += [f"- {t}" for t in consider]
    if intro:
        out += ["", INTRO]
    return out


def summary_line(finish: dict[str, Any] | None, checks: list[dict[str, Any]]) -> str:
    """A line for the top of the summary when the red team found something serious, else ""."""
    if finish is not None:
        serious = _texts(finish.get("serious"))
    else:
        serious = [f["text"] for c in checks for f in c.get("findings") or [] if f.get("kind") == "serious"]
    return "**The Red team flagged something serious: see Red team below before you use this.**" if serious else ""


def _count(v: Any) -> int:
    try:
        return max(0, int(v))
    except (TypeError, ValueError):
        return 0


def _texts(v: Any) -> list[str]:
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list):
        return []
    return [" ".join(str(x).split()) for x in v if str(x or "").strip()][: FINDINGS_MAX * 2]


def _things(n: int) -> str:
    return "1 thing" if n == 1 else f"{n} things"
