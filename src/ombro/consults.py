"""Consults: the Lead asks one crew member something, mid-chat, and the chat carries on.

A consult is not a job. There's no planner, no handover and nothing in the Hub: one role gets a short
request from the Lead, works on it with its own model, skills and tools, and its answer comes back
into the chat, credited to it. It runs in a thread of the chat's process, in a small folder of the
chat's own (Files/chats/<chat id>/consults/<id>/), laid out as a job's folder is, so the role runs
exactly as it does in a job (ombro.engine), with the room a job's brief has: the allowance level's tokens and time
(and a max_steps only if one was set by hand), within what the chat has left. The user can stop it at any
time from the chat.

A consult can do what the role can in a job: read, write in the folders shared for writing (backed
up first, as a job's are), and use outside services. What a job would stage for approval, and
anything that reaches people outside, is asked of the user in the chat instead, in the crew
member's name; nothing waits in the Hub. If nobody answers (the user has stepped away), that
step isn't done and the answer says so.

A consult is for quick work. One that turns out bigger stops early and says so, and the Lead
offers a brief.
"""

from __future__ import annotations

import dataclasses
import secrets
import threading
import traceback
from pathlib import Path
from typing import Any, Callable

from ombro import folders as folders_mod
from ombro import jobs, mdfile, outward, redteam
from ombro.client import ModelError
from ombro.gate import BriefLimit, LimitReached, Usage
from ombro.home import Home
from ombro.journal import utc_now
from ombro.settings import Limits, SetupError, load_tool_settings

# A consult has no limits of its own. (Until 16 Dec 2026 it had 15 model calls, 150,000 tokens and 10
# minutes, whatever the level: a writer ran out of calls before it could answer.)
MIN_TOKENS = 50_000  # a chat with less than this left doesn't start one
MAX_RUNNING = 2  # consults running at once in one chat
ANSWER_CHARS = 12_000  # the most of an answer the chat shows and the Lead is given
ANSWER_WAIT = 15 * 60.0  # how long a consult waits for the user's yes before it carries on without it
BIGGER = "This is bigger than it looked:"  # how an answer begins when the work wants a brief

CONSULT_NOTE = """\
This is a consult, not a job. Ombro, the lead, is in a chat with the user and has asked you this, so
the user is waiting for your answer while they talk. Keep it to a few minutes' work and a few
steps. Do what was asked and no more.

You may change files in the shared folders that are shared for writing (an edit, a short note,
an update to a doc), and use your tools outside the app. What would wait for approval in a job,
and anything that reaches people outside, is asked of the user in the chat first: call the tool
with its reason, and you get their answer back.

If the work turns out bigger than a few minutes (a long new document, many files, many steps),
stop at once and don't start it: begin `summary` with "{bigger}" and say in a line or two what it
would take, so Ombro can offer a brief.

Put your whole answer in `summary`, written for the user, in Markdown: what you found or did, as
long as it needs and no longer, usually under 300 words. Name any file you changed. Leave
`deliverables` empty unless you saved a file in workspace/ that the user should see. List in
`did_not_do` anything you left undone, and why.""".replace("{bigger}", BIGGER)


# What the red team is given in place of CONSULT_NOTE (ombro.redteam).
RED_TEAM_NOTE = """\
This is a Red team check, not a job. Ombro, the lead, is in a chat with the user and has asked you
this. Read what you need and check what you can. Never change the work you're checking: say what to
change and where, and Ombro or the crew does it.

Give each finding as a short bullet that starts **Fix:**, **Consider:** or **Serious:** and says what is
wrong, why it matters and what to do, the most important first. "No serious problems." is a good
answer when it is true.

- A quick check (the usual): put it all in `summary`, the verdict in a sentence, then at most three
  findings.
- A full review or a report, when you're asked for one: every finding that matters, with the file and the
  place in it, and what you checked and couldn't check. If you're asked to save it, write it as one new file
  with workspace.write, where you're told (a folder shared for writing), or in workspace/ if you're
  given no place. You can't replace a file that's there: choose another name. Then `summary` is the
  verdict, the top three findings and the file's path. If it isn't to be saved, or can't be, put
  the whole review in `summary`.

List in `did_not_do` anything you were asked for and left undone, and why."""


@dataclasses.dataclass
class Consult:
    id: str
    crew: str
    role: str  # the role's name, as the crew knows it
    title: str  # what the user sees: "the researcher"
    request: str
    why: str
    folder: Path
    status: str = "running"  # running, done, stopped, failed
    answer: str = ""
    bigger: bool = False  # it stopped early: the work wants a brief
    changed: list[str] = dataclasses.field(default_factory=list)  # shared/<folder>/<path> it changed
    did_not_do: list[str] = dataclasses.field(default_factory=list)
    files: list[str] = dataclasses.field(default_factory=list)
    reason: str = ""
    usage: Usage = dataclasses.field(default_factory=Usage)
    engine: Any = None
    thread: threading.Thread | None = None

    def stop(self, reason: str = "stopped from the chat") -> None:
        if self.engine is not None:
            self.engine.request_stop(reason)


class ConsultError(Exception):
    pass


def role_title(role: Any) -> str:
    """How the chat names a role: "the researcher"."""
    title = str(getattr(role, "title", "") or getattr(getattr(role, "path", None), "name", "") or "crew member")
    title = " ".join(title.replace("-", " ").replace("_", " ").split())
    return "the " + " ".join(w if w.isupper() else w.lower() for w in title.split())


def consult_limits(base: Limits, left: int | None = None) -> Limits:
    """A job's limits at this level, with no share held back for a handover. `left` is what the chat has
    left of its own tokens, since a consult's count towards it (None: no cap)."""
    caps = [n for n in (base.max_tokens, left) if n is not None]
    return dataclasses.replace(base, max_tokens=min(caps) if caps else None, report_reserve=0.0)


def make_folder(home: Home, chat_dir: Path, crew: str, request: str, limits: Limits) -> Path:
    """A consult's folder, laid out as a job's: job.md, spec.md, journal, workspace/ and scratch/.
    Every shared folder is given with its own access, as the Lead in chat has them."""
    shared, left_out = folders_mod.for_chat(home)
    base = chat_dir / "consults"
    base.mkdir(parents=True, exist_ok=True)
    while True:
        cid = utc_now()[:10] + "-" + secrets.token_hex(3)
        folder = base / cid
        try:
            folder.mkdir()
            break
        except FileExistsError:
            continue
    for sub in ("workspace", "scratch", "outbox"):
        (folder / sub).mkdir()
    mdfile.write(folder / "spec.md", {"crews": [crew]}, f"# Consult\n\n{request.strip()}\n")
    (folder / "journal.jsonl").touch()
    meta = {
        "job_id": cid,
        "crews": [crew],
        "status": "running",
        "pid": None,
        "brief": jobs.first_line(request),
        "source": "consult",
        "consult": True,
        "created_at": utc_now(),
        "started_at": utc_now(),
        "finished_at": None,
        "limit_hit": None,
        "limits": limits.to_dict(),
        "tools": load_tool_settings(home).to_dict(),
        "outward": {"preset": outward.DEFAULT_PRESET, "source": "consult"},  # only read tools are offered
        "folders": shared,
        **({"folders_left_out": left_out} if left_out else {}),
        "usage": {},
    }
    mdfile.write(folder / "job.md", meta, "A consult from a chat: one crew member, asked by Ombro.\n")
    return folder


def prepare(
    home: Home,
    chat_dir: Path,
    crew: str,
    role_name: str,
    request: str,
    why: str,
    base: Limits,
    *,
    client_factory: Callable | None = None,
    registry: Any = None,
    ask: Callable[..., bool | None] | None = None,
    left: int | None = None,
) -> Consult:
    """Set a consult up (its folder, the role and its tools), ready to run. ConsultError if the
    role can't be found or the crew can't be loaded. `ask(consult, role, tool, effect, args, reason)`
    asks the user, in the chat, for what a job would stage for approval: True, False or None. `left`
    is the tokens the chat has left (None: no cap)."""
    from ombro.engine import Engine
    from ombro.roles import resolve_role

    limits = consult_limits(base, left)
    folder = make_folder(home, chat_dir, crew, request, limits)
    try:
        engine = Engine(home, folder, client_factory=client_factory, registry=registry)
        engine._load()
    except (SetupError, OSError, mdfile.FrontMatterError) as e:
        raise ConsultError(f"the crew could not be loaded: {e}") from None
    if redteam.is_red_team(role_name):
        role, why_not = engine.red_team, "the Red team is switched off (Settings › Crews)"
    else:
        role, why_not = resolve_role(engine.roles, role_name)
    if role is None:
        engine._close_mcp()
        raise ConsultError(why_not)
    red = redteam.is_red_team(role_name)
    role = dataclasses.replace(role, tools=list(redteam.CHAT_TOOLS if red else role.tools))
    title = "the Red team" if red else role_title(role)
    c = Consult(secrets.token_hex(4), crew, role.name, title, request.strip(), why.strip(), folder)
    c.engine = engine
    if ask is not None:
        engine.ask_outward = lambda r, tool, effect, args, reason: ask(c, r, tool, effect, args, reason)
    c._role = role  # type: ignore[attr-defined]
    return c


def run(c: Consult) -> Consult:
    """Run a prepared consult to its end, here. Never raises: the outcome is on the consult."""
    engine, role = c.engine, c._role  # type: ignore[attr-defined]
    task = f"{c.request}\n\n---\n\n{RED_TEAM_NOTE if c.role == redteam.NAME else CONSULT_NOTE}"
    try:
        out = engine._run_role(role, task)
        if out.get("status") == "ok":
            result = out["result"]
            c.status = "done"
            c.answer = str(result.get("summary") or "").strip()[:ANSWER_CHARS]
            c.bigger = c.answer.lower().startswith(BIGGER.lower())
            c.did_not_do = [str(x) for x in result.get("did_not_do") or []]
            c.files = [
                str(d.get("path")) for d in result.get("deliverables") or [] if isinstance(d, dict) and d.get("path")
            ]
        else:
            c.status = "failed" if out.get("status") == "failed" else "stopped"
            c.reason = str(out.get("reason") or out.get("status") or "it did not finish")
    except LimitReached as e:
        c.status = "stopped"
        c.reason = e.detail
    except BriefLimit as e:
        c.status = "stopped"
        c.reason = e.detail
    except ModelError as e:
        c.status = "failed"
        c.reason = f"the model call failed: {e}"
    except Exception as e:  # noqa: BLE001 - a consult never takes the chat down
        c.status = "failed"
        c.reason = f"internal error: {type(e).__name__}: {e}"
        traceback.print_exc()
    finally:
        if engine.gate.stop_requested and c.status != "done":
            c.status = "stopped"
            c.reason = c.reason or "stopped from the chat"
        c.usage = engine.gate.usage
        engine._close_mcp()
        c.changed = folder_changes(engine)
        if c.status != "done":  # what it had saved by then isn't lost: the chat names it
            c.files = sorted(p for p in engine._job_files() if p.startswith("workspace/"))
        try:
            jobs.update_job(
                c.folder, status=c.status, finished_at=utc_now(), usage=engine.gate.snapshot(), limit_hit=None
            )
        except (OSError, mdfile.FrontMatterError):
            pass
    return c


def folder_changes(engine: Any) -> list[str]:
    """What the consult changed in the shared folders (shared/<folder>/<path>), from its journal."""
    from ombro import journal

    try:
        engine._record_folder_changes()
    except OSError:
        return []
    out: list[str] = []
    for e in journal.read(engine.job_dir / "journal.jsonl"):
        if e.get("action") != "folder_changes":
            continue
        for kind in ("created", "changed", "removed"):
            # Archive/ and For deletion/ hold Ombro's own copies of what was replaced or set aside: not changes.
            out += [
                f"shared/{e.get('folder')}/{p}" + (" (removed)" if kind == "removed" else "")
                for p in e.get(kind) or []
                if not str(p).startswith(("Archive/", "For deletion/"))
            ]
    return out


def start(c: Consult, done: Callable[[Consult], None]) -> None:
    """Run a prepared consult in a thread of its own; `done` is called from that thread when it ends."""

    def go() -> None:
        run(c)
        done(c)

    c.thread = threading.Thread(target=go, name=f"consult-{c.id}", daemon=True)
    c.thread.start()


def add_usage(into: Usage, more: Usage) -> None:
    """A consult's tokens count towards the chat that asked for it."""
    into.input_tokens += more.input_tokens
    into.output_tokens += more.output_tokens
    into.cached_input_tokens += more.cached_input_tokens
    into.reasoning_tokens += more.reasoning_tokens
    into.model_calls += more.model_calls
