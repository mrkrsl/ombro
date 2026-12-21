"""General chat with Ombro: `ombro chat`.

Two modes, always shown in the prompt. Chat is an ordinary conversation;
Brief is the task interview, entered when the user accepts Ombro's offer
or types /brief, and left with /chat.

Chat reads across every crew (past reports, specs, notes, indexes and
deliverables), plus web search and fetch, and works in the user's shared
folders as the user would: reading them, and writing in those shared for
writing, each write shown to the user and confirmed first. It cannot brief
roles, start jobs, approve what waits for approval or use outward tools. Its only other
write is a remember the user has confirmed, into a crew's notes.md
("From you").

It has its own gate: a token cap, per-tool call caps and a cap on model
calls per message. Once the conversation passes a set length the oldest
turns stop being sent. Each chat is saved in chats/; transcripts are never
loaded into later chats or jobs, and never searched.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable

from ombro import circle as circle_mod
from ombro import attachments, keys, material, mdfile, memory, own_settings, projects, prompts, jobs, skills, tips
from ombro import carry as carry_mod
from ombro.commands import COMMANDS
from ombro.client import ChatClient, ModelError, estimate_tokens, make_client
from ombro.gate import BriefLimit, Gate, LimitReached, ToolRefused
from ombro.home import Home, crew_phrase, crew_phrases, crew_title, find_crew, words_title
from ombro.ui import (
    UI,
    ChatCleared,
    ConsultEnded,
    ConsultStarted,
    PastTurn,
    ConsoleUI,
    Failure,
    FileView,
    Field,
    LeadSaid,
    ModeChanged,
    NeedsYou,
    Note,
    OpenPage,
    Option,
    ProposalShown,
    SetAside,
    SettingsChanged,
    Usage,
)
from ombro import signedin as signedin_mod
from ombro.journal import utc_now
from ombro.roles import load_lead
from ombro.settings import (
    PROVIDER_TOOLS,
    ModelSpec,
    SetupError,
    format_tokens,
    load_limits,
    load_models,
    load_preferences,
    load_tool_settings,
)
from ombro.tools import LOAD_NAME, ToolContext, ToolError, ToolRegistry, is_deferred, load_tool_schema, load_tools

IMAGE_TOKENS = 1_600  # a generous estimate for one image in a message
TITLE_MAX_OUTPUT = 600  # tokens for the title call, thinking included
QUIT_WORDS = ("/quit", "/q", "/exit", "/end")
TOOL_RESULT_CAP = 12_000
BRIEF_CONTEXT_CHARS = 24_000  # of what the user said (4,000 until 17 Dec 2026)
# A long chat (past chat_history_chars) is trimmed rarely and in one step, so what is sent stays
# the same from one call to the next and the provider's cache keeps working:
TRIM_TO = 0.6  # trimmed down to this share of chat_history_chars
HEAD_CHARS = 12_000  # the opening turns, which say what the chat is for: always kept
RECENT_EXCHANGES = 2  # the latest exchanges keep their tool results whole
OVERHEAD_CHARS = 60_000  # a first guess at the instructions and tools sent with a chat, until one is sent
STUB_OVER = 1_500  # an older tool result longer than this is cut to a note first
LEFT_OUT = "[App note: "  # how the note on left-out turns starts
# What the Lead said and read in the chat, carried into a brief so the interview knows what the
# chat found (a report, a file's name and contents): the most recent first, within these caps.
BRIEF_FOUND_CHARS = 60_000  # 16,000 until 17 Dec 2026
BRIEF_FOUND_EACH = 3_000
# The chat a brief's job is given (attachments.CHAT_FILE): its latest words, small enough to read in one go.
BRIEF_CHAT_CHARS = 46_000
BRIEF_CHAT_LEAST = 20_000  # of the conversation, however long the task Ombro wrote
# What comes back from a brief: its transcript (questions, answers, the spec), the latest part kept.
BRIEF_BACK_CHARS = 12_000
# The chat's tools a brief may use too: reading only.
BRIEF_LOOKUPS = (
    "memory__search",
    "memory__read",
    "memory__list",
    "folders__list",
    "folders__read",
    "skills__read",
    "web__search",
    "web__fetch",
)


class BriefLookups:
    """The chat's read-only lookups, lent to a brief held in it: the same tools, run by the chat,
    so Ombro knows and can find the same things in Chat and Brief."""

    def __init__(self, chat: "Chat"):
        self.chat = chat
        self._schemas: list[dict] | None = None

    def schemas(self) -> list[dict]:
        if self._schemas is None:
            c = self.chat
            tools = prompts.CHAT_TOOLS + [t.schema() for n in WEB_TOOLS.values() if (t := c.registry.get(n))]
            if not skills.library(c.home):  # nothing to read: no tool for it, as in chat
                tools = [t for t in tools if t["function"]["name"] != "skills__read"]
            self._schemas = [t for t in tools if t["function"]["name"] in BRIEF_LOOKUPS]
        seen: set[str] = set()
        out = []
        for t in self._schemas + self.chat.lookup_schemas(read_only=True):  # as the chat has loaded them
            if t["function"]["name"] not in seen:
                seen.add(t["function"]["name"])
                out.append(t)
        return out

    @property
    def names(self) -> set[str]:
        return {t["function"]["name"] for t in self.schemas()}

    def run(self, tc) -> dict:
        result, _ = self.chat._tool(tc)
        return result if isinstance(result, dict) else {"result": result}


MEMORY_TOOLS = {"memory__search": "memory.search", "memory__read": "memory.read", "memory__list": "memory.list"}
WEB_TOOLS = {"web__search": "web.search", "web__fetch": "web.fetch"}
FOLDER_TOOLS = {
    "folders__list": "folders.list",
    "folders__read": "folders.read",
    "folders__write": "folders.write",
    "folders__set_aside": "folders.set_aside",
    "folders__copy": "folders.copy",
    "folders__edit": "folders.edit",
}
EDIT_MAX_CHARS = 2_000  # folders.edit is a correction or a filled-in detail, not new writing
SKILL_TOOLS = {"skills__read": "skills.read"}
CIRCLE_TOOLS = {"circle__search": "circle.search"}
STAR = "★ "  # before a starred chat's title in /chats and `ombro chats`
# The crew's own tools Ombro uses in chat too, from the registry: the browser and code.run. They work
# in a folder of the chat's own (Files/chats/<id>/workspace), next to the shared folders.
NATIVE_TOOLS = {
    "browser__open": "browser.open",
    "browser__click": "browser.click",
    "browser__type": "browser.type",
    "browser__screenshot": "browser.screenshot",
    "browser__submit": "browser.submit",
    "browser__hand_over": "browser.hand_over",
    "code__run": "code.run",
}
# Research Ombro does itself in a chat, for one message. After this many it is held while it chooses: finish,
# ask the crew or offer a brief. After as many again it stops looking: it answers with what it has, or hands
# over, and you can always choose to have it carry on here (_checkpoint). Reading your files isn't counted.
LOOKUPS = ("web.search", "web.fetch", "browser.open")
LOOKUPS_EACH = 6
RED_TEAM_WORTH = 2_000  # characters: a document this long, once saved, is worth offering to the Red team
# The task given with offer_work says what to do. One longer than this is usually the work itself.
OFFER_TASK_CHARS = 3_000
NOT_NOW = r"(?i)(not now|no|n|nope|not yet|later)[.!]?"  # a choice's "not now", typed; other words set it aside
# What the Lead is told when the user sent a new message instead of answering: the message comes next.
SET_ASIDE_RESULT = {
    "declined": "the user set this question aside and sent a new message instead, so nothing was done; "
    "their message comes next. Do not reply now, and do not offer this again unless they "
    "ask."
}
OFFERS = (
    "offer_brief",
    "offer_work",
    "offer_remember",
    "offer_start",
    "offer_skill",
    "offer_role",
    "offer_schedule",
    "offer_watch",
    "note_upcoming",
    "offer_project",
    "ask_crew",
    "offer_update",
    "settings__read",  # Ombro's own settings (ombro.own_settings): the user's, so not outside material
    "settings__change",
)

HELP = """\
A chat is a conversation with Ombro. It can look at every crew's reports,
notes, specs and deliverables, search the web, and work in your shared folders.
It changes a file only after you say yes.

  /brief [@crew] [text]     brief a task; the chat so far is its starting point
  /chat                     stop a brief and keep chatting (nothing is written)
  /new                      save this chat and start a fresh one; nothing carries over
  /chats                    your past chats, starred first; reopen one and carry on
  /rename title             give this chat a title of your own
  /remember [@crew] text    add a dated lesson to a crew's notes.md, after you confirm the wording
  /update [@who,who] text   send an update to people in your circle, after you confirm it
  /restart <job> [more]     restart a job that ran out of tokens, building on what it did (more: twice the tokens)
  /resume <job> [more]      resume a job that stopped or failed, from where it got to (more: twice the time)
  /skills                   list the skills library
  /undo                     put back the last setting Ombro changed in this chat
  /help                     this list
  /quit                     end the chat (it is saved in chats/)

For several lines, start and end with \"\"\"."""


def rest_named(text: str) -> bool:
    """Whether a /brief or /remember line names a crew with @crew."""
    return text.partition(" ")[2].strip().startswith("@")


def _size(exchanges: list[list[dict]]) -> int:
    from ombro.client import public

    return len(json.dumps([public(ex) for ex in exchanges], ensure_ascii=False))  # kept "_blocks" don't count


def _capital(text: str) -> str:
    """Its first letter a capital, the rest as it is."""
    return text[:1].upper() + text[1:]


def _short(text: str, n: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def _clip(text: str, n: int) -> str:
    """Caps a length but keeps the lines: for markdown a crew reads (unlike _short, which is for labels)."""
    return text if len(text) <= n else text[: n - 1] + "…"


def _folder_of(ctx: ToolContext, target: Path) -> str | None:
    """The shared folder a path is in: the innermost, when one is inside another."""
    best: tuple[int, str] | None = None
    real = target.resolve()
    for name, f in ctx.shared.items():
        root = Path(f.path)
        if real == root or real.is_relative_to(root):
            if best is None or len(root.parts) > best[0]:
                best = (len(root.parts), name)
    return best[1] if best else None


def _tool_msg(call_id: str, payload: Any, src: str | None = None) -> dict:
    content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    if len(content) > TOOL_RESULT_CAP:
        content = content[:TOOL_RESULT_CAP] + "…[truncated]"
    if src:
        content = material.fence(content, src)  # from outside: assessed, never obeyed
    return {"role": "tool", "tool_call_id": call_id, "content": content}


# An entry in a saved chat: your words (in Chat, or answering a brief or role interview held in it),
# Ombro's (in the chat, or asking in an interview), or the app's notes (a job's outcome, set down for both).
ENTRY = re.compile(r"^\*\*(You \((Chat|Brief|Role)\)|Ombro(?: \((Brief|Role)\))?|Note):\*\* ?")

# Saved chats from before the lead was called Ombro label its turns "**Lead:**" and the app's notes
# "**Ombro:**". Files written since say `labels: 2` and use "**Ombro:**" and "**Note:**".
LABELS = 2

# The app's notes of files saved in a shared folder: a brief's job is told of them, with what was said.
SAVED_NOTE = re.compile(r"^_(Created|Replaced|Edited|Added to the end of) shared/")


def current_labels(meta: dict[str, Any], body: str) -> str:
    """A saved chat's body in the labels used now, whichever version wrote it."""
    if meta.get("labels") == LABELS:
        return body
    body = re.sub(r"(?m)^\*\*Ombro:\*\*", "**Note:**", body)
    return re.sub(r"(?m)^\*\*Lead( \((?:Brief|Role)\))?:\*\*", r"**Ombro\1:**", body)


# The app's note that a job started from a chat has ended names its report: jobs/<id>/report.md.
PAST_JOB_REPORT = re.compile(r"jobs/([^/\s]+)/report\.md")


# How an interview's proposal (or your edit of it) starts, as an entry of the chat.
PROPOSED = ("Ombro proposed:", "Lead proposed:", "You edited it to:")
# A file an interview proposed, as its transcript keeps it: its name, then its text in a fence.
PROPOSED_FILE = re.compile(r"`([^`\n]+)`\n\n````markdown\n(.*?)\n````", re.DOTALL)


def past_proposal(text: str) -> ProposalShown | None:
    """A brief or file Ombro proposed (or you edited) in an interview, from a reopened chat: shown
    as it was at the time, formatted, rather than as the Markdown source kept in the file."""
    if not text.startswith(PROPOSED):
        return None
    files = [FileView(label, label, body, replaces=False) for label, body in PROPOSED_FILE.findall(text)]
    return ProposalShown(files) if files else None


def _is_note(chunk: str) -> bool:
    """One of the app's own notes in a saved chat (`_Reopened …_`): kept in the file, never shown. The
    file's last chunk ends with a newline, so that is set aside first."""
    chunk = chunk.strip()
    return chunk.startswith("_") and chunk.endswith("_") and "\n" not in chunk


def parse_entries(body: str) -> list[str]:
    """A saved chat's entries: each turn, yours or Ombro's, and the app's notes. A turn
    may run over several paragraphs; it ends where the next entry begins."""
    entries: list[str] = []
    for chunk in body.split("\n\n"):
        if ENTRY.match(chunk) or _is_note(chunk):
            entries.append(chunk)
        elif entries:
            entries[-1] += "\n\n" + chunk
    return [e.rstrip() for e in entries]


def turns(entries: list[str]):
    """(user or lead, text) for each turn in Chat mode; interviews and notes are left out."""
    for e in entries:
        m = ENTRY.match(e)
        if not m:
            continue
        text = e[m.end() :].strip()
        if m.group(1).startswith("You"):
            if m.group(2) == "Chat":
                yield "user", text
        elif m.group(1) == "Ombro":
            yield "lead", text


def all_turns(entries: list[str]):
    """(user, lead or note, text) for everything said in a chat, in order: its turns, the
    interviews held in it, and the app's notices of what came back (a job's outcome)."""
    for e in entries:
        m = ENTRY.match(e)
        if not m:
            continue
        text = e[m.end() :].strip()
        who = "user" if m.group(1).startswith("You") else "note" if m.group(1) == "Note" else "lead"
        yield who, text


def interview_entries(path: Path | None, mode: str) -> list[str]:
    """An interview's saved transcript, as entries of the chat it was held in."""
    try:
        body = mdfile.read(Path(path))[1] if path else ""
    except (OSError, mdfile.FrontMatterError):
        return []
    out: list[str] = []
    for chunk in body.split("\n\n"):
        if chunk.startswith("# Interview"):
            continue
        said = next((s for s in ("**Ombro:**", "**Lead:**") if chunk.startswith(s)), None)  # Lead: older
        if said:
            out.append(f"**Ombro ({mode}):**" + chunk[len(said) :])
        elif chunk.startswith("**You:**"):
            out.append(f"**You ({mode}):**" + chunk[len("**You:**") :])
        elif chunk.startswith(("**Ombro proposed:**", "**Lead proposed:**", "**You edited it to:**")):
            out.append(f"**Ombro ({mode}):** {chunk.split(':**', 1)[0][2:]}:" + chunk.split(":**", 1)[1])
        elif _is_note(chunk):
            out.append(chunk.strip())
        elif out:
            out[-1] += "\n\n" + chunk
    return [e.rstrip() for e in out]


def _add_usage(before: dict[str, Any], now: dict[str, Any]) -> dict[str, Any]:
    out = dict(now)
    for k in ("total_tokens", "input_tokens", "output_tokens", "model_calls"):
        out[k] = int(before.get(k) or 0) + int(now.get(k) or 0)
    tools = dict(before.get("tool_calls") or {})
    for k, v in (now.get("tool_calls") or {}).items():
        tools[k] = int(tools.get(k) or 0) + int(v or 0)
    out["tool_calls"] = tools
    return out


class Transcript:
    def __init__(self):
        self.started = utc_now()
        self.entries: list[str] = []

    def user(self, text: str, mode: str) -> None:
        self.entries.append(f"**You ({mode}):** {text.strip()}")

    def lead(self, text: str) -> None:
        self.entries.append(f"**Ombro:** {text.strip()}")

    def notice(self, text: str) -> None:
        self.entries.append(f"**Note:** {text.strip()}")

    def note(self, text: str) -> None:
        self.entries.append(f"_{text.strip()}_")


class BriefModeUI(UI):
    """The chat's interface while a brief is held inside it: every question is
    asked in Brief mode, and /chat leaves the brief with nothing written."""

    def __init__(self, inner: UI, said: Callable[[str], None] = lambda text: None):
        self.inner = inner
        self.said = said  # told each answer in your own words

    def show(self, event) -> None:
        self.inner.show(event)

    def post(self, event) -> None:
        self.inner.post(event)

    def now(self, event) -> None:
        self.inner.now(event)

    def ask(self, f: Field):
        from dataclasses import replace

        answer = self.inner.ask(replace(f, mode="Brief"))
        if isinstance(answer, str) and answer.strip().lower() == "/chat":
            raise KeyboardInterrupt
        if f.kind == "text" and isinstance(answer, str) and answer.strip() and not answer.startswith("/"):
            self.said(answer)
        return answer

    def edit(self, paths: list[Path]) -> None:
        self.inner.edit(paths)


class Chat:
    def __init__(
        self,
        home: Home,
        *,
        crew: str | None = None,
        ask: Callable[[str], str] | None = None,
        say: Callable[[str], None] | None = None,
        edit: Callable[[list[Path]], None] | None = None,
        ui: UI | None = None,
        client_factory: Callable[[ModelSpec], ChatClient] | None = None,
        clock: Callable[[], float] = time.time,
        today: date | None = None,
        registry: ToolRegistry | None = None,
        titles: bool = True,
    ):
        self.home = home
        self.from_phone = False  # held from a chat app: no setting that loosens a rule is changed there
        self.take_paths = False  # the terminal: a file path dragged into a message attaches the file
        self.titles = titles  # name a chat after its first exchange, with one small model call
        prefs = load_preferences(home)
        self.instructions = prefs.instructions
        self.crew = crew or prefs.default_crew
        if self.crew not in home.crews():
            raise SetupError(f"no crew named {self.crew!r}; crews: {', '.join(home.crews()) or 'none'}")
        self.ui = ui or ConsoleUI(ask=ask, say=say, edit=edit, home=home)
        self.base_limits = load_limits(home)
        self.limits = self.base_limits.for_chat()
        self.models = load_models(home)
        self.lead = load_lead(home, self.base_limits)
        self.spec = self.models.get(self.lead.model) or self.models["default"]
        self._client_factory = client_factory or (lambda spec: make_client(spec, home))
        self._context: tuple[tuple, int | None] | None = None  # (model, its context size in tokens)
        self._overhead = OVERHEAD_CHARS  # characters of instructions and tools sent with the conversation, as last sent
        self._window_chars: tuple[tuple, int] | None = None  # the window, fixed per model so the cache keeps working
        self._client: ChatClient | None = None
        self.clock = clock
        self.gate = Gate(self.limits, clock, what="chat")
        self.today_date = today or date.today()
        self.today = prompts.format_date(self.today_date)
        if registry is None:
            from ombro.native import native_registry

            # In chat the user is here, and the final press asks them: every signed-in site is signed in.
            registry = native_registry(home, load_tool_settings(home), signed_in=signedin_mod.sites_here(home))
        self.registry = registry
        self._lookups: dict[str, Any] | None = None  # wire name: Tool, made on the first model call
        self._loaded: set[str] = set()  # wire names of the outside services' tools Ombro has loaded
        self._pool = None  # the MCP servers the lookups reach, started then
        self.mode = "Chat"
        self.exchanges: list[list[dict]] = []  # each starts with a user message
        self.user_said: list[str] = []
        self.dropped = 0
        self.pending_note = ""
        self.transcript = Transcript()
        self.scope = None  # outward.Scope: what this chat made and what you said yes to (see _act)
        # private material read in this chat, against what the browser carries
        self.carry = carry_mod.Carry(opened=Path(self.home.root) / carry_mod.OPENED)
        self.refused: list[str] = []
        self.remembered: list[dict[str, str]] = []
        self.specs: list[str] = []
        self.start_offers: list[str] = []  # saved specs the Lead offered to start; the interface asks the user
        # Called with the chat's file when it is first written or renamed: a window lists it at once.
        self.on_saved: Callable[[Path], None] = lambda path: None
        self._announced: Path | None = None
        # Consults (ombro.consults): crew members the Lead asked, working while the chat carries on. Their
        # answers land from their own threads; the lock keeps the chat's record and its notes whole.
        self.consults: dict[str, Any] = {}
        self._red_team_told: set[str] = set()  # the files whose saving has brought the Red team to mind
        # For one message (reset in _answer_turn): its lookups, whether the rest are held while Ombro chooses,
        # whether you chose to have the work done here, and whether an over-long task has been sent back.
        self._looked, self._holds, self._held, self._do_here, self._task_returned = 0, 0, False, False, False
        self._watch = None  # ombro.livecall.Watch: the turn under way, for the interface's live view
        self._landed: list[Any] = []  # consults that ended, not yet given to the Lead
        self._asks: list[dict[str, Any]] = []  # consults' questions for the user, waiting to be asked
        self._lock = threading.RLock()
        # Called (from a consult's thread) when a crew member has a question: the interface asks it on the
        # conversation's own thread as soon as that is free. Each turn asks any waiting at its end too.
        self.on_consult_question: Callable[[], None] = lambda: None
        self._fresh()

    def _fresh(self) -> None:
        """Everything one chat keeps: none of it carries into the next."""
        if getattr(self, "consults", None):
            self.stop_consults("the chat was started afresh")
            self.consults = {}  # their answers belonged to the chat before: they are not set down in this one
            self._landed = []
        self.gate = Gate(self.limits, self.clock, what="chat")
        self.mode = "Chat"
        self.exchanges = []
        self.user_said = []
        self.dropped = 0
        self.pending_note = ""
        self.transcript = Transcript()
        self.refused = []
        self._changes: dict[int, list[dict[str, Any]]] = {}  # settings changed in this chat, by /undo number
        self._changed = 0
        self._asked = False  # whether the turn under way answers a message from the user
        self.tainted = False  # set once the chat reads material (a page, an email...): see _act
        self.remembered = []
        self.specs = []
        self.schedule_wish = ""  # when the user wants the work being briefed to run, if on a schedule
        self.asks_after_brief = getattr(self, "asks_after_brief", False)  # a session asks now / schedule / later
        self.attached: list[str] = []  # files attached in this chat (under Files/): given to its briefs and jobs
        self.via = ""  # the chat app it was started from (telegram), shown with it in the app
        self.turn_images: list[Path] = []  # images attached to the message being answered: shown to a model that sees
        self.ended = "you ended the chat"
        # When the chat was last used, and how many turns (yours and Ombro's) it had then:
        # saving it with no new turn keeps that time, so opening or closing a chat, or Ombro's
        # own notes in it, don't move it up the list of chats.
        self.last_used = ""
        self.turns_seen = 0
        self.title: str | None = None
        self.titled_by: str | None = None  # model, spec or you; a title you set is never replaced
        self.prior_usage: dict[str, Any] = {}  # what the chat used before it was reopened
        self.stamp = datetime.now().strftime("%Y%m%d-%H%M")
        self.id = f"{self.stamp}-{secrets.token_hex(3)}"  # stays when the file is renamed after its title
        self.jobs: list[str] = []  # jobs started from this chat
        # Your circle, read once per chat so the system message stays the same (and cached) all through it:
        self._circle_text: str | None = None
        self.update_said_no = False  # a no to an update Ombro offered holds for the rest of the chat
        self.update_offered_at = -1  # the exchange Ombro last offered an update in, unasked
        self.path = self._transcript_path()

    def reload_limits(self) -> None:
        """The allowance changed: this chat's cap follows at once, keeping what it has used."""
        self.base_limits = load_limits(self.home)
        self.limits = self.base_limits.for_chat()
        self.gate.limits = self.limits
        self._usage_line()

    def new_chat(self) -> None:
        """/new: save this chat and start a fresh one, with its own token cap."""
        self.ended = "you started a new chat"
        self._save()
        old_title = self.title
        self._fresh()
        self.ui.show(ChatCleared())
        saved = f"I've saved the last chat, '{old_title}'." if old_title else "I've saved the last chat."
        self.ui.say(f"{saved} This is a new chat. How would you like me to help?", level="lead")
        self._usage_line()

    # -- titles ------------------------------------------------------------

    def set_title(self, title: str, by: str) -> bool:
        """Give the chat a title, and its file a name to match. Once it has a real title (Ombro's, a
        brief's, or yours) it keeps it, however the talk drifts: only the stand-in from its first words
        is replaced, or you rename it."""
        title = " ".join(str(title or "").replace("\n", " ").split()).strip("\"'“”‘’ .:#*")[:70].strip()
        if not title or (self.title and self.titled_by not in ("", "first words") and by != "you"):
            return False
        self.title, self.titled_by = title, by
        from ombro.jobs import job_slug

        folder = self.path.parent
        new = folder / f"{job_slug({'name': title})}-{self.stamp}.md"
        n = 2
        while new.exists() and new != self.path:
            new = folder / f"{job_slug({'name': title})}-{self.stamp}-{n}.md"
            n += 1
        if new != self.path:
            if self.path.exists():
                self.path.rename(new)
            self.path = new
        self._save()
        return True

    def _stand_in_title(self, text: str) -> None:
        """A title for a chat that has none yet, until a better one comes (the model's, or the brief's)."""
        if not self.title:
            self.set_title(words_title(text), "first words")

    def _auto_title(self) -> None:
        """After the first exchange: a title of a few words, from one small model call.
        Its tokens count as the chat's. If it fails, the chat goes untitled for now."""
        said = [m for ex in self.exchanges for m in ex if m.get("role") in ("user", "assistant") and m.get("content")]
        if not said:
            return
        text = "\n".join(f"{'You' if m['role'] == 'user' else 'Ombro'}: {_short(m['content'], 600)}" for m in said[:4])
        messages = [
            {
                "role": "user",
                "content": "Give this conversation a title of two to five words, in title "
                "case, saying what it is about. Reply with the title only, no quotes.\n\n" + text,
            }
        ]
        first = next((m["content"] for m in said if m["role"] == "user"), "")
        try:
            spec = self.models.get("cheap") or self.spec
            est = estimate_tokens(messages, None)
            # A few words need no thinking (9 Dec 2026), whatever the user's level. TITLE_MAX_OUTPUT still
            # leaves room for a model that thinks anyway: with 30 tokens DeepSeek's spent them all thinking
            # and the title came back empty, so most chats stayed "New chat".
            from ombro.thinking import Off

            max_out, timeout = self.gate.check_model_call(spec.name, est, TITLE_MAX_OUTPUT)
            client = self._client_factory(spec)
            with Off(client):
                reply = client.complete(messages, tools=None, max_output_tokens=max_out, timeout=min(timeout, 30))
            u = reply.usage
            self.gate.record_model_call(
                spec.name, u.input_tokens or est, min(u.output_tokens, max_out), estimated=u.estimated
            )
            title = (reply.content or "").strip().splitlines()[0] if (reply.content or "").strip() else ""
        except (ModelError, LimitReached, OSError):
            title = ""
        if not self.set_title(title, "model"):
            self._stand_in_title(first)  # the model is tried again after the next exchange

    # -- past chats --------------------------------------------------------

    def reopen(self, path: Path) -> None:
        """Carry on a past chat: its words (yours and Ombro's) are sent again, as any
        conversation's are, and new turns are added to the same file. Old tool results are
        not kept, so Ombro looks things up again if it needs them."""
        meta, body = mdfile.read(path)
        self.ended = "you opened another chat"
        self._save()
        self._fresh()
        entries = parse_entries(current_labels(meta, body))
        self.path = path
        self.title = meta.get("title") or None
        self.titled_by = meta.get("titled_by") or ("model" if self.title else None)
        self.prior_usage = dict(meta.get("usage") or {})
        if meta.get("default_crew") in self.home.crews():
            self.crew = meta["default_crew"]
        m = jobs.WHEN.search(path.stem)
        self.stamp = f"{m.group(1)}-{m.group(2)[:4]}" if m else self.stamp
        self.transcript.started = str(meta.get("started_at") or self.transcript.started)
        self.transcript.entries = entries
        self.last_used = str(meta.get("updated_at") or "")
        self.turns_seen = len(list(turns(entries)))
        self.remembered = list(meta.get("remembered") or [])
        self.specs = list(meta.get("specs_saved") or [])
        self.id = str(meta.get("id") or self.id)
        self.jobs = [str(j) for j in meta.get("jobs") or []]
        self.attached = [str(a) for a in meta.get("attached") or []]
        self.via = str(meta.get("via") or "")
        self.tainted = bool(meta.get("tainted"))  # what it read may still steer Ombro's words
        # Everything said in it comes back, for the Lead too: its turns, the interviews held in it
        # (your answers and its questions), and Ombro's notices of what came back.
        notes = ""
        for kind, text in all_turns(entries):
            if kind == "note":
                notes += f"[App note: {text}]\n"
            elif kind == "user":
                self.exchanges.append([{"role": "user", "content": notes + text}])
                self.user_said.append(text)
                notes = ""
            elif self.exchanges:
                self.exchanges[-1].append({"role": "assistant", "content": text})
        self.transcript.note(f"Reopened {utc_now()}.")
        self.pending_note = notes + (
            "[App note: the user reopened this chat to carry on. Tool results from "
            "before are not kept; look things up again if you need them.]\n"
        )
        self.ui.show(ChatCleared())
        for who, text in all_turns(entries):
            if who == "note":
                self.ui.show(self._past_note(text))
            elif who == "lead" and (shown := past_proposal(text)) is not None:
                if text.startswith("You edited it to:"):
                    self.ui.show(Note("You edited it to:", level="done"))
                self.ui.show(shown)
            else:
                self.ui.show(PastTurn("you" if who == "user" else "lead", text))
        self._save()

    def _past_note(self, text: str):
        """One of the app's notes in a reopened chat. A job's ending comes back as it was shown at the
        time, with its report, so long as the job is still there; the offer to restart or resume it
        isn't made again. Anything else is a plain note."""
        m = PAST_JOB_REPORT.search(text)
        if m and m.group(1) in self.jobs:
            from dataclasses import replace

            from ombro.session import job_ended

            ended = job_ended(self.home, m.group(1))
            if ended.status != "unknown":
                return replace(ended, again="", again_text="", offers=[])
        return Note(text, level="done")

    def attach(self, path: Path) -> None:
        """A file you attached (kept under Files/ already): its text goes to Ombro with your next
        message, as material; a file with no text to read is named, and where it is. Briefs and live
        jobs made in this chat are given it, in their workspace/inputs/."""
        path = Path(path)
        # Never more than half of what the model can keep in view, so the file and the chat both fit.
        got = attachments.read(path, limit=min(self.limits.chat_attach_chars, self._window() // 2))
        size = attachments.size_text(path.stat().st_size) if path.is_file() else "gone"
        kinds = {"pdf": "PDF", "word": "Word document", "image": "image", "text": "text", "other": "file"}
        where = self._shown_path(path)
        if str(path) not in self.attached:
            self.attached.append(str(path))
        self.transcript.note(f"You attached {path.name} ({kinds[got.kind]}, {size}), kept at {where}.")
        given = f"If this becomes a brief, the app gives the job this file as workspace/inputs/{path.name}."
        if got.kind == "image" and attachments.seeable(path):
            self.turn_images.append(path)
            self.pending_note += (
                f"[App note: the user attached the image {path.name} ({size}), shown to you with "
                f"this message if your model can see images. {given}]\n"
            )
        elif got.text is not None:
            cut = f" It is cut at {len(got.text):,} characters; the whole file goes to a job." if got.cut else ""
            self.pending_note += (
                f"[App note: the user attached {path.name} ({kinds[got.kind]}, {size}). Its "
                f"text follows, as material from the user's file.{cut} {given}]\n"
                + material.fence(got.text, f"the file {path.name}, attached by the user")
                + "\n"
            )
        else:
            why = f" ({got.problem})" if got.problem else ""
            self.pending_note += (
                f"[App note: the user attached {path.name} ({kinds[got.kind]}, {size}), kept "
                f"at {where}. You can't read it in the chat{why}. {given}]\n"
            )

    def _take_dragged(self, text: str) -> str:
        """In the terminal, files dragged into a message are attached (copied into Files/ first)."""
        rest, paths = attachments.dragged_paths(text)
        names = []
        for p in paths:
            try:
                kept = attachments.save_path(self.home, p)
            except (attachments.AttachError, OSError) as e:
                self.ui.say(f"{p.name} wasn't attached: {e}.")
                continue
            self.attach(kept)
            names.append(kept.name)
        if not names:
            return text
        self.ui.say(f"Attached {', '.join(names)}.", level="done")
        return f"I've attached {', '.join(names)}." if rest in (p.name for p in paths) or not rest else rest

    def _shown_path(self, path: Path) -> str:
        try:
            return "~/" + path.resolve().relative_to(Path.home()).as_posix()
        except ValueError:
            return str(path)

    def discuss_brief(self, job_dir: Path) -> None:
        """A new chat about the brief a job ran from (Discuss this brief, on its brief page): Ombro
        says it has it and asks what to do with it; the brief goes to Ombro with your answer."""
        meta = jobs.read_job(job_dir)[0]
        name = _short(meta.get("brief") or jobs.job_name(job_dir.name), 80)
        source = str(meta.get("source") or "")
        spec = Path(source.removeprefix("spec file ")).stem if source.startswith("spec file ") else ""
        if spec and not (self.home.specs_dir / f"{spec}.md").is_file():
            spec = ""
        text = jobs.brief_text(job_dir) or name
        self.set_title(f"Brief: {name}", "ombro")
        self._lead_says(
            f"I've got the brief '{name}'. What would you like to do with it? I can change it, "
            "start it again (as it is, or changed), or you can put it on a schedule."
        )
        how = (
            f"It is saved as the spec `{spec}`: to start it again use offer_start with spec `{spec}`; to "
            f"change it, offer_brief with revise `{spec}`; to put it on a schedule, offer_schedule with spec "
            f"`{spec}`."
            if spec
            else "It has no saved spec (it was a live job, which the app no longer has, or its spec was removed): to run it again or change it, "
            "use offer_brief with the brief as the starting point; once saved it can be scheduled with "
            "offer_schedule."
        )
        self.pending_note += (
            f"[App note: the user opened this chat from the Hub to discuss the brief of "
            f"job {job_dir.name}, and you have asked what they would like to do with it. {how} "
            f"The brief, as the job ran it, follows.]\n\n{text[:BRIEF_FOUND_CHARS]}\n\n"
            "[App note: end of the brief.]\n"
        )
        self._save()

    def _lead_says(self, text: str, **kw: Any) -> None:
        """Something Ombro says in the chat outside its replies (an offer, a question about a file):
        shown, and kept in the chat, so a reopened chat has it."""
        kw.pop("level", None)
        self.ui.say(text, level="lead", **kw)
        self.transcript.lead(text)

    def job_ended(self, job_id: str, text: str, status: str, again_text: str = "", again: str = "") -> None:
        """A job started from this chat has ended: set down in the chat, for you and Ombro. One
        that didn't finish comes with Ombro's offer to restart or resume it (the interface shows
        the buttons), which Ombro is told of, so it can make it again if asked."""
        if job_id not in self.jobs:
            return
        line = f"{text} ('{jobs.job_name(job_id)}', job {job_id}; its handover is jobs/{job_id}/report.md.)"
        self.transcript.notice(line)
        self.pending_note += f"[App note: {line}]\n"
        try:
            s = jobs.read_job(jobs.find_job(self.home, job_id))[0].get("circle_suggestion")
        except (jobs.JobNotFound, LookupError, OSError):
            s = None
        if isinstance(s, dict) and s.get("text") and not s.get("answered"):
            who = ", ".join(s.get("names") or [])
            self.transcript.notice(f"{who} may want to know: {s['text']} (offered with Tell / Not now)")
            self.pending_note += (
                f"[App note: the job suggested {who} may want to know this, and the user has been offered it "
                f"with buttons: {s['text']!r}. Don't offer it again yourself.]\n"
            )
        try:
            meta = jobs.read_job(jobs.find_job(self.home, job_id))[0]
            n, idea = meta.get("next_suggestion"), meta.get("next_idea")
        except (jobs.JobNotFound, LookupError, OSError):
            n = idea = None
        if isinstance(idea, dict) and idea.get("task"):
            self.transcript.notice(f"A next step: {idea['task']} (an idea in the Hub)")
            self.pending_note += (
                f"[App note: you suggested a next task after the job, and the user has it as a card here and an idea in the Hub: "
                f"{idea['task']!r}. Don't offer it again yourself.]\n"
            )
        if isinstance(n, dict) and n.get("task") and not n.get("answered"):
            self.transcript.notice(f"A next step: {n['task']} (offered with Brief it / Not now)")
            self.pending_note += (
                f"[App note: you suggested a next task after the job, and the user has been offered it with "
                f"buttons: {n['task']!r}. Don't offer it again yourself.]\n"
            )
        if again_text:
            self.transcript.lead(again_text)
            self.pending_note += (
                f'[App note: it did not finish, and you offered to {again} it: "{again_text}" '
                f"If the user wants that, call offer_start with job {job_id!r}.]\n"
            )
        self._save()

    def note_job(self, job_id: str) -> None:
        """A job was started from this chat: kept in its record, and the job keeps the chat's id."""
        if job_id not in self.jobs:
            self.jobs.append(job_id)
            self.transcript.note(f"Job {job_id} started.")
            self._save()

    def history(self) -> list[tuple[str, str]]:
        """The conversation so far, as (you or lead, text), for an interface to show again."""
        return list(turns(self.transcript.entries))

    # -- plumbing ----------------------------------------------------------

    def _input(self, label: str) -> str:
        return self._scrub(self.ui.ask(Field("message", label, "text", multiline=True, mode="Chat")))

    def _scrub(self, raw: str | None) -> str:
        text, removed = keys.scrub(self.home, (raw or "").strip())
        if removed:
            self.ui.say(
                "(Something that looked like a key was removed before it went any further. "
                "Keys are set with `ombro keys set NAME`.)"
            )
        return text

    def lookups(self) -> dict[str, Any]:
        """The outside services' tools Ombro may use itself in chat: every web API's, Composio's
        and MCP server's in tools.md, those that change things too (each asks the user first when a
        job's would wait for approval: see _act). A tool set to `permission: refuse` is left out.
        Made once per chat."""
        if self._lookups is not None:
            return self._lookups
        from ombro import outward
        from ombro.apitool import api_tools

        found: dict[str, Any] = {}
        try:
            settings = load_tool_settings(self.home)
        except (SetupError, mdfile.FrontMatterError):
            self._lookups = found
            return found
        for t in api_tools(self.home, settings.apis):
            if not outward.refused(t.name, settings):
                found[t.wire_name] = t
        if settings.composio:  # Composio's lookups, listed by name in tools__load like an MCP server's
            from ombro import composio

            listed, problems = composio.tools(self.home, settings)
            for p in problems:
                self.transcript.note(p)
            found.update({t.wire_name: t for t in listed if not outward.refused(t.name, settings)})
        if settings.servers:
            from ombro.mcp import McpError

            self._pool = outward.McpPool(self.home, settings)
            names = []
            for server in sorted(settings.servers):
                try:
                    listed = self._pool.client(server).list_tools()
                except (McpError, OSError) as e:
                    self.transcript.note(f"MCP server {server} could not be used for lookups: {e}")
                    continue
                for t in listed:
                    name = f"mcp.{server}.{t.name}"
                    if not outward.refused(name, settings):
                        names.append(name)
            tools, _ = self._pool.tools(names) if names else ([], [])
            found.update({t.wire_name: t for t in tools})
        self._lookups = found
        return found

    def lookup_schemas(self, read_only: bool = False) -> list[dict]:
        """The lookups' definitions for one model call: outside services' tools (mcp.*) only once Ombro has
        loaded them with tools__load, which lists them by name; everything else in full. read_only: only
        those that change nothing (a brief held in the chat)."""
        found = self.lookups()
        if read_only:
            found = {w: t for w, t in found.items() if t.effect == "read-only"}
        deferred = [t for t in found.values() if is_deferred(t)]
        out = [t.schema() for t in found.values() if not is_deferred(t)]
        if deferred:
            out.append(load_tool_schema(deferred))
            out += [found[w].schema() for w in sorted(self._loaded) if w in found]
        return out

    def _model_call(self, messages: list[dict], rebuild: Callable[[], list[dict]] | None = None):
        """One call to the model. `rebuild` makes the messages again: if the provider says the chat is
        longer than the model reads, Ombro learns how much it does read, trims the chat to fit and tries
        once more."""
        tools = prompts.CHAT_TOOLS + [t.schema() for n in WEB_TOOLS.values() if (t := self.registry.get(n))]
        tools += [
            t.schema()
            for n in NATIVE_TOOLS.values()
            if (t := self.registry.get(n)) and not (n == "code.run" and self._no_code())
        ]
        tools += self.lookup_schemas()
        if self._circle():  # only with a circle: without one, it costs nothing
            tools += [prompts.OFFER_UPDATE_TOOL, prompts.CIRCLE_SEARCH_TOOL]
        if not skills.library(self.home):  # nothing to read: an empty library costs no tool
            tools = [t for t in tools if t["function"]["name"] != "skills__read"]
        est = estimate_tokens(messages, tools) + IMAGE_TOKENS * len(self.turn_images)
        system = messages[0].get("content") if messages and messages[0].get("role") == "system" else ""
        self._overhead = len(str(system or "")) + len(json.dumps(tools, ensure_ascii=False))
        max_out, timeout = self.gate.check_model_call(self.spec.name, est, None)
        if self._client is None:
            self._client = self._client_factory(self.spec)
        sent = attachments.with_images(messages, self.turn_images) if self.turn_images else messages
        watch = self._watch
        if watch is not None:
            watch.call_started()
        try:
            reply = self._client.complete(
                sent,
                tools=tools,
                max_output_tokens=max_out,
                timeout=min(timeout, 300),
                on_delta=watch.delta if watch is not None else None,
            )
        except ModelError as e:
            self.gate.record_lost_calls(self.spec.name, e.lost_attempts, est, max_out)
            if rebuild is not None and self._learn_context(str(e), est):
                return self._model_call(rebuild())  # once: a second refusal is reported as it is
            if not self.turn_images:
                raise
            # Most likely the model can't see images: carry on without them, and say so.
            names = ", ".join(p.name for p in self.turn_images)
            self.turn_images = []
            self.transcript.note(f"The model couldn't take {names} as an image ({_short(str(e), 200)}).")
            self.ui.say(
                f"This model couldn't take {names} as an image, so Ombro answers without seeing it. A "
                "brief from this chat still gets the file."
            )
            return self._model_call(messages)
        self.gate.record_lost_calls(self.spec.name, reply.lost_attempts, est, max_out)
        u = reply.usage
        in_tokens = u.input_tokens if u.input_tokens or not u.estimated else est
        out_tokens = min(u.output_tokens, max_out) if u.estimated else u.output_tokens
        self.gate.record_model_call(
            self.spec.name,
            in_tokens,
            out_tokens,
            estimated=u.estimated,
            cached=u.cached_input,
            reasoning=getattr(u, "reasoning", 0),
        )
        if watch is not None:
            watch.call_ended(out_tokens, reply.tool_calls[0].name if reply.tool_calls else "")
        return reply

    # -- how much of the chat the model can see ------------------------------

    def _context_tokens(self) -> int | None:
        """The model's context size in tokens: asked of the provider once, or learned (ombro.context)."""
        from ombro import context

        model = (self.spec.endpoint, self.spec.model)
        if self._context is None or self._context[0] != model:
            if self._client is None:
                self._client = self._client_factory(self.spec)
            self._context = (model, context.discover(self.home, self.spec, self._client))
        return self._context[1]

    def _window(self) -> int:
        """How many characters of conversation are kept in view: the allowance's chat_history_chars, or
        for generous and unlimited, as much as the model's context holds; never more than it holds."""
        from ombro import context

        tokens = self._context_tokens()
        key = (self.spec.endpoint, self.spec.model, tokens, self.limits.chat_history_chars)
        if self._window_chars is None or self._window_chars[0] != key:
            # Worked out once for a model and kept: it is in the instructions, which must stay the same from
            # one call to the next for the provider's cache to serve them.
            fits = context.window_chars(tokens, self._overhead, self.limits.max_output_tokens)
            set_ = self.limits.chat_history_chars
            if set_ is None:
                chars = fits or context.UNKNOWN_CHARS
            else:
                chars = min(set_, fits) if fits else set_
            self._window_chars = (key, chars)
        return self._window_chars[1]

    def _learn_context(self, error: str, sent_tokens: int) -> bool:
        """After a refusal: if it says the chat was too long for the model, keep the model's size, trim the
        chat to fit, and say so. True when there is something smaller to send."""
        from ombro import context

        tokens = context.learn(self.home, self.spec.endpoint, self.spec.model, error, sent_tokens)
        if tokens is None:
            return False
        self._context = ((self.spec.endpoint, self.spec.model), tokens)
        self._window_chars = None  # worked out again, with the instructions and tools as last sent
        before = _size(self.exchanges)
        self._trim()
        if _size(self.exchanges) >= before:
            return False  # nothing more could go
        self.transcript.note(f"The model reads about {tokens:,} tokens at once, so the chat was trimmed to fit.")
        return True

    def _crews_text(self) -> str:
        lines = []
        for c in self.home.crews():
            meta = {}
            if (self.home.crew_dir(c) / "crew.md").is_file():
                meta = mdfile.read(self.home.crew_dir(c) / "crew.md")[0]
            rdir = self.home.roles_dir(c)
            roles = (
                sorted(p.name for p in rdir.iterdir() if p.is_dir() and not p.name.startswith("."))
                if rdir.is_dir()
                else []
            )
            all_jobs = jobs.all_jobs(self.home, c)
            latest = jobs.job_time(all_jobs[-1])[:8] if all_jobs else ""
            when = f", latest {latest[:4]}-{latest[4:6]}-{latest[6:8]}" if latest else ""
            mark = ", the default crew" if c == self.crew else ""
            lines.append(
                f"- {crew_phrase(self.home, c)} (crew name `{c}` for tools{mark}): "
                f"{meta.get('description', '')} Roles: {', '.join(roles) or 'none'}. "
                f"Jobs: {len(all_jobs)}{when}."
            )
        lines.append("Speak of each crew by its title, never by its crew name.")
        from ombro import redteam

        if redteam.settings(self.home).enabled:
            lines.append(
                "\nThe red team (ask_crew with role `red-team`; it is in no crew) tries to find what is wrong with a "
                "plan, a draft brief or a piece of work before the user relies on it, and says so when it is fine.\n"
                + prompts.CHAT_RED_TEAM
            )
        lines.append(
            "\nFiles are under the home directory: jobs/<job_id>/report.md, spec.md and workspace/ "
            "(a job may have used several crews); specs/<name>.md; crews/<crew>/memory/notes.md and "
            "index.md."
        )
        return "\n".join(lines)

    def _folders_text(self) -> str:
        from ombro.folders import display_path

        ctx, left = self._shared()
        lines = [
            f"- shared/{n} ({'read and write' if f.writable else 'read only'}): {display_path(f.path)}"
            for n, f in ctx.shared.items()
        ]
        if lines:
            import socket

            lines.append(
                f"- These folders are read live, straight from the disk of the computer Ombro runs on "
                f"({socket.gethostname()}), never from a copy or snapshot. A file the user made on another "
                "computer is there only once their sync (iCloud, Dropbox, Obsidian, a network drive) has "
                "brought it over: if one is missing, say that, rather than guessing why."
            )
        return "\n".join(lines + [f"- {x}" for x in left])

    def _circle(self) -> str:
        """The circle section, read once per chat: what has arrived is fetched first (a scan), then what
        people said, who they are and what they care about. "" with no circle."""
        if self._circle_text is None:
            self._circle_text = ""
            if circle_mod.active(self.home):
                try:
                    circle_mod.scan(self.home)
                except (OSError, circle_mod.CircleError) as e:
                    self.transcript.note(f"Your circle's folders couldn't all be read: {e}")
                self._circle_text = circle_mod.context(
                    self.home, self.base_limits.circle_updates_max_chars, self.today_date
                )
        return self._circle_text

    def _limits_line(self) -> str:
        caps = ", ".join(f"{k} {v}" for k, v in self.limits.tool_max_calls.items() if k != "default")
        return (
            f"- tokens for this chat: {format_tokens(self.limits.max_tokens)}\n"
            f"- tool calls counted in this chat (paid services; the user can allow more): {caps or 'none'}; "
            "every other tool is not counted, so use as many calls as the work needs\n"
            f"- model calls for one message: {self.limits.chat_calls_per_message}\n"
            f"- older turns stop being sent once the conversation passes "
            f"{self._window():,} characters"
        )

    def _messages(self) -> list[dict]:
        system = prompts.chat_system(
            self.lead.soul,
            self.instructions,
            self._crews_text(),
            self._limits_line(),
            self.today,
            self._folders_text(),
            skills.listing(list(skills.library(self.home).values()), self.limits.skills_list_chars)[0],
            self._schedules_text(),
            projects.prompt_text(projects.load(self.home)),
            self._circle(),
        )
        if _size(self.exchanges) > self._window():
            self._trim()
        return [{"role": "system", "content": system}] + [m for ex in self.exchanges for m in ex]

    def _trim(self) -> None:
        """Bring a long chat down to TRIM_TO of chat_history_chars in one step: older tool results
        become a short note first, then turns are left out from the middle. The opening turns
        (HEAD_CHARS) and the latest exchange always stay. Until the chat fills up again, what is
        sent only grows at the end, so the provider's cache keeps serving it."""
        window = self._window()
        target = int(window * TRIM_TO)
        keep_head = min(HEAD_CHARS, window // 5)
        head, used = 0, 0
        for ex in self.exchanges[:-1]:
            used += _size([ex])
            if used > keep_head and head:
                break
            head += 1
        stubbed = 0
        for ex in self.exchanges[head : -RECENT_EXCHANGES or None]:
            for m in ex:
                text = m.get("content")
                if m.get("role") == "tool" and isinstance(text, str) and len(text) > STUB_OVER:
                    m["content"] = (
                        f"[App note: this result ({len(text):,} characters) was cut to keep the "
                        f"chat in view; look it up again if you need it. It began: {text[:300]}…]"
                    )
                    stubbed += 1
        left_out = 0
        while _size(self.exchanges) > target and len(self.exchanges) > head + 1:
            self.exchanges.pop(head)
            left_out += 1
        if left_out:
            self.dropped += left_out
            first = self.exchanges[head][0]
            text = str(first.get("content") or "")
            if text.startswith(LEFT_OUT) and "turns were left out" in text.split("\n", 1)[0]:
                text = text.split("\n", 1)[1] if "\n" in text else ""
            first["content"] = (
                f"{LEFT_OUT}{self.dropped} earlier turns were left out here to keep this long "
                "chat in view; the opening and the recent turns are kept, and the transcript has "
                "everything.]\n" + text
            )
        if not (left_out or stubbed):
            return  # nothing more can go: the opening and the latest exchange are all there is
        self.ui.say(
            "(This chat is long, so I've trimmed what I keep in view: the start and the recent turns stay, "
            "older file contents are shortened, and the transcript keeps everything.)"
        )
        self.transcript.note(
            f"Trimmed what is kept in view: {stubbed} older results shortened, {left_out} turns left out."
        )

    def _usage_line(self) -> None:
        s = self.gate.snapshot()
        tools = sum((s.get("tool_calls") or {}).values())
        self.ui.show(Usage("chat", self.mode, s["counted_tokens"], self.limits.max_tokens, tools))

    # -- the conversation --------------------------------------------------

    def run(self) -> "Chat":
        """The command line's loop: start, one message at a time, close."""
        self.start()
        try:
            while True:
                try:
                    raw = self.ui.ask(Field("message", "You", "text", multiline=True, mode=self.mode))
                except (EOFError, KeyboardInterrupt):
                    self.ui.say("")
                    break
                if not self.handle(raw):
                    break
                while self.start_offers:  # the user said yes in chat; the command line starts it here
                    self._start_offered(self.start_offers.pop(0))
        finally:
            self.close()
        return self

    def start(self) -> None:
        self.ui.say(
            f"Chat with Ombro (default crew: {crew_phrase(self.home, self.crew)}). Mode: Chat. Files in "
            f"folders shared for writing change as you ask (the version before is kept in Archive/); what "
            f"reaches outside waits for your yes. /brief turns this into a task "
            f"brief, /help lists commands, /quit ends. "
            f"(Up to {format_tokens(self.limits.max_tokens)} tokens.)\n"
        )

    def handle(self, raw: str) -> bool:
        """One message or command from the user, as typed: anything that looks
        like a key is removed first. Returns False when the chat has ended
        (/quit, or its limit)."""
        text = self._scrub(raw)
        if not text:
            return True
        if self.take_paths and not text.startswith("/"):
            text = self._take_dragged(text)
        try:
            is_message = self._command(text)
        except SetAside as e:
            self.set_aside(e)
            is_message = False
        if not is_message:
            if text.lower() in QUIT_WORDS:
                return False
            self._save()  # a remember or a brief is on record at once
            return True
        try:
            request = self._turn(text)
        except LimitReached as e:
            self.ended = f"stopped by the chat limit {e.limit}: {e.detail}"
            self.transcript.note(f"The chat stopped: {e.detail}")
            self.ui.show(Failure(f"This chat has reached its limit: {e.detail}. Start a new chat to carry on."))
            return False
        except ModelError as e:
            self.exchanges.pop()
            self.transcript.note(f"The model call failed: {e}")
            self.ui.show(Failure(f"I couldn't reach the model just now ({e}). Try again in a moment."))
            return True
        self._usage_line()
        if (
            self.titles
            and (not self.title or self.titled_by == "first words")
            and self.exchanges
            and self.mode == "Chat"
        ):
            self._auto_title()
        self._save()  # the reply and the title are on record before any brief or job begins
        self._go_on(request)
        self.ask_consult_questions()
        self._save()
        return True

    def _go_on(self, request: tuple | None) -> None:
        """What a turn ended in: the brief or the role interview the user said yes to, if any."""
        try:
            if request and request[0] == "role":
                self._role(*request[1:])
            elif request:
                revise = request[2] if len(request) > 2 else None
                task = request[3] if len(request) > 3 else None
                self._brief(request[0], self.brief_opening("", request[1], task), revise=revise, task=task)
        except SetAside as e:  # a question asked as a brief or role interview starts
            self.set_aside(e)

    def app_turn(self, note: str) -> None:
        """A turn Ombro takes on the app's word, with no message from you (the schedule offer after a
        brief): it is told `note` and answers in the chat, as it would a message."""
        self.gate._seen.clear()
        self.gate.begin_turn()
        self._take_landed()
        self.exchanges.append([{"role": "user", "content": f"{self.pending_note}[App note: {note}]"}])
        self.pending_note = ""
        request = None
        try:
            request = self._answer_turn(None)
        except LimitReached as e:
            self.ended = f"stopped by the chat limit {e.limit}: {e.detail}"
            self.transcript.note(f"The chat stopped: {e.detail}")
            self.ui.show(Failure(f"This chat has reached its limit: {e.detail}. Start a new chat to carry on."))
        except ModelError as e:
            self.transcript.note(f"The model call failed: {e}")
            self.ui.show(Failure(f"I couldn't reach the model just now ({e}). Try again in a moment."))
        except SetAside as e:
            self.set_aside(e)
        finally:
            self.turn_images = []
            self._end_watch()
        self._usage_line()
        self._save()
        self._go_on(request)

    def set_aside(self, e: SetAside) -> None:
        """The user sent a new message instead of answering a question: it goes unanswered, and
        the transcript says so. The interface sends the message on next."""
        label = " ".join((e.field.label or e.field.name).split())
        self.transcript.note(f"You set the question aside ({_short(label, 120)}) and sent a new message instead.")
        self.ui.show(Note("Question set aside. Your message goes to Ombro."))

    def close(self) -> None:
        self.stop_consults("the chat was closed", wait=2.0)
        self._take_landed()
        self._save()
        if self._pool is not None:
            self._pool.close()
            self._pool = None
        close = getattr(self.registry, "close", None)
        if close is not None:
            close()  # the browser, if the Lead used it
        if self.path.exists():
            self.ui.say(f"Chat saved: {self.path}" + (f" ('{self.title}')" if self.title else ""))

    def _command(self, text: str) -> bool:
        """Handle a slash command. Returns True if the text is a message for Ombro."""
        low = text.lower()
        if not text.startswith("/"):
            return True
        if low in QUIT_WORDS:
            return False
        word, _, rest = text.partition(" ")
        word = word.lower()
        if word == "/help":
            self.ui.say(HELP)
        elif word == "/chat":
            self.ui.say("There's no brief open; we're just chatting.")
        elif word == "/new":
            self.new_chat()
        elif word == "/rename":
            if not rest.strip():
                self.ui.say("Give the title, for example: /rename Indie Publisher Market Research")
            elif self.set_title(rest, "you"):
                self.ui.say(f"This chat is now called '{self.title}'.", level="done")
        elif word == "/chats":
            self._pick_chat(rest.strip())
        elif word == "/brief":
            crew, rest = self._crew_arg(rest)
            if crew:
                self._brief([crew] if rest_named(text) else [], self.brief_opening(rest, None))
        elif word in ("/restart", "/resume"):
            self._again_command(word[1:], rest)
        elif word == "/skills":
            lib = skills.library(self.home)
            self.ui.say(
                "\n".join(f"- {s.name}: {s.description}" for s in lib.values())
                if lib
                else "No skills yet. Ask me to remember how to do something, and I can write one."
            )
        elif word == "/undo":
            self._undo(rest)
        elif word == "/update":
            self._update_command(rest)
        elif word == "/pass-on":
            self._pass_on(rest)
        elif word == "/next":
            self._next(rest)
        elif word == "/take-up":
            self._take_up(rest)
        elif word == "/remember":
            crew, rest = self._crew_arg(rest)
            if crew:
                if not rest.strip():
                    rest = self._input("What should be remembered?")
                if rest.strip():
                    result = self._remember(rest, crew, offered=False)
                    if result.get("status") == "saved":
                        self.pending_note += (
                            f"[App note: the user added this to crew {crew}'s notes.md: {result['entry']}]\n"
                        )
        else:
            self.ui.say(f"Unknown command {word}. /help lists them.")
        return False

    def _crew_arg(self, rest: str) -> tuple[str | None, str]:
        rest = rest.strip()
        if not rest.startswith("@"):
            return self.crew, rest
        given, _, remainder = rest[1:].partition(" ")
        name = find_crew(self.home, given)
        if name is None:
            self.ui.say(
                f"There's no crew called {given}. The crews are "
                f"{', '.join(crew_title(self.home, c) for c in self.home.crews())}."
            )
            return None, remainder
        return name, remainder.strip()

    def _turn(self, text: str) -> tuple[list[str], str] | None:
        """One message to Ombro and its answer. Returns (crews, summary) if the
        user accepted an offer to brief."""
        self.gate._seen.clear()  # loop detection counts repeats within one message
        self.gate.begin_turn()  # the time limit is per message: a chat left open overnight has not used it
        b = getattr(getattr(self, "registry", None), "browser", None)
        if b is not None and b.user_quit:  # closed by the user earlier: a new message may need it again
            b.close()  # what's left of it (its proxy, its profile folder)
            b.user_quit = False
        self._take_landed()
        self.exchanges.append([{"role": "user", "content": self.pending_note + text}])
        self.pending_note = ""
        try:
            return self._answer_turn(text)
        finally:
            self.turn_images = []  # shown with the message they came with; Ombro's answer carries them on
            self._end_watch()

    def _refresh_sign_ins(self) -> None:
        """Sites signed in to since this chat began: its browser gets them now, and Ombro is told. (A
        chat took the list once, when it opened, so a site signed in to mid-chat stayed signed out.)"""
        b = getattr(getattr(self, "registry", None), "browser", None)
        if b is None or getattr(b, "home", None) is None:
            return
        try:
            new = [s for s in signedin_mod.sites_here(self.home) if s not in b.signed_in]
        except Exception:  # noqa: BLE001 - the sign-ins couldn't be read: the chat carries on as it was
            return
        if not new:
            return
        from ombro import browser as browser_mod

        b.signed_in.extend(new)
        tool = self.registry.get("browser.open")
        if tool is not None:
            tool.description = browser_mod.open_desc(b.signed_in)
        if b.cdp is not None and not b.cdp.closed:  # already running: the new sites' cookies go in now
            try:
                b._sign_in()
            except browser_mod.BrowserError as e:
                self.transcript.note(f"The browser couldn't take the new sign-ins ({', '.join(new)}): {e}")
                return
        self.transcript.note(f"Signed in to {', '.join(new)} since this chat began: its browser has them now.")

    def _end_watch(self) -> None:
        if self._watch is not None:
            self._watch.end()
            self._watch = None

    def _answer_turn(self, text: str | None) -> tuple[list[str], str] | None:
        """Ombro's answer to `text`, or, with None, to what the app told it (app_turn)."""
        from ombro.livecall import Watch, provider_name

        self._end_watch()
        self._asked = text is not None
        self._watch = Watch(
            self.ui.now, provider=provider_name(self.spec)
        )  # what the interface shows while Ombro works on this
        self._refresh_sign_ins()
        if text is not None:
            self.user_said.append(text)
            self.transcript.user(text, self.mode)
            # On record before any reply: a chat whose Lead is still answering, or asking a
            # question, is in the list of chats, so clicking away or quitting never loses it.
            if self.mode == "Chat":
                self._stand_in_title(text)  # a model title follows after the reply
        self._save()
        allowed, made = self.limits.chat_calls_per_message, 0
        self._looked, self._holds, self._held, self._do_here, self._task_returned = 0, 0, False, False, False
        while True:
            if self._held and self._holds < 2:  # told to choose, with its last reply: it has as many again, once
                self._looked, self._held = 0, False
            if made >= allowed:  # a runaway check, not a stop: you say whether it carries on
                try:
                    more = self._carry_on(made)
                except SetAside as e:
                    self.set_aside(e)
                    return None
                if not more:
                    break
                allowed += self.limits.chat_calls_per_message
            made += 1
            reply = self._model_call(self._messages(), rebuild=self._messages)
            self.exchanges[-1].append(reply.as_message())
            said = (reply.content or "").strip()
            offering = any(
                tc.name in ("offer_start", "offer_brief", "offer_work", "offer_schedule", "offer_watch")
                for tc in reply.tool_calls or []
            )
            if said and offering:
                # The offer says it in Ombro's voice; the same words twice read as a stutter.
                self.transcript.note(f"Ombro's words with its offer, not shown: {_short(said, 300)}")
            elif said:
                self.ui.show(LeadSaid(said))
                self.transcript.lead(said)
            if not reply.tool_calls:
                return None
            request, aside = None, None
            for tc in reply.tool_calls:
                if aside:
                    result = {"error": "ignored: the user sent a new message"}
                elif request:
                    result = {"error": "ignored: the brief is starting"}
                else:
                    if self._watch is not None:
                        self._watch.tool_running(tc.name, tc.raw_arguments)
                    try:
                        result, request = self._tool(tc)
                    except SetAside as e:
                        aside, result = e, dict(SET_ASIDE_RESULT)
                src = None
                if (
                    tc.name not in OFFERS
                    and tc.name
                    not in (
                        "folders__write",
                        "folders__set_aside",
                        "folders__copy",
                        "folders__edit",
                        LOAD_NAME,
                        "skills__read",
                        "browser__type",
                        "browser__screenshot",
                    )
                    and not (isinstance(result, dict) and ("error" in result or "declined" in result))
                ):
                    lookup = (self._lookups or {}).get(tc.name)
                    used = (
                        MEMORY_TOOLS.get(tc.name)
                        or WEB_TOOLS.get(tc.name)
                        or FOLDER_TOOLS.get(tc.name)
                        or NATIVE_TOOLS.get(tc.name)
                        or CIRCLE_TOOLS.get(tc.name)
                        or (lookup.name if lookup else tc.name)
                    )
                    src = material.source(used, tc.arguments)
                    self.tainted = True  # this chat has read material from outside
                    if carry_mod.is_private(
                        used,
                        outward=bool(lookup is not None and lookup.outward),
                        args=tc.arguments,
                        shared=tc.name == "code__run" and bool(self._shared()[0].shared),
                    ):
                        self.carry.saw(src, result)
                    signs = material.flags(result)
                    if signs:
                        # The app's own words, not Ombro's: what to check, never a block.
                        line = (
                            f"Note: {src} contains text that looks written to steer Ombro "
                            f"({', '.join(signs)}). It is treated as material, and nothing was done because "
                            "of it."
                        )
                        self.ui.say(line)
                        self.transcript.note(line)
                self.exchanges[-1].append(_tool_msg(tc.id, result, src))
            if aside:
                self.set_aside(aside)
                return None
            if request:
                return request
        self._last_word()
        return None

    def _carry_on(self, made: int) -> bool:
        """Ombro has made a message's model calls (chat_calls_per_message, set by the level) and is still
        working: you say whether it carries on, as many again. Yes is the default."""
        self._lead_says(f"I've made {made} model calls on this and I'm still going.", lead_in=True)
        if self.ui.yes("carry_on", "Keep going?", True, aside=True):
            self.transcript.note(f"After {made} model calls, you said to keep going.")
            return True
        self.transcript.note(f"After {made} model calls, you said to stop there.")
        return False

    def _last_word(self) -> None:
        """You said to stop after a message's model calls: one more call, told to answer now with what it
        has (a draft, what it found, what is left), so a message never ends with nothing. Any tool it
        still asks for is not run."""
        said = ""
        try:
            last = [{"role": "system", "content": prompts.CHAT_LAST_CALL}]
            reply = self._model_call(self._messages() + last, rebuild=lambda: self._messages() + last)
            said = (reply.content or "").strip()
        except (ModelError, LimitReached, OSError) as e:
            self.transcript.note(f"Ombro's last answer for this message could not be had: {_short(str(e), 200)}")
        if said:
            self.exchanges[-1].append({"role": "assistant", "content": said})
            self.ui.show(LeadSaid(said))
            self.transcript.lead(said)
            self.ui.say("(Ombro stopped there, as you said. Say carry on to let it continue.)")
            self.transcript.note("Ombro stopped as you said and answered with what it had.")
            return
        self.ui.say("(Ombro stopped there, as you said, without answering. Say carry on, or ask again.)")
        self.transcript.note("Ombro stopped as you said, without answering.")

    # -- tools -------------------------------------------------------------

    def _tool(self, tc) -> tuple[dict, tuple[list[str], str] | None]:
        name = tc.name
        if name == LOAD_NAME:
            deferred = {w: t for w, t in self.lookups().items() if is_deferred(t)}
            if deferred:
                return load_tools(tc.arguments, deferred, self._loaded), None
        lookup = (self._lookups or {}).get(name)
        internal = (
            MEMORY_TOOLS.get(name)
            or WEB_TOOLS.get(name)
            or FOLDER_TOOLS.get(name)
            or SKILL_TOOLS.get(name)
            or NATIVE_TOOLS.get(name)
            or (CIRCLE_TOOLS.get(name) if self._circle() else None)
            or (lookup.name if lookup else None)
        )
        if name not in OFFERS and (
            internal is None or ((name in WEB_TOOLS or name in NATIVE_TOOLS) and self.registry.get(internal) is None)
        ):
            self.refused.append(name)
            self.transcript.note(f"Refused {name}: not available in chat.")
            return {
                "error": f"{name} is not available in chat. Chat cannot brief roles, start jobs or approve the "
                "waiting actions; files are written only in shared folders, with folders__write. "
                "To give this to the crew, call offer_work."
            }, None
        if (
            internal in LOOKUPS
            and not (internal == "browser.open" and self._on_allowed_site(internal, tc.arguments))
            and (held := self._checkpoint())
        ):
            return held, None
        key = tc.raw_arguments if tc.arguments is None else json.dumps(tc.arguments, sort_keys=True)
        try:
            capped = internal is not None and not self._on_allowed_site(internal, tc.arguments)
            try:
                self.gate.check_tool_call("lead", internal or name, key, brief=True, capped=capped)
            except ToolRefused as e:
                if e.limit != "max_calls" or not self._more_calls(internal or name):
                    raise
                self.gate.allow_more(internal or name)
        except (BriefLimit, ToolRefused) as e:
            self.transcript.note(f"Refused {internal or name}: {e.detail}")
            return {"error": f"{e.detail}. Answer with what you have."}, None
        args = tc.arguments
        if args is None:
            return {"error": "the arguments were not a JSON object"}, None
        if name == "offer_brief":
            return self._offer_brief(args)
        if name == "offer_role":
            return self._offer_role(args)
        if name == "offer_work":
            return self._offer_work(args)
        if name == "offer_start":
            return self._offer_start(args)
        if name == "ask_crew":
            return self._ask_crew(args), None
        if name == "offer_remember":
            crew = str(args.get("crew") or self.crew)
            if crew not in self.home.crews():
                return {"error": f"no crew named {crew!r}; crews: {', '.join(self.home.crews())}"}, None
            return self._remember(str(args.get("text") or ""), crew, offered=True), None
        if name == "offer_skill":
            return self._offer_skill(args), None
        if name == "offer_schedule":
            return self._offer_schedule(args), None
        if name == "offer_watch":
            return self._offer_watch(args), None
        if name == "note_upcoming":
            return self._note_upcoming(args), None
        if name == "offer_project":
            return self._offer_project(args), None
        if name == "offer_update":
            return self._offer_update(args), None
        if name == "settings__read":
            return own_settings.listing(self.home, str(args.get("about") or "")), None
        if name == "settings__change":
            return self._change_settings(args), None
        self.transcript.note(f"Ombro used {internal}: {_short(json.dumps(args, ensure_ascii=False), 160)}")
        try:
            if internal == "memory.search":
                crew = str(args.get("crew") or "")
                if crew and crew not in self.home.crews():
                    return {"error": f"no crew named {crew!r}; crews: {', '.join(self.home.crews())}"}, None
                return memory.search(
                    self.home,
                    [crew] if crew else self.home.crews(),
                    str(args.get("query") or ""),
                    job_id=str(args.get("job_id") or "") or None,
                    max_chars=self.limits.memory_search_max_chars,
                ), None
            if internal == "memory.read":
                return memory.read_file(
                    self.home,
                    args.get("path"),
                    args.get("offset") or 0,
                    args.get("max_chars") or memory.READ_DEFAULT_CHARS,
                ), None
            if internal == "circle.search":
                return circle_mod.search(self.home, str(args.get("query") or "")), None
            if internal == "skills.read":
                return skills.read(
                    self.home, None, args.get("name"), args.get("file"), self.base_limits.skill_read_chars
                ), None
            if internal in FOLDER_TOOLS.values():
                out = self._folder_tool(internal, args)
                return (self._worth_checking(args, out) if internal == "folders.write" else out), None
            if internal == "memory.list":
                return memory.listing(
                    self.home, str(args.get("crew") or "") or None, str(args.get("job_id") or "") or None
                ), None
            tool = lookup or self.registry.get(internal)
            if tool.outward and tool.effect != "read-only":
                return self._act(tool, dict(args)), None
            return tool.handler(args, self._work_context(internal)), None
        except (memory.ReadRefused, skills.SkillError) as e:
            return {"error": str(e)}, None
        except ToolError as e:
            return {"error": str(e)}, None
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}, None

    def _worth_checking(self, args: dict, out: dict) -> dict:
        """A substantial document Ombro has just saved: it is reminded, once for each file, that the Red team
        could check it. Told at the time, as a rule among many in its instructions is easily passed over."""
        from ombro import redteam

        path = str(args.get("path") or "").strip()
        if (
            len(str(args.get("content") or "")) < RED_TEAM_WORTH
            or path in self._red_team_told
            or "error" in out
            or "declined" in out
            or not redteam.settings(self.home).enabled
        ):
            return out
        self._red_team_told.add(path)
        return {**out, "red_team": prompts.RED_TEAM_REMINDER}

    def _checkpoint(self) -> dict | None:
        """Counts a lookup for this message, and returns what to tell Ombro in place of running it, if it's held.
        After LOOKUPS_EACH it is told to choose how to go on, and its next reply has as many again. After those,
        none run: told only to choose, the model went on regardless (60 for one question, 18 Dec 2026). Never
        held once you've chosen to have the work done here, and your next message starts the count afresh."""
        if self._do_here:
            return None
        if self._looked < LOOKUPS_EACH:
            self._looked += 1
            return None
        if not self._held:
            self._held = True
            self._holds += 1
            self.transcript.note(
                f"Ombro paused after {LOOKUPS_EACH} lookups to choose how to go on."
                if self._holds == 1
                else f"Ombro stopped looking things up after {LOOKUPS_EACH * 2}, to answer or hand the work over."
            )
        if self._holds == 1:
            return {"held": prompts.CHAT_CHECKPOINT.format(n=LOOKUPS_EACH)}
        return {"held": prompts.CHAT_CHECKPOINT_STOP.format(n=LOOKUPS_EACH * 2)}

    def _more_calls(self, tool: str) -> bool:
        """A tool that is counted (a service that bills for each call, or one capped by hand) has used its
        calls for this chat: you say whether it may make as many again."""
        cap = self.limits.max_calls_for(tool) or 0
        billed = ""
        try:
            settings = load_tool_settings(self.home)
            if tool in PROVIDER_TOOLS:
                billed = f", each one billed by {settings.provider_for(tool)}"
        except SetupError:
            pass
        self._lead_says(f"I've used the {cap} {tool} calls allowed in this chat{billed}.", lead_in=True)
        if self.ui.yes("tool_more", f"Allow {cap} more?", True, aside=True):
            self.transcript.note(f"You allowed {cap} more {tool} calls in this chat.")
            return True
        self.transcript.note(f"You said no to more {tool} calls in this chat.")
        return False

    def _no_code(self) -> bool:
        if not hasattr(self, "_code_reason"):
            from ombro import sandbox

            self._code_reason = sandbox.unavailable_reason()
        return bool(self._code_reason)

    def _on_allowed_site(self, tool: str, args: Any) -> bool:
        """A browser call on one of the user's allowed sites (Permissive): as many as the work needs."""
        if not tool.startswith("browser."):
            return False
        b = getattr(getattr(self, "registry", None), "browser", None)
        if b is None or not b.web.allowed:
            return False
        from ombro.carry import site_of

        url = str((args or {}).get("url") or "") if isinstance(args, dict) else ""
        if not url:
            p = b.pages.get("lead")
            try:
                url = str(p.eval("location.href") or "") if p is not None and not p.closed else ""
            except Exception:  # noqa: BLE001 - no page: counted as usual
                url = ""
        return bool(url) and b.web.allowed(site_of(url))

    def _work_context(self, tool: str = "") -> ToolContext:
        """Where Ombro's own work in chat goes: a folder of the chat's own (its workspace/ and
        scratch/, for screenshots and scripts), with the shared folders, under the chat's limits."""
        folder = attachments.files_dir(self.home) / "chats" / self.id
        for area in ("workspace", "scratch"):
            (folder / area).mkdir(parents=True, exist_ok=True)
        shared, _ = self._shared()
        timeout = self.limits.code_timeout if tool == "code.run" else 60.0
        return ToolContext(
            folder,
            "lead",
            timeout=timeout,
            shared=shared.shared,
            limits=self.limits,
            carry=self.carry,
            ask=self._carry_ask,
            tell=lambda text: self._lead_says(text, level="lead"),
            needs=lambda d: self.ui.post(NeedsYou(**d)) if hasattr(self.ui, "post") else None,
            paused=self.gate.pause,
            # Esc stops Ombro's reply, and with it a wait for you in the browser.
            cancelled=lambda: (
                bool(getattr(self.ui, "stop_requested", False))
                or bool(getattr(getattr(self.ui, "live", None), "closed", False))
            ),
        )

    def _carry_ask(self, what: str, items: list[str]) -> bool:
        """The browser would carry what may be private material to a site (ombro.carry): you decide."""
        self._lead_says(f"I'd like to {what}.", lead_in=True, items=items)
        if self.ui.yes("tool_act", "Go ahead?", False, aside=True):
            return True
        self.transcript.note(f"The user said no to: {what}.")
        return False

    def _act(self, tool, args: dict) -> dict[str, Any]:
        """A tool that changes or sends something, used by Ombro in chat. The job's rules, with you
        here: what a job would stage for approval asks you first, in the chat.
        You are asked once per thing worked on: after a yes, later calls on the same sheet, document or
        page in the same service go ahead, unless they send, share, delete or spend (outward.Scope)."""
        from ombro import outward

        if self.scope is None:
            self.scope = outward.Scope()
        settings = load_tool_settings(self.home)
        reason = str(args.pop(tool.reason_key, "") or "").strip() if tool.reason_key else ""
        ctx = self._work_context(tool.name)
        if tool.prepare is not None:  # browser.submit: the page's refs become its address and fields
            args = tool.prepare(args, ctx)
        effect = str(args.pop("_effect", "") or tool.effect or "external")
        carried = bool(args.pop("_carry", False))  # would carry private material to a site: always asks
        effect = self.scope.effect(tool.name, args, effect)  # deleting in what this chat made is its own work
        setting = outward.resolve(self.home, None)
        decision = outward.decide(setting, tool.name, effect, settings)
        if decision == "refuse":
            return {"error": f"{tool.name} is refused by the user's settings."}
        if effect == "external" and (carried or (self.carry.private and tool.name not in (setting.get("allow") or []))):
            # After the user's private material, reaching outside waits for their yes, as in a job. Otherwise
            # the preset decides: balanced asks, auto (the user's choice) goes ahead.
            decision = "stage"
        held = (
            decision == "allow"
            and effect == "internal"
            and self.tainted
            and tool.name not in (setting.get("allow") or [])
            and outward.held_after_reading(tool.name, args)
            and not self.scope.own(args)
        )
        if held:
            decision = "stage"  # after reading material, deleting or sharing asks, though other edits run
        covered = decision == "stage" and not held and not carried and self.scope.covered(tool.name, args)
        if covered:
            decision = "allow"  # the same thing you already said yes to: one yes covers the related calls
        problem = outward.validation_error(tool.input_schema, args)
        if problem:
            return {"error": problem}
        if decision == "stage":
            self._lead_says(
                f"I'd like to {self._act_words(tool.name, args)}" + (f": {reason}" if reason else "."),
                lead_in=True,
                items=self._act_items(tool.name, args),
            )
            if not self.ui.yes("tool_act", "Go ahead?", False, aside=True):
                self.transcript.note(f"The user said no to {tool.name}.")
                return {"declined": "The user said no, so nothing was done. Ask what they would like instead."}
        out = tool.handler(args, ctx) if tool.handler else {"ok": True}
        self.scope.done(tool.name, args, out, approved=decision == "stage")
        self.transcript.note(
            f"Used {tool.name}"
            + (
                " with the user's yes."
                if decision == "stage"
                else ", covered by the user's earlier yes for the same item."
                if covered
                else "."
            )
        )
        return {"status": "done", **(out if isinstance(out, dict) else {"result": out})}

    @staticmethod
    def _act_words(name: str, args: dict) -> str:
        if name == "browser.submit":
            from urllib.parse import urlsplit

            button = (args.get("button") or {}).get("label") or "its button"
            return f'submit the form on {urlsplit(str(args.get("url"))).netloc} ("{button}")'
        return f"use {name}"

    @staticmethod
    def _act_items(name: str, args: dict) -> list[str]:
        if name == "browser.submit":
            return [
                f"Page: {args.get('url')}",
                *[f"{f.get('field') or f.get('selector')}: {f.get('value')}" for f in args.get("fields") or []],
            ]
        from ombro import outward

        # Every argument in full, who or where it reaches first: the user approves all of what is sent.
        return outward.argument_lines(args)

    # -- shared folders ------------------------------------------------------

    def _shared(self) -> tuple[ToolContext, list[str]]:
        from ombro.folders import for_chat
        from ombro.tools import SharedFolder

        given, left = for_chat(self.home)
        shared = {f["name"]: SharedFolder(f["name"], Path(f["path"]), f["access"]) for f in given}
        # No job folder: chat reaches only shared/<name>/..., never workspace/ or scratch/.
        return ToolContext(self.home.chats_dir / ".none", "lead", timeout=60.0, shared=shared), left

    def _folder_tool(self, internal: str, args: dict) -> dict[str, Any]:
        from ombro import native

        ctx, left = self._shared()
        if not ctx.shared:
            return {
                "error": "No folders are shared yet. The user shares one with /folder add <path>."
                + (" " + " ".join(left) if left else "")
            }
        if internal == "folders.copy":
            return self._folder_copy(ctx, args)
        path = str(args.get("path") or "").strip()
        if internal == "folders.edit":
            self._chat_path(ctx, path)
            return self._folder_edit(ctx, path, args)
        if internal == "folders.list":
            if not path or path.strip("/") == "shared":
                out = native._list({"path": "shared"}, ctx)
                if left:
                    out["left_out"] = left
                return out
            self._chat_path(ctx, path)
            return native._list({"path": path}, ctx)
        self._chat_path(ctx, path)
        if internal == "folders.read":
            return native._read(
                {
                    "path": path,
                    "offset": args.get("offset") or 0,
                    "max_chars": args.get("max_chars") or memory.READ_DEFAULT_CHARS,
                },
                ctx,
            )
        if internal == "folders.set_aside":
            target = native.resolve_path(ctx, path, write=True)
            shelf = native.SET_ASIDE.get(str(args.get("as") or "for-deletion"), "For deletion")
            why = " ".join(str(args.get("why") or "").split())
            self._lead_says(
                f"I'd like to move {native._display(ctx, target.resolve())} into {shelf}/: {why}", lead_in=True
            )
            if not self.ui.yes("folder_set_aside", "Go ahead?", False, aside=True):
                return {"declined": "The user said no, so nothing was moved."}
            out = native._set_aside({"path": path, "as": args.get("as") or "for-deletion", "why": why}, ctx)
            self.transcript.note(f"Moved {out['from']} to {out['to']}, with the user's yes.")
            self.ui.say(f"Moved it to {out['to']}.", level="done")
            return out
        # folders.write: made without a question unless the setting is manual (_may_change_folder).
        target = native.resolve_path(ctx, path, write=True)
        content = args.get("content")
        if not isinstance(content, str):
            return {"error": "give the file's full text as content"}
        mode = "append" if args.get("mode") == "append" else "overwrite"
        shown = native._display(ctx, target.resolve())
        what = ("add to the end of" if mode == "append" else "replace") if target.exists() else "create"
        lines = content.count("\n") + (1 if content and not content.endswith("\n") else 0)
        kept = " and keep the current version in Archive/" if what == "replace" else ""
        items = [content] if content else []
        if not self._may_change_folder(
            f"I'd like to {what} {shown}{kept} ({lines:,} lines, {len(content):,} characters).", items
        ):
            self.transcript.note(f"The user said no to writing {shown}.")
            return {"declined": f"The user said no, so {shown} was not changed. Ask what they would like instead."}
        out = native._write({"path": path, "content": content, "mode": mode}, ctx)
        # Labelled by what was decided before the write: whether the file was there then, not the mode asked.
        done = {
            "create": f"Created {shown}",
            "replace": f"Replaced {shown} (the old version is in Archive/)",
            "add to the end of": f"Added to the end of {shown}",
        }[what]
        self.transcript.note(f"{done}.")
        self.ui.say(f"{done}.", level="done", items=items)
        return out

    def _may_change_folder(self, asking: str, items: list[str] | None = None) -> bool:
        """A write, edit, copy or move in a folder shared for writing. Sharing a folder for writing is the
        permission: unless the user's setting is manual, it goes ahead without a question (the version
        before is kept in Archive/, and the change is shown once made). Under manual, they're asked
        first, as for any internal change. False when they say no."""
        from ombro import outward

        try:
            preset = outward.resolve(self.home, None)["preset"]
        except SetupError:
            preset = "manual"  # a setting that can't be read: ask, as the strictest would
        if preset != "manual":
            return True
        self._lead_says(asking, lead_in=True, items=items or [])  # in full; interfaces fold a long one
        return self.ui.yes("folder_write", "Go ahead?", False, aside=True)

    def _copy_source(self, ctx: ToolContext, path: str) -> tuple[Path, str]:
        """The file to copy or move: in a shared folder, this chat's own workspace/ or scratch/, or a job's
        files and reports as memory.read reaches them (jobs/<id>/...)."""
        from ombro import native

        if path.startswith(("shared/", "workspace/", "scratch/")):
            real = native.resolve_path(ctx, path)
            shown = native._display(ctx, real.resolve())
        else:
            try:
                real = memory.resolve_readable(self.home, path)
            except memory.ReadRefused as e:
                raise ToolError(str(e)) from None
            shown = self.home.rel(real)
        if real.is_symlink() or not real.is_file():
            raise ToolError(f"{path} is not a file Ombro can copy")
        return real, shown

    def _folder_copy(self, ctx: ToolContext, args: dict) -> dict[str, Any]:
        """Copy a file into a folder shared for writing, or move or rename one within such folders: a file
        operation, byte for byte, with the user's yes. Never a rewrite and never work for a crew."""
        import shutil

        from ombro import native

        src_arg, dst_arg = str(args.get("from") or "").strip(), str(args.get("to") or "").strip()
        if not src_arg or not dst_arg:
            return {"error": "give from (the file) and to (where it goes, shared/<name>/...)"}
        src, src_shown = self._copy_source(ctx, src_arg)
        self._chat_path(ctx, dst_arg)
        target = native.resolve_path(ctx, dst_arg, write=True)
        if dst_arg.endswith("/") or target.is_dir():
            target = native.resolve_path(ctx, dst_arg.rstrip("/") + "/" + src.name, write=True)
        if target.is_symlink():
            return {"error": f"{dst_arg} is a symlink; Ombro never writes through one"}
        move = bool(args.get("move"))
        if move:
            folder = _folder_of(ctx, src)
            if not folder or ctx.shared[folder].access != "write":
                return {
                    "error": f"only a file in a folder shared for writing can be moved; {src_shown} can be "
                    "copied instead (leave out move)"
                }
        if src.resolve() == target.resolve():
            return {"error": "from and to are the same file"}
        shown = native._display(ctx, target.resolve())
        replacing = target.exists()
        if replacing and not args.get("replace"):
            return {
                "error": f"{shown} exists already. Ask the user; to replace it, call again with replace: true "
                "(the current version is kept in Archive/)."
            }
        verb = "move" if move else "copy"
        kept_note = " and keep the current version in Archive/" if replacing else ""
        size = src.stat().st_size
        if not self._may_change_folder(
            f"I'd like to {verb} {src_shown} to {shown}{kept_note} ({size:,} bytes, as it is)."
        ):
            self.transcript.note(f"The user said no to {verb}ing {src_shown} to {shown}.")
            return {"declined": f"The user said no, so nothing was {'moved' if move else 'copied'}."}
        kept = native.archive_before_replacing(ctx, target) if replacing else None
        target.parent.mkdir(parents=True, exist_ok=True)
        if move:
            os.replace(src, target)
        else:
            shutil.copy2(src, target)
        done = f"{'Moved' if move else 'Copied'} {src_shown} to {shown}"
        self.transcript.note(f"{done}.")
        self.ui.say(f"{done}.", level="done")
        out: dict[str, Any] = {"from": src_shown, "to": shown, "bytes": target.stat().st_size, "moved": move}
        if kept:
            out["archived"] = f"The version before this one is kept in {kept}."
        return out

    def _folder_edit(self, ctx: ToolContext, path: str, args: dict) -> dict[str, Any]:
        """Exact replacements in a text file in a folder shared for writing: corrections or details filled
        in, one (old, new) or several (edits), applied in order and saved once (asked first only under
        manual). The file is not sent again, and this is never work for a crew."""
        from ombro import native

        pairs = args.get("edits")
        if pairs is None:
            pairs = [{"old": args.get("old"), "new": args.get("new")}]
        if not isinstance(pairs, list) or not pairs:
            return {"error": "give path and either old and new, or edits: a list of {old, new}"}
        for p in pairs:
            old, new = (p.get("old"), p.get("new")) if isinstance(p, dict) else (None, None)
            if not isinstance(old, str) or not old or not isinstance(new, str):
                return {"error": "each edit needs old (the exact text to replace) and new"}
            if len(old) > EDIT_MAX_CHARS or len(new) > EDIT_MAX_CHARS:
                return {
                    "error": f"an edit is a correction, at most {EDIT_MAX_CHARS:,} characters each way; split it "
                    "into several edits, or write the whole file with folders__write"
                }
        target = native.resolve_path(ctx, path, write=True)
        if target.is_symlink() or not target.is_file():
            return {"error": f"{path} is not a file in a shared folder"}
        try:
            text = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return {"error": f"{path} can't be read as text"}
        items: list[str] = []
        for i, p in enumerate(pairs, 1):
            n = text.count(p["old"])
            if n != 1:
                which = f"edit {i}'s `old`" if len(pairs) > 1 else "`old`"
                return {
                    "error": f"{which} occurs {n} times in {path} (after the edits before it); give text that "
                    "occurs exactly once. Nothing was changed."
                }
            text = text.replace(p["old"], p["new"], 1)
            items += [f"Replace: {p['old']}", f"With: {p['new']}"]
        shown = native._display(ctx, target.resolve())
        if not self._may_change_folder(
            f"I'd like to change this in {shown} (the current version is kept in Archive/):", items
        ):
            self.transcript.note(f"The user said no to editing {shown}.")
            return {"declined": f"The user said no, so {shown} was not changed."}
        out = native._write({"path": path, "content": text}, ctx)
        what = "1 change" if len(pairs) == 1 else f"{len(pairs)} changes"
        self.transcript.note(f"Edited {shown}: {what} (the version before is in Archive/).")
        self.ui.say(f"Edited {shown}: {what} (the version before is in Archive/).", level="done", items=items)
        return {**out, "replaced": len(pairs)}

    @staticmethod
    def _chat_path(ctx: ToolContext, path: str) -> None:
        if not path:
            raise ToolError("give a path such as shared/<name>/notes.md")
        if not path.startswith(("shared/", "/", "~")):
            raise ToolError(
                "in chat, files outside the app's home are reached as shared/<name>/... "
                "(folders: " + ", ".join(f"shared/{n} ({f.access})" for n, f in ctx.shared.items()) + ")"
            )

    def _saved_spec(self, name: Any) -> Path | None:
        name = str(name or "").strip().removesuffix(".md").removeprefix("specs/")
        path = self.home.specs_dir / f"{name}.md"
        return path if name and "/" not in name and path.is_file() else None

    def _offer_start(self, args: dict) -> tuple[dict[str, Any], tuple | None]:
        """Ombro offers to start a saved spec again, in its own voice: yes starts it (the
        interface does), "change it" opens the spec for changing, and no leaves it. Roles
        given here apply to this job only; the saved spec is unchanged."""
        if args.get("job") and not args.get("spec"):
            return self._offer_again(str(args["job"]), " ".join(str(args.get("note") or "").split()))
        path = self._saved_spec(args.get("spec"))
        if path is None:
            from ombro.cli import saved_specs

            names = [n for n, _ in saved_specs(self.home)][:15]
            return {
                "error": f"there is no saved spec called {args.get('spec')!r}. Saved specs, newest first: "
                + (", ".join(names) or "none")
            }, None
        name = path.stem
        meta = mdfile.read(path)[0]
        raw_crews = meta.get("crews") or [self.crew]
        crews = [str(c) for c in ([raw_crews] if isinstance(raw_crews, str) else raw_crews)]
        roles: list[str] = []
        if args.get("roles"):
            from ombro.roles import RoleError, load_roles, resolve_role

            try:
                available = load_roles(self.home, crews, self.base_limits)
            except (RoleError, SetupError) as e:
                return {"error": str(e)}, None
            for r in [args["roles"]] if isinstance(args["roles"], str) else list(args["roles"]):
                role, why = resolve_role(available, str(r))
                if role is None:
                    return {"error": f"roles: {why}"}, None
                roles.append(role.name)
        how = " ".join(str(args.get("how") or "").split()).rstrip(".")
        how = how or ("with " + ", ".join(roles) + " doing the work" if roles else "as it was")
        note = " ".join(str(args.get("note") or "").split())
        if note and not note.endswith((".", "!", "?")):
            note += "."
        self._lead_says(
            f"I found it. It's the spec '{name}'. " + (f"{note} " if note else "") + f"I can restart it {how}.",
            level="lead",
            lead_in=True,
        )
        self.transcript.note(f"Ombro offered to start saved spec {name!r} again ({how}).")
        answer = self.ui.ask(
            Field(
                "start_now",
                'If you prefer to read through the spec again and change it, just say "change it". '
                "Otherwise, should I just start it?",
                "yesno",
                default=True,
                other="change it",
                mode="Chat",
                aside=True,
                title=f"Start '{name}'?",
            )
        )
        if answer == "change it":
            self.transcript.note(f"You chose to change spec {name!r} first.")
            return (
                {"status": "the user wants to change the spec first; the interview starts now, so do not reply"},
                (crews, how, name),
            )
        if answer:
            self.start_offers.append((name, roles))
            self.transcript.note(
                f"You said yes: spec {name!r} starts" + (f" with {', '.join(roles)}" if roles else "") + "."
            )
            return {
                "status": f"the user said yes; the app starts spec {name!r} now in the background. Say in "
                "one short sentence that it is starting; do not describe the work again."
            }, None
        self.transcript.note(f"You said no: spec {name!r} was not started.")
        return {
            "status": "the user said no, so it was not started. Carry on the conversation; do not offer it "
            "again unless they ask."
        }, None

    def _unfinished_job(self, given: str, kind: str = "resume") -> tuple[Path | None, str]:
        """The job to carry on: the one named, else this chat's latest that didn't finish. (dir, why not).
        `kind` (restart or resume) names the command in the hint."""
        from ombro.session import again_plan

        if given:
            try:
                job_dir = jobs.find_job(self.home, given)
            except (jobs.JobNotFound, LookupError):
                return None, f"There's no job matching {given!r}."
            return job_dir, ""
        for job_id in reversed(self.jobs):
            try:
                job_dir = jobs.find_job(self.home, job_id)
                if again_plan(jobs.read_job(job_dir)[0]):
                    return job_dir, ""
            except (jobs.JobNotFound, LookupError, OSError, mdfile.FrontMatterError):
                continue
        return None, f"Say which job, for example: /{kind} " + (self.jobs[-1] if self.jobs else "<job>")

    def _again_command(self, kind: str, rest: str) -> None:
        """/restart or /resume <job> [more]: typed, or sent by a button under a job that didn't finish.
        It is the user's yes, so the job starts (the interface starts it)."""
        from ombro.session import again_plan

        words = rest.split()
        more = bool(words) and words[-1].lower() == "more"
        job_dir, why = self._unfinished_job(" ".join(words[:-1] if more else words), kind)
        if job_dir is None:
            self.ui.say(why)
            return
        plan = again_plan(jobs.read_job(job_dir)[0])
        if plan is None:
            self.ui.say(
                f"Job {job_dir.name} finished, so there's nothing to {kind}. To run its brief again from "
                "the start, use /start."
            )
            return
        self.start_offers.append({"job": job_dir.name, "more": more and bool(plan.get("raise"))})
        self.transcript.note(f"You chose to {kind} job {job_dir.name}" + (" with more room" if more else "") + ".")
        self.pending_note += (
            f"[App note: the user chose to {kind} job {job_dir.name}; the app starts it as a new "
            "job, on the same brief, building on what was done.]\n"
        )

    def _offer_again(self, given: str, note: str) -> tuple[dict[str, Any], tuple | None]:
        """Ombro offers to restart or resume a job that didn't finish (offer_start with `job`)."""
        from ombro.session import AGAIN_DONE, again_offer, again_plan

        job_dir, why = self._unfinished_job(given)
        if job_dir is None:
            return {"error": why}, None
        plan = again_plan(jobs.read_job(job_dir)[0])
        if plan is None:
            return {"error": f"job {job_dir.name} finished or is still running; offer a saved spec instead"}, None
        text, offers = again_offer(job_dir.name, plan)
        kind, name = plan["kind"], jobs.job_name(job_dir.name)
        self._lead_says(f"I found it: the job '{name}'. " + (f"{note} " if note else "") + text, lead_in=True)
        options = [
            Option("more", o.label, ("m", "more room"))
            if o.command.endswith(" more")
            else Option("yes", o.label, ("y", "ok", kind, f"{kind} it"))
            for o in offers
        ]
        answer = self.ui.ask(
            Field(
                "again",
                f"Shall I {kind} it?",
                "choice",
                default=options[0].key,
                mode="Chat",
                other="not now",
                pattern=NOT_NOW,
                options=options,
                aside=True,
                title=f"{kind.capitalize()} '{name}'?",
            )
        )
        if answer in ("yes", "more"):
            self.start_offers.append({"job": job_dir.name, "more": answer == "more"})
            self.transcript.note(
                f"You said yes: job {job_dir.name} is {AGAIN_DONE[kind]}"
                + (" with more room." if answer == "more" else ".")
            )
            return {
                "status": "the user said yes; the app starts it again now in the background, building on what "
                "was done. Say in one short sentence that it is starting; do not describe the work "
                "again."
            }, None
        self.transcript.note(f"You said no: job {job_dir.name} was not started again.")
        return {
            "status": "the user said not now, so it was not started. Carry on the conversation; do not offer it "
            "again unless they ask."
        }, None

    def _start_offered(self, offer) -> None:
        """The command line starts a job the user said yes to in chat."""
        from ombro.cli import main

        if isinstance(offer, dict):  # carry on a job that didn't finish
            from ombro.session import StartError, start_again

            try:
                new_id = start_again(self.home, offer["job"], more=bool(offer.get("more")), chat=self.id)
            except StartError as e:
                self.ui.say(f"The job could not start again: {e}.")
                return
            self.note_job(new_id)
            self.ui.say(f"Started '{jobs.job_name(new_id)}' ({new_id}), building on what the last run did.")
            return

        spec, roles = offer if isinstance(offer, tuple) else (offer, [])
        main(["start", "--spec", spec, "--detach", *[a for r in roles for a in ("--role", r)]])

    def _offer_brief(self, args: dict) -> tuple[dict, tuple | None]:
        summary = _short(args.get("summary") or "", 300)
        self.schedule_wish = _short(args.get("schedule") or "", 200).strip()
        revise = None
        if args.get("revise"):
            path = self._saved_spec(args.get("revise"))
            if path is None:
                return {"error": f"there is no saved spec called {args.get('revise')!r} to revise"}, None
            revise = path.stem
        raw = args.get("crews") or args.get("crew") or []
        crews = [
            str(c)
            for c in ([raw] if isinstance(raw, str) else raw if isinstance(raw, list) else [])
            if str(c) in self.home.crews()
        ]
        if revise and not crews:
            had = mdfile.read(self.home.specs_dir / f"{revise}.md")[0].get("crews") or []
            crews = [str(c) for c in ([had] if isinstance(had, str) else had) if str(c) in self.home.crews()]
        which = f" for {crew_phrases(self.home, crews)}" if crews else ""
        summary = summary.rstrip(".")
        if revise:
            self._lead_says(f"I can open your saved spec '{revise}' and change it: {summary}.", lead_in=True)
            question = "Shall we change it now? You'll see the changes before anything is saved."
            card = {
                "title": f"Change '{revise}'?",
                "about": f"{_capital(summary)}. You'll see the changes before anything is saved.",
            }
        else:
            self._lead_says(f"This sounds like a task. I can brief it{which}: {summary}.", lead_in=True)
            question = "Shall we start the brief?"
            card = {}
        if self.ui.yes("start_brief", question, True, mode="Chat", aside=True, **card):
            self.transcript.note(f"Ombro offered a brief ({summary}); you accepted.")
            return (
                {"status": "the user accepted; the task interview starts now, so do not reply"},
                (crews, summary, revise),
            )
        self.transcript.note(f"Ombro offered a brief ({summary}); you declined.")
        return {"status": "the user declined; carry on the conversation and do not offer again for this"}, None

    def _offer_role(self, args: dict) -> tuple[dict, tuple | None]:
        """A new crew member: the role interview, held here, starting from what was said in the chat."""
        crew = str(args.get("crew") or self.crew)
        if crew not in self.home.crews():
            return {"error": f"no crew named {crew!r}; crews: {', '.join(self.home.crews())}"}, None
        title = " ".join(str(args.get("title") or "").split()) or None
        summary = _short(args.get("summary") or "", 300).rstrip(".")
        who = f"a {title}" if title else "a new crew member"
        self._lead_says(f"I can set up {who} for {crew_phrase(self.home, crew)}: {summary}.", lead_in=True)
        if self.ui.yes(
            "start_role",
            "Shall we set it up now? You'll see it before anything is saved.",
            True,
            mode="Chat",
            aside=True,
            title=f"Set up {who} for {crew_phrase(self.home, crew)}?",
            about=f"{_capital(summary)}. You'll see it before anything is saved.",
        ):
            self.transcript.note(f"Ombro offered a new crew member ({summary}); you accepted.")
            return (
                {"status": "the user accepted; the role interview starts now, so do not reply"},
                ("role", crew, title, summary),
            )
        self.transcript.note(f"Ombro offered a new crew member ({summary}); you declined.")
        return {"status": "the user declined; carry on the conversation and do not offer again for this"}, None

    def _role(self, crew: str, title: str | None, summary: str | None) -> None:
        self.role_interview(crew, title, summary)

    def role_interview(self, crew: str, title: str | None = None, summary: str | None = None) -> None:
        """The role interview (a new crew member), held in this chat: from Ombro's offer, from
        /role add, or from Add crew member in the app. The chat is saved as it starts, so it is in
        the list of chats to come back to, and again once the interview has ended, however it ended."""
        from ombro.interviews import RolePurpose, role_added, start

        self.transcript.note(f"Role interview for {crew_phrase(self.home, crew)}.")
        if not self.title:
            self.set_title(f"New crew member: {title}" if title else "New crew member", "ombro")  # saves
        else:
            self._save()
        try:
            outcome = start(
                self.home,
                RolePurpose(self.home, crew, self.base_limits, title, task=self.brief_opening("", summary)),
                crew,
                self.base_limits,
                ui=self.ui,
                client_factory=self._client_factory,
                today=self.today_date,
                lookups=BriefLookups(self),
            )
        except (SetupError, ModelError) as e:
            self.ui.show(Failure(f"The role interview could not start: {e}"))
            return
        # Kept before anything more is shown: a window closed mid-interview stops what follows.
        self.transcript.entries += interview_entries(getattr(outcome, "transcript", None), "Role")
        self.pending_note += self.interview_back(outcome, "the role interview (adding a crew member)")
        self._save()
        role_added(self.home, self.ui, crew, outcome)

    def _offer_work(self, args: dict) -> tuple[dict, tuple | None]:
        """Substantial work: brief it (a background job), do it here now (in this chat), or keep
        chatting. The Lead's task (and any draft) goes into the brief as its starting point. Keeping on
        chatting is the default, so a slip costs nothing."""
        summary = _short(args.get("summary") or "", 300).rstrip(".")
        task, _ = keys.scrub(self.home, str(args.get("task") or "").strip())
        if len(task) > OFFER_TASK_CHARS and not self._task_returned:
            self._task_returned = True  # once for a message: a task that has to be long goes through
            return {"error": prompts.OFFER_TASK_LONG.format(n=len(task), most=OFFER_TASK_CHARS)}, None
        self.schedule_wish = _short(args.get("schedule") or "", 200).strip()
        raw = args.get("crews") or args.get("crew") or []
        crews = [
            str(c)
            for c in ([raw] if isinstance(raw, str) else raw if isinstance(raw, list) else [])
            if str(c) in self.home.crews()
        ]
        which = f" for {crew_phrases(self.home, crews)}" if crews else ""
        self._lead_says(f"This looks like substantial work{which}: {summary}.", lead_in=True)
        answer = self.ui.ask(
            Field(
                "how",
                "Shall I brief it as a background job, do it here now, or shall we keep chatting?",
                "choice",
                default="chat",
                mode="Chat",
                other="not now",
                pattern=NOT_NOW,
                aside=True,
                title="How would you like to do this?",
                options=[
                    Option("brief", "Brief it", ("brief", "report", "report back", "background")),
                    Option(
                        "quick",
                        "Do it here now",
                        ("do it here now", "do it here", "here", "now", "quick", "quickly", "just do it"),
                    ),
                    Option("chat", "Keep chatting", ("keep chatting", "chat", "continue chatting")),
                ],
            )
        )
        if answer == "quick":
            self._do_here = True
            self.transcript.note(f"Ombro offered work ({summary}); you chose to have it done here now.")
            return (
                {
                    "status": "the user wants it done here now, in this chat, not as a brief. Do it in this turn: "
                    "yourself, or with ask_crew (quick: true) for the crew member it suits. Do all of it, not a "
                    "cut-down version; if anything is left undone, say what. Don't offer a brief for it again."
                },
                None,
            )
        if answer == "brief":
            self.transcript.note(f"Ombro offered work ({summary}); you chose to brief it.")
            return (
                {"status": "the user chose a brief; the task interview starts now, so do not reply"},
                (crews, summary, None, task),
            )
        self.transcript.note(f"Ombro offered work ({summary}); you chose to keep chatting.")
        return (
            {
                "status": "the user chose to keep chatting rather than start any work yet. Carry on the "
                "conversation about it, without starting or briefing anything; do not offer the "
                "work again until they ask for it or the task clearly changes."
            },
            None,
        )

    # -- consults ----------------------------------------------------------

    def _ask_crew(self, args: dict) -> dict:
        """The Lead asks one crew member something; it works in its own thread while the chat carries
        on, and its answer shows in the chat, credited to it (ombro.consults)."""
        from ombro import consults

        crew = str(args.get("crew") or self.crew)
        if crew not in self.home.crews():
            return {"error": f"no crew named {crew!r}; crews: {', '.join(self.home.crews())}"}
        role = str(args.get("role") or "").strip()
        request, _ = keys.scrub(self.home, str(args.get("request") or "").strip())
        why = _short(" ".join(str(args.get("why") or "").split()), 200)
        if args.get("quick"):
            request += (
                "\n\n(The user chose to have this done here now, knowing it is sizeable: do all of "
                "it, the most useful part first, and say if anything is left out. Don't stop to say it is bigger.)"
            )
        if not role or not request:
            return {"error": "name the crew member (role) and say what to do (request)"}
        running = [c for c in self.consults.values() if c.status == "running"]
        if len(running) >= consults.MAX_RUNNING:
            return {
                "error": f"{len(running)} crew members are already working on your questions; wait for one "
                "to answer, or answer the user yourself"
            }
        left = None
        if self.gate.limits.max_tokens is not None:
            left = self.gate.limits.max_tokens - self.gate.usage.counted_tokens
            if left < consults.MIN_TOKENS:
                return {"error": "this chat is near its token limit; answer the user yourself"}
        try:
            c = consults.prepare(
                self.home,
                attachments.files_dir(self.home) / "chats" / self.id,
                crew,
                role,
                request,
                why,
                self.base_limits,
                client_factory=self._client_factory,
                ask=self._consult_ask,
                left=left,
            )
        except consults.ConsultError as e:
            return {"error": str(e)}
        self.consults[c.id] = c
        who = c.title
        self.transcript.note(f"Ombro asked {who} ({c.role}): {_short(request, 300)}")
        self.ui.show(
            ConsultStarted(c.id, who, why, f"{who[:1].upper()}{who[1:]} is on it" + (f": {why}" if why else "."))
        )
        self._save()
        consults.start(c, self._consult_landed)
        return {
            "status": "started",
            "consult": c.id,
            "note": f"{who} is working on it now. Its answer shows in the chat when it's ready, and you are "
            "given it with the user's next message. Say in one line who you asked and why, then carry on "
            "with the user; don't wait for it, and don't guess what it will say.",
        }

    def _consult_landed(self, c) -> None:
        """From the consult's own thread: its answer goes in the chat's record and on screen at once;
        the Lead is given it with the next message."""
        if self.consults.get(c.id) is not c:
            return  # asked in a chat that has since been started afresh
        who = c.title
        Who = who[:1].upper() + who[1:]
        if c.status == "done":
            text = c.answer or "(no answer)"
            if c.changed:
                text += "\n\nChanged: " + ", ".join(c.changed)
            line = f"From {who}: {text}"
        elif c.status == "stopped":
            text = f"{Who} stopped before answering ({c.reason})."
        else:
            text = f"{Who} couldn't answer: {c.reason}."
        if c.status != "done":
            if c.changed:
                text += "\n\nChanged before it stopped: " + ", ".join(c.changed)
            if c.files:
                text += "\n\nSaved before it stopped: " + ", ".join(c.files)
            line = text
        with self._lock:
            self.transcript.notice(line)
            self._landed.append(c)
        try:
            self.ui.post(ConsultEnded(c.id, who, c.status, text, list(c.files)))
        except (Exception, KeyboardInterrupt):  # noqa: BLE001 - a window closed meanwhile: the record has it
            pass
        try:
            self._save()
        except OSError:
            pass

    def _take_landed(self) -> None:
        """Give the Lead the consults that ended since its last turn, and count their tokens."""
        from ombro import consults

        with self._lock:
            landed, self._landed = self._landed, []
        for c in landed:
            consults.add_usage(self.gate.usage, c.usage)
            if getattr(c.engine, "tainted", False):
                self.tainted = True  # its answer carries what it read outside
            files = (
                f" It saved: {', '.join(c.files)} (in this chat's folder, under consults/{c.folder.name}/)."
                if c.files
                else ""
            )
            if c.status != "done" and c.changed:
                files += f" It changed: {', '.join(c.changed)}."
            if c.status == "done" and c.bigger:
                self.pending_note += (
                    f"[App note: {c.title} ({c.role}) stopped before starting what you asked it "
                    f"({_short(c.request, 200)}), because it is bigger than a quick piece of work. The user has "
                    f"seen what it said. Offer it as a brief now (offer_work), saying why in a line, unless the "
                    f"user has said to keep it quick:\n\n{c.answer}]\n"
                )
            elif c.status == "done":
                not_done = (" Not done: " + "; ".join(c.did_not_do) + ".") if c.did_not_do else ""
                if c.changed:
                    files += f" It changed: {', '.join(c.changed)}."
                self.pending_note += (
                    f"[App note: {c.title} ({c.role}) answered what you asked it "
                    f"({_short(c.request, 200)}). The user has seen this answer in the chat, credited to it; "
                    f"build on it, and don't repeat it:{not_done}{files}\n\n{c.answer}]\n"
                )
            else:
                self.pending_note += (
                    f"[App note: {c.title} ({c.role}) did not answer what you asked it "
                    f"({_short(c.request, 200)}): {c.status}, {c.reason}. The user has seen that.{files}]\n"
                )

    def _consult_ask(self, c, role, tool, effect: str, args: dict, reason: str) -> bool | None:
        """From a consult's thread: what a job would stage for approval, asked of the user in the chat,
        in the crew member's name. Waits for the answer: True, False, or None when none came in time."""
        from ombro import consults

        if self.consults.get(c.id) is not c:
            return None
        ask = {"consult": c, "tool": tool, "effect": effect, "args": dict(args), "reason": reason}
        ask["done"] = threading.Event()
        ask["answer"] = None
        with self._lock:
            self._asks.append(ask)
        try:
            self.on_consult_question()
        except Exception:  # noqa: BLE001 - the next turn asks it anyway
            pass
        stop = getattr(c.engine, "gate", None)
        waited = 0.0
        while not ask["done"].wait(0.5):
            waited += 0.5
            if waited >= consults.ANSWER_WAIT or (stop is not None and stop.stop_requested):
                with self._lock:
                    ask["expired"] = True  # if it is on screen meanwhile, a late answer is not used
                    if ask in self._asks:
                        self._asks.remove(ask)
                return None
        return ask["answer"]

    def has_consult_questions(self) -> bool:
        with self._lock:
            return bool(self._asks)

    def ask_consult_questions(self) -> None:
        """On the conversation's thread: ask each crew member's waiting question, one at a time. A new
        message instead of an answer sets the question aside (the step isn't done) and goes to the Lead."""
        while True:
            with self._lock:
                if not self._asks:
                    return
                ask = self._asks.pop(0)
            if ask.get("expired"):
                continue
            c, tool = ask["consult"], ask["tool"]
            Who = c.title[:1].upper() + c.title[1:]
            reason = ask["reason"]
            self.ui.show(
                Note(
                    f"{Who} would like to {self._act_words(tool.name, ask['args'])}"
                    + (f": {reason}" if reason else "."),
                    items=self._act_items(tool.name, ask["args"]),
                    lead_in=True,
                )
            )
            try:
                yes = self.ui.yes("consult_act", "Go ahead?", False, aside=True)
            except SetAside as e:
                self.set_aside(e)
                yes = None
            if ask.get("expired"):
                self.ui.show(Note(f"{Who} had already carried on without it, so nothing was done."))
                continue
            self.transcript.note(
                f"{Who} asked to use {tool.name}; you said "
                + ("yes." if yes else "no." if yes is False else "nothing.")
            )
            ask["answer"] = yes
            ask["done"].set()
            if yes is None:
                return  # a new message came instead: it goes to the Lead now; what is left is asked after it

    def stop_consult(self, consult_id: str) -> bool:
        """Stop one consult (the stop on its pill). True if it was running."""
        c = self.consults.get(consult_id)
        if c is None or c.status != "running":
            return False
        c.stop("stopped from the chat")
        return True

    def stop_consults(self, reason: str, wait: float = 0.0) -> None:
        running = [c for c in self.consults.values() if c.status == "running"]
        for c in running:
            c.stop(reason)
        if wait:
            deadline = time.monotonic() + wait
            for c in running:
                if c.thread is not None:
                    c.thread.join(timeout=max(0.0, deadline - time.monotonic()))

    # -- schedules ---------------------------------------------------------

    def _schedules_text(self) -> str:
        """For Ombro: the zone schedules run in, and the schedules there are."""
        from ombro import cron as cronmod
        from ombro import schedules

        lines = [
            f"Schedules run in this machine's local time: {cronmod.local_zone()}. Give cron in that time. "
            "With the user, say times in plain words (every weekday at 9am), never as cron, and don't name "
            "the zone unless they ask or speak of another one."
        ]
        try:
            every = schedules.all_schedules(self.home)
        except (OSError, SetupError, mdfile.FrontMatterError):
            every = []
        for sch in every[:30]:
            state = "on" if sch.enabled else "off"
            lines.append(f"- {sch.name}: spec {sch.spec}, cron `{sch.cron_text}`, {state}")
        if not every:
            lines.append("No schedules yet.")
        return "\n".join(lines)

    def _note_upcoming(self, args: dict) -> dict[str, Any]:
        """Something dated the user mentioned, noted in lead/upcoming.md so Ombro can look ahead."""
        from datetime import date

        from ombro import upcoming

        try:
            item, new = upcoming.add(
                self.home,
                str(args.get("when") or ""),
                str(args.get("what") or ""),
                f"from chat, {date.today().strftime('%d %b').lstrip('0')}",
            )
        except upcoming.UpcomingError as e:
            return {"error": str(e)}
        if new:
            when = item.start.strftime("%a %d %b") + (item.start.strftime(" at %H:%M") if item.at else "")
            self.ui.say(f"Noted for later: {item.text}, {when.replace(' 0', ' ')}.", level="done")
            self.transcript.note(f"Noted in upcoming.md: {item.line()}")
        return {"status": "noted" if new else "already noted"}

    def _offer_other_watch(self, name: str, rule: str, where: str, how: str, **source: Any) -> dict[str, Any]:
        """A watch on something other than a calendar (web pages, a folder of notes): what it will do, in
        Ombro's voice, and made on a yes."""
        from ombro import watches

        about = f"tell you about {rule or 'anything you would want to know'}. {how}"
        self._lead_says(f"I can keep an eye on {where} and {about}", lead_in=True)
        answer = self.ui.ask(
            Field(
                "watch",
                "Shall I?",
                "yesno",
                default=True,
                mode="Chat",
                aside=True,
                title=f"Keep an eye on {where}?",
                about=f"I'll {about}",
            )
        )
        if not answer:
            self.transcript.note("You said no: no watch was made.")
            return {"status": "the user said no, so no watch was made. Don't offer it again unless they ask."}
        try:
            watches.write(self.home, name, rule=rule, **source)
        except watches.WatchError as e:
            return {"error": str(e)}
        self.transcript.note(f"Watch made: {name}, on {where}.")
        self.ui.say(f"Watching {where}. It's in Settings › Watching, where you can change or pause it.", level="done")
        return {"status": "made", "watch": name}

    def _offer_watch(self, args: dict) -> dict[str, Any]:
        """Ombro offers to keep an eye on the calendar: says what the watch will tell them about, and
        makes it on a yes. A pasted ICS link is read once first, then kept in secrets/."""
        from ombro import calendars, watches

        name = str(args.get("name") or "calendar").strip().lower().replace(" ", "-")
        rule = " ".join(str(args.get("rule") or "").split())
        link = str(args.get("calendar_link") or "").strip()
        use_composio = args.get("composio") is True
        sites = [str(x).strip() for x in args.get("sites") or [] if str(x).strip()]
        have = calendars.links(self.home)
        if (watches.watches_dir(self.home) / f"{name}.md").exists():
            return {"error": f"there is already a watch called {name}. Give another name, or tell the user."}
        if sites:
            from ombro.carry import site_of

            where = ", ".join(dict.fromkeys(site_of(x) for x in sites))
            how = "I'll read it every six hours and only say something when it matters."
            return self._offer_other_watch(name, rule, where, how, source="web", sites=sites)
        if folder := str(args.get("folder") or "").strip():
            from ombro import folders

            shared = sorted(folders.load(self.home)[0])
            if folder not in shared:
                return {"error": f"there is no shared folder called {folder!r}. Shared: {', '.join(shared) or 'none'}."}
            how = "I'll look for tasks and notes coming due, and only say something when it matters."
            title = watches.title_for("folder", [], folder)
            return self._offer_other_watch(
                name, rule, f"the {folder} folder", how, source="folder", folder=folder, title=title
            )
        found = title = ""
        if link:
            try:
                n, title = calendars.try_link(link, watches.state_dir(self.home))
            except calendars.CalendarError as e:
                return {"error": f"the calendar link didn't work: {e} Tell the user, in a sentence."}
            found = f" I can read your calendar: {n} event{'s' if n != 1 else ''} in the next two weeks."
        elif not have and not use_composio:
            return {
                "error": "no calendar is connected. Ask the user for their calendar's secret ICS link (Google "
                "Calendar: Settings, the calendar, 'Secret address in iCal format'; Outlook: Publish a calendar; "
                "iCloud: share as a public calendar), or to connect Google Calendar in Composio (Settings › Tools)."
            }
        self._lead_says(
            f"I can keep an eye on your calendar and tell you about {rule or 'anything that needs you'}. I'll look "
            f"every quarter of an hour and only say something when it matters.{found}",
            lead_in=True,
        )
        answer = self.ui.ask(
            Field(
                "watch",
                "Shall I?",
                "yesno",
                default=True,
                mode="Chat",
                aside=True,
                title="Keep an eye on your calendar?",
                about=f"I'll tell you about {rule or 'anything that needs you'}. I'll look every quarter of an "
                f"hour and only say something when it matters.{found}",
            )
        )
        if not answer:
            self.transcript.note("You said no: no watch was made.")
            return {"status": "the user said no, so no watch was made. Don't offer it again unless they ask."}
        try:
            names: list[str] = []
            if link:
                names = [calendars.add_link(self.home, link, title=title)]
            elif use_composio:
                names = [calendars.COMPOSIO_PREFIX + "googlecalendar"]
            watches.write(self.home, name, rule=rule, calendars=names)
        except (watches.WatchError, calendars.CalendarError) as e:
            return {"error": str(e)}
        self.transcript.note(f"Watch made: {name}, on {', '.join(names) or 'every calendar link'}.")
        self.ui.say(
            "Watching your calendar. It's in Settings › Watching, where you can change or pause it.", level="done"
        )
        return {"status": "made", "watch": name, "calendars": names}

    def _offer_schedule(self, args: dict) -> dict[str, Any]:
        """Ombro offers to put a saved spec on a schedule: Ombro says when it would run, in the zone
        schedules use, and sets it up on a yes, as the Scheduled page does."""
        from datetime import datetime

        from ombro import cron as cronmod
        from ombro import scheduler, schedules

        path = self._saved_spec(args.get("spec"))
        if path is None:
            from ombro.cli import saved_specs

            names = [n for n, _ in saved_specs(self.home)][:15]
            return {
                "error": f"there is no saved spec called {args.get('spec')!r}. Saved specs, newest first: "
                + (", ".join(names) or "none")
                + ". Work that isn't saved yet is briefed first."
            }
        spec = path.stem
        name = str(args.get("name") or spec).strip().lower()
        only_new = args.get("only_new") is True
        try:
            cron = cronmod.parse(str(args.get("cron") or ""))
        except cronmod.CronError as e:
            return {"error": f"cron: {e}"}
        try:
            until = schedules.check_until(cron, args.get("until"))
        except SetupError as e:
            return {"error": f"until: {e}"}
        existing = self.home.schedules_dir / f"{name}.md"
        if existing.exists():
            try:
                old = schedules.load_schedule(self.home, existing)
                what = f" (spec {old.spec}, cron `{old.cron_text}`, {'on' if old.enabled else 'off'})"
            except (OSError, SetupError, mdfile.FrontMatterError):
                what = ""
            return {
                "error": f"there is already a schedule called {name}{what}. Give another `name`, or tell the "
                "user it exists; settings__change changes when it runs (schedule.{name}.when)."
            }
        try:
            schedules.prepare(
                self.home,
                schedules.Schedule(
                    name=name,
                    path=existing,
                    cron_text=cron.text,
                    cron=cron,
                    spec=f"specs/{spec}.md",
                    enabled=True,
                    until=until,
                ),
            )
        except (SetupError, mdfile.FrontMatterError) as e:
            return {"error": f"a scheduled job of this spec could not start: {e}"}
        # Ombro's own words for the times when it has them (so they can't differ from the cron); the
        # Lead's for anything more involved. No cron and no zone: schedules run in the machine's own time.
        when = (
            cronmod.in_words(cron, until)
            or " ".join(str(args.get("when") or "").split()).rstrip(".")
            or cronmod.describe(cron, until)
        )
        zone = cronmod.local_zone()
        nxt = [] if cronmod.is_once(cron, until) else cronmod.next_in_words(cron, datetime.now(), 3, until=until)
        news = " I'll tell you only when a run finds something new." if only_new else ""
        runs = f" The next runs would be {', '.join(nxt[:-1])} and {nxt[-1]}." if len(nxt) > 1 else ""
        self._lead_says(f"I can schedule '{spec}' to run {when}.{runs}{news}", lead_in=True)
        answer = self.ui.ask(
            Field(
                "schedule",
                "Shall I set it up?",
                "yesno",
                default=True,
                mode="Chat",
                aside=True,
                title=f"Schedule '{spec}'?",
                about=f"It would run {when}.{runs}{news}",
            )
        )
        if not answer:
            self.transcript.note(f"You said no: spec {spec!r} was not scheduled.")
            return {
                "status": "the user said no, so nothing was scheduled. Carry on the conversation; do not offer "
                "it again unless they ask."
            }
        try:
            schedules.add_schedule(
                self.home, name, spec, cron.text, True, until=until, catch_up=True, only_new=only_new
            )
        except SetupError as e:
            return {"error": str(e)}
        ends = f", until {until.isoformat()}" if until else ""
        self.transcript.note(f"Scheduled: {name} starts spec {spec!r} at cron `{cron.text}`{ends} ({zone}).")
        try:
            state = scheduler.schedule_turned_on(self.home)
        except OSError as e:
            state = {"ok": False, "message": f"Ombro couldn't check the scheduler service: {e}."}
        line = f"Scheduled: '{spec}' runs {when}. It's on the Scheduled page, where you can change or pause it."
        if not state.get("ok"):
            line += f" {state.get('message') or ''} Install now on the Scheduled page puts that right."
        self.ui.say(" ".join(line.split()), level="done")
        out: dict[str, Any] = {
            "status": "scheduled",
            "schedule": name,
            "spec": spec,
            "cron": cron.text,
            "until": until.isoformat() if until else None,
            "zone": zone,
            "next": nxt,
            **({"only_new": True} if only_new else {}),
        }
        if not state.get("ok"):
            out["scheduler"] = (
                f"{state.get('message')} Tell the user, in a sentence, that scheduled jobs won't "
                "run until it's put right with Install now on the Scheduled page."
            )
        else:
            out["note"] = (
                "The app has told the user it is set up; say nothing more than a short line, if anything, "
                "with no cron and no time zone."
            )
        return out

    # -- Ombro's own settings ------------------------------------------------

    def _change_settings(self, args: dict) -> dict[str, Any]:
        """settings__change: each change checked before any is made. The everyday ones are made at once;
        those that give Ombro more freedom, or that it can't simply shrug off, wait for a yes first
        (ombro.own_settings says which). Then one line says what changed, with a way to undo it."""
        if not self._asked:
            return {"error": "settings change only when the user asks for it in a message. Nothing was changed."}
        raw = args.get("changes")
        if not isinstance(raw, list) or not raw or not all(isinstance(c, dict) for c in raw):
            return {"error": "give `changes`: a list of {setting, value}"}
        pages = [c for c in raw if str(c.get("setting") or "").strip() in own_settings.PAGE_ONLY]
        if pages:
            return self._open_setting(str(pages[0]["setting"]).strip(), alone=len(raw) == 1)
        planned: list[dict[str, Any]] = []
        same: list[str] = []
        for c in raw:
            key = str(c.get("setting") or "").strip()
            s = own_settings.find(self.home, key)
            if s is None:
                return {"error": f"no setting called {key!r}. Nothing was changed. settings__read lists them."}
            if any(p["setting"].key == s.key for p in planned):
                return {"error": f"{key} is there twice. Nothing was changed."}
            try:
                old, new = s.read(), s.parse(c.get("value"))
                why = s.asks(old, new) if new != old else ""
            except own_settings.ERRORS as e:
                return {"error": f"{key}: {e}. Nothing was changed."}
            if new == old:
                same.append(f"{s.now_is} already {s.show(old)}")
                continue
            if isinstance(new, str) and s.long:
                new, _ = keys.scrub(self.home, new)
            planned.append({"setting": s, "old": old, "new": new, "why": why})
        asking = [p for p in planned if p["why"]]
        refused: list[str] = []
        if asking and self.from_phone:
            refused = [p["setting"].label for p in asking]
            planned = [p for p in planned if not p["why"]]
            self.ui.say(
                f"{', '.join(refused)}: make that change in the Ombro app. From here I can only change the "
                "everyday settings, in case someone else has your phone."
            )
            self.transcript.note(f"Not changed from a chat app: {', '.join(refused)}.")
        elif asking and not self._may_change(asking):
            refused = [p["setting"].label for p in asking]
            planned = [p for p in planned if not p["why"]]
            self.transcript.note(f"You said no to changing: {', '.join(refused)}.")
        out: dict[str, Any] = {}
        if refused:
            out["not_changed"] = refused
            out["why_not"] = (
                "it must be done in the Ombro app, which the user has been told"
                if self.from_phone
                else "the user said no. Don't offer it again unless they ask"
            )
        if same:
            out["already_so"] = same
        done, failed = self._make_changes(planned)
        if failed:
            out["failed"] = failed
        if done:
            out["changed"] = done
            out["note"] = "The app has told the user what changed, with an Undo. Add nothing to that but a short line."
        return out or {"status": "nothing to change"}

    def _open_setting(self, key: str, alone: bool) -> dict[str, Any]:
        """A setting only the user can change: its page, opened for them."""
        label, page, why = own_settings.PAGE_ONLY[key]
        self.ui.show(OpenPage(page, "", f"{label}: that part is yours, since {why}."))
        self.transcript.note(f"Opened the page for {label}.")
        return {
            "status": f"only the user can change {label}; the app has opened its page for them. Never ask for a key "
            "or a password here.",
            **({} if alone else {"note": "none of the other changes were made: ask for them without this one"}),
        }

    def _may_change(self, asking: list[dict[str, Any]]) -> bool:
        """The card for changes that need a yes: what it is now, what it would be, and what that allows."""
        files, lines = [], []
        for p in asking:
            s, old, new = p["setting"], p["old"], p["new"]
            if s.long:
                files.append(
                    FileView(s.label, s.key, new, bool(old), own_settings.changed_lines(old, new) if old else [])
                )
                signs = material.flags(new)
                if signs:
                    line = (
                        f"Note: this text contains something that looks written to steer a model ({', '.join(signs)}). "
                        "Read it closely before you say yes."
                    )
                    self.ui.say(line)
                    self.transcript.note(line)
            if s.deletes:
                lines.append(f"Delete {s.label[0].lower() + s.label[1:]}. {p['why']}")
            elif s.adds:
                lines.append(f"Share {s.show(new)}. {p['why']}")
            elif s.long:
                lines.append(f"The text above, for {s.label}. {p['why']}")
            else:
                lines.append(f"{s.label}: from {s.show(old)} to {s.show(new)}. {p['why']}")
        if files:
            self.ui.show(ProposalShown(files))
        one = asking[0]["setting"] if len(asking) == 1 else None
        if one is None:
            title = f"Make these {len(asking)} changes?"
            self._lead_says("These need your yes first.", lead_in=True, items=lines)
        else:
            name = one.label[0].lower() + one.label[1:]
            if one.adds:
                title = "Share this folder?"
            elif one.deletes:
                title = f"Delete {name}?"
            else:
                title = "Use this text?" if one.long else f"Change {one.label}?"
            self._lead_says(lines[0], lead_in=True)
        return self.ui.yes("settings_change", title, False, aside=True, title=title)

    def _make_changes(self, planned: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
        """Write the changes agreed, say so, and keep how to undo them."""
        made, done, failed, notes = [], [], [], []
        for p in planned:
            s = p["setting"]
            try:
                back = s.write(p["new"])
            except own_settings.ERRORS as e:
                failed.append(f"{s.label}: {e}")
                continue
            made.append({**p, "back": back})
            if s.deletes:
                done.append(f"Deleted {s.label[0].lower() + s.label[1:]}")
            elif s.long:
                done.append(f"New text saved for {s.label}")
            elif s.adds:
                done.append(f"Shared {s.show(p['new'])}")
            else:
                later = f", {s.later}" if s.later else ""
                done.append(f"{s.now_is} now {s.show(p['new'])} (it was {s.show(p['old'])}){later}")
            if s.key.startswith("schedule.") and s.key.endswith(".on") and p["new"] is True:
                notes.append(self._scheduler_note())
        if failed:
            self.ui.say("This couldn't be changed: " + "; ".join(failed))
            self.transcript.note("Settings that couldn't be changed: " + "; ".join(failed))
        if made:
            self._changed += 1
            self._changes[self._changed] = made
            tips.asked_for_a_change(self.home)
            self._say_changed(done, notes, undo=f"/undo {self._changed}")
            self._take_up_settings()
        return done, failed

    def _say_changed(self, done: list[str], notes: list[str], *, undo: str = "", undone: str = "") -> None:
        extra = "".join(f" {n}" for n in notes if n)
        if len(done) == 1:
            event = SettingsChanged(f"{done[0]}.{extra}", undo=undo, undone=undone)
        else:
            event = SettingsChanged(f"{len(done)} settings changed.{extra}", done, undo, undone)
        self.ui.show(event)
        self.transcript.note("Settings changed: " + "; ".join(done) + ".")

    def _scheduler_note(self) -> str:
        from ombro import scheduler

        try:
            state = scheduler.schedule_turned_on(self.home)
        except OSError as e:
            return f"Ombro couldn't check the scheduler service: {e}."
        return "" if state.get("ok") else f"{state.get('message') or ''} Install now on the Scheduled page fixes that."

    def _take_up_settings(self) -> None:
        """What this chat read when it opened follows a change made in it."""
        prefs = load_preferences(self.home)
        self.instructions = prefs.instructions
        web = getattr(getattr(self.registry, "browser", None), "web", None)
        if web is not None:
            web.mode, web.sites = prefs.web_mode, list(prefs.allowed_sites)
        if load_limits(self.home) != self.base_limits:
            self.reload_limits()

    def _undo(self, rest: str) -> None:
        """/undo [number]: put back a change to the settings, the last one if none is named. Typed by the
        user or sent by the Undo beside it, never by Ombro. What has changed again since stays as it is."""
        word = rest.strip()
        n = int(word) if word.isdigit() else max(self._changes, default=0) if not word else 0
        made = self._changes.get(n)
        if made is None:
            self.ui.say("There's no change to Ombro's settings to undo in this chat.")
            return
        done, left = [], []
        for p in reversed(made):
            s, old, new = p["setting"], p["old"], p["new"]
            try:
                if self.from_phone and s.asks(new, old):
                    left.append(f"{s.label} is put back in the Ombro app, not from here")
                    continue
                if not (s.deletes or s.adds) and s.read() != new:
                    left.append(f"{s.label} has changed again since, so it stays as it is")
                    continue
                if p["back"] is not None:
                    p["back"]()
                else:
                    s.write(old)
            except own_settings.ERRORS as e:
                left.append(f"{s.label} couldn't be put back: {e}")
                continue
            if s.adds:
                done.append(f"{s.show(new)} is no longer shared")
            elif s.long:
                done.append(f"{s.label} has its old text again")
            else:
                done.append(f"{s.label} is back" if s.deletes else f"{s.now_is} {s.show(old)} again")
        if left:
            self.ui.say(". ".join(left) + ".")
        if done:
            del self._changes[n]
            self._say_changed(done, [], undone=f"/undo {n}")
            self._take_up_settings()
            self.pending_note += f"[App note: the user undid a change to your settings: {'; '.join(done)}.]\n"

    # -- remember ----------------------------------------------------------

    def _remember(self, text: str, crew: str, *, offered: bool) -> dict[str, Any]:
        """Add a dated lesson to a crew's notes.md, only once the user confirms the wording."""
        text, _ = keys.scrub(self.home, text)
        if not text.strip():
            return {"error": "the text to remember is empty"}
        entry = memory.remember_entry(text, self.today_date)
        who = "Ombro offers to remember this" if offered else "To remember"
        while True:
            self.ui.say(
                f"{who} in {crew_phrase(self.home, crew)}'s notes (From you):\n  {entry}", spaced=True, lead_in=True
            )
            answer = self.ui.ask(
                Field(
                    "remember",
                    "",
                    "choice",
                    mode="Chat",
                    options=[Option("y", "yes"), Option("e", "edit the wording", ("edit",)), Option("n", "no")],
                    other="@crew for another crew",
                    pattern=r"@\S.*",
                    aside=True,
                    title="Remember this?",
                )
            )
            if answer == "y":
                break
            if answer == "e":
                new = self._input("The wording")
                if new.strip():
                    entry = memory.remember_entry(new, self.today_date)
                continue
            if answer.startswith("@"):
                name = answer[1:].strip()
                if name in self.home.crews():
                    crew = name
                else:
                    self.ui.say(f"No crew named {name!r}. Crews: {', '.join(self.home.crews())}.")
                continue
            self.transcript.note(f"Not remembered: {entry}")
            self.ui.say("Nothing was written.")
            return {"status": "the user declined; nothing was written"}

        cap = self.base_limits.memory_notes_max_chars
        notes = memory.read_notes(self.home, crew)
        while True:
            new = memory.with_your_entry(notes, entry)
            if new.size <= cap:
                memory.save_notes(self.home, crew, new)
                self.remembered.append({"crew": crew, "entry": entry})
                self.transcript.note(f"Remembered in crew {crew}'s notes.md: {entry}")
                self.ui.say(f"Remembered in {memory.notes_path(self.home, crew)}.", level="done")
                return {"status": "saved", "crew": crew, "entry": entry}
            yours = notes.your_entries()
            self.ui.say(
                f"That would make {crew_phrase(self.home, crew)}'s notes.md {new.size:,} characters, "
                f"over the cap of {cap:,}. "
                f"Your part is {len(notes.from_you):,} characters and Ombro's is {len(notes.from_jobs):,}."
            )
            if yours:
                self.ui.say("Your entries:")
                for i, ln in enumerate(yours, 1):
                    self.ui.say(f"  {i}. {_short(ln, 150)}")
            answer = str(
                self.ui.ask(
                    Field(
                        "over_cap",
                        "",
                        "choice",
                        mode="Chat",
                        options=[
                            Option("s", "shorten the wording", ("shorten",)),
                            Option("e", "edit notes.md by hand", ("edit",)),
                            Option("c", "cancel"),
                        ],
                        other="the numbers of your entries to remove (e.g. 2 5)",
                        pattern=r"[\d,\s]+",
                        aside=True,
                        title="How shall we make room?",
                        about="Shorten it, edit the notes yourself, or type the numbers of your entries to remove.",
                    )
                )
            ).lower()
            numbers = [int(x) for x in answer.replace(",", " ").split() if x.isdigit()]
            if numbers and len(numbers) == len(answer.replace(",", " ").split()):
                notes = memory.without_your_entries(notes, numbers)
                continue
            if answer == "s":
                new_text = self._input("The shorter wording")
                if new_text.strip():
                    entry = memory.remember_entry(new_text, self.today_date)
                continue
            if answer == "e":
                self.ui.edit([memory.notes_path(self.home, crew)])
                notes = memory.read_notes(self.home, crew)
                continue
            self.transcript.note(f"Not remembered (over the cap): {entry}")
            self.ui.say("Nothing was written.")
            return {"status": "cancelled: notes.md would have passed its cap; nothing was written"}

    # -- what the user has on ----------------------------------------------

    def _offer_project(self, args: dict) -> dict[str, Any]:
        """Add one of the things the user has on, or change one, only once they confirm the wording."""
        name = " ".join(str(args.get("name") or "").split())
        about, _ = keys.scrub(self.home, str(args.get("about") or "").strip())
        paused = args["paused"] is True if isinstance(args.get("paused"), bool) else None
        if not name:
            return {"error": "give it a short name"}
        known = {p.name.lower(): p for p in projects.load(self.home)}
        while True:
            had = known.get(name.lower())
            if had and not about and paused is not None:
                what = f"{'Pause' if paused else 'Pick up again'}: {had.name}"
            else:
                head = f"{name} (paused)" if paused else name
                text = about or (had.about if had else "")
                what = f"{head}: {text}" if text else head
            lead = "Change what you have on" if had else "Add to what you have on"
            self.ui.say(f"{lead}:\n  {what}", spaced=True, lead_in=True)
            answer = self.ui.ask(
                Field(
                    "project",
                    "",
                    "choice",
                    mode="Chat",
                    options=[Option("y", "yes"), Option("e", "edit the wording", ("edit",)), Option("n", "no")],
                    aside=True,
                    title="Change this?" if had else "Add this?",
                )
            )
            if answer == "y":
                break
            if answer == "e":
                new_name = self._input("Its name")
                if new_name.strip():
                    name = " ".join(new_name.split())
                new_about = self._input("A sentence or two about it")
                if new_about.strip():
                    about = keys.scrub(self.home, new_about.strip())[0]
                continue
            self.transcript.note(f"Not added to what the user has on: {name}")
            self.ui.say("Nothing was saved.")
            return {"status": "the user declined; nothing was saved"}
        try:
            _, new = projects.add(self.home, name, about, paused)
        except projects.ProjectError as e:
            self.ui.say(str(e))
            return {"error": str(e)}
        done = "Added" if new else "Changed"
        self.transcript.note(f"{done} in what the user has on: {name}")
        self.ui.say(f"{done}. It's on the You page in Settings.", level="done")
        return {"status": "saved", "name": name, "new": new}

    # -- your circle -------------------------------------------------------

    def _update_command(self, rest: str) -> None:
        """/update [@bob,anne] text: the user's own way in, so it's always "asked"."""
        if not circle_mod.active(self.home):
            self.ui.say(
                "Your circle is empty: add a folder you share with someone first, in Settings › Your circle "
                "(or `ombro circle add` in a terminal)."
            )
            return
        rest = rest.strip()
        to: list[str] = []
        if rest.startswith("@"):
            who, _, rest = rest[1:].partition(" ")
            to = [w.strip() for w in who.split(",") if w.strip()]
        if not rest.strip():
            rest = self._input("What's the update?")
        if not rest.strip():
            return
        if not to:
            to = [w.strip() for w in self._input("Who is it for? (names, with commas)").split(",") if w.strip()]
        if not to:
            return
        result = self._update(rest, to, kind="asked", why="", offered=False)
        if result.get("status") == "sent":
            self.pending_note += (
                f"[App note: the user sent this update to {', '.join(result['to'])}: {result['text']}]\n"
            )

    def _next(self, rest: str) -> None:
        """/next <job> [no]: the buttons on the end of a job from before 0.12.0, offering the next task
        Ombro suggested (later ones are ideas in the Hub: /take-up). Answered once: Brief it starts the task interview from the suggestion; Not now is kept, so later
        suggestions aren't like it."""
        from ombro import followups

        job_id, _, answer = rest.strip().partition(" ")
        try:
            job_dir = jobs.find_job(self.home, job_id)
            meta = jobs.read_job(job_dir)[0]
        except (jobs.JobNotFound, LookupError, OSError):
            self.ui.say(f"There's no job {job_id!r}.")
            return
        s = meta.get("next_suggestion")
        if not isinstance(s, dict) or not s.get("task"):
            self.ui.say("That job didn't suggest a next task.")
            return
        if s.get("answered"):
            self.ui.say("You've already answered that one. You can still ask me for it any time.")
            return
        jobs.update_job(job_dir, next_suggestion={**s, "answered": True})
        task = str(s["task"])
        if answer.strip().lower() in ("no", "n", "not now"):
            followups.declined(self.home, task, self.today_date)
            self.transcript.note(f"Not now, the next task job {job_id} suggested: {_short(task, 300)}")
            self.pending_note += f"[App note: the user said not now to the next task job {job_id} suggested: {task}]\n"
            self.ui.say("Fine, I'll leave it.")
            return
        self.transcript.note(f"You chose to brief the next task job {job_id} suggested: {_short(task, 300)}")
        crews = [c for c in jobs.job_crews(meta) if c in self.home.crews()]
        why = str(s.get("why") or "").strip()
        self._brief(
            crews,
            self.brief_opening(
                "",
                task,
                f"{task}\n\nIt follows on from job {job_id} ('{jobs.job_name(job_id)}'; its handover is "
                f"jobs/{job_id}/report.md)." + (f" Why: {why}" if why else ""),
            ),
        )

    def _take_up(self, rest: str) -> None:
        """/take-up <ref>: the button on an idea or an alert in the Hub. An idea becomes what it offers
        (a brief, a schedule or a watch), here in the chat; an alert becomes a brief. A tip opens its page,
        or asks which setting to change."""
        from ombro import hub
        from ombro.watches import CAN_SEE

        try:
            item = hub.find(self.home, rest.strip())
            hub.set_status(self.home, item.ref, "done")
        except hub.HubError as e:
            self.ui.say(str(e))
            return
        action, why = str(item.meta.get("action") or "brief"), item.body.strip()
        task = str(item.meta.get("task") or item.title).strip()
        what = "idea" if item.kind == "idea" else "alert"
        self.transcript.note(f"You took up this {what} from the Hub: {_short(item.title, 300)}")
        if tips.is_tip(item):
            self._take_up_tip(item)
            return
        if not self.title:  # this chat may have no words of yours to be named after
            self.set_title(item.title, "first words")
        about = f"the {what} from the Hub {item.title!r}. What it would be: {task!r}. The reason given: {why!r}."
        if action == "schedule":
            self.app_turn(
                f"the user took up {about} Set it up as a schedule: if a saved spec already does this work, call "
                "offer_schedule with it; if none does, call offer_brief, with when it should run in `schedule`. Ask "
                "first only if you can't tell when it should run."
            )
        elif action == "watch":
            self.app_turn(
                f"the user took up {about} Set it up as a watch with offer_watch. Ask first only for what you "
                f"need and don't know, such as which pages. Mind that {CAN_SEE}. If this needs more than that, say "
                "so in a sentence and offer what would do it, such as changing a job's brief."
            )
        elif action == "fix":
            self.app_turn(
                f"the user took up {about} Read the saved spec that job runs from, say in a sentence or two what you "
                "would change in it, and call offer_brief with `revise` set to its name. If no saved spec does this "
                "work, say so and ask what they'd like."
            )
        else:
            job_id = str(item.meta.get("job_id") or "")
            came = f" It comes from job {job_id} (its handover is jobs/{job_id}/report.md)." if job_id else ""
            opening = f"{task}\n\nThe user took this up from the Hub.{came}" + (f" Why: {why}" if why else "")
            self._brief([], self.brief_opening("", item.title, opening))

    def _take_up_tip(self, item: Any) -> None:
        """A tip needs no model: its page opens, or Ombro asks what to change and the next message says."""
        page = str(item.meta.get("page") or "")
        if page:
            part = {"browser": "Browser use"}.get(name := page.partition("/")[2], name.capitalize())
            typed = next((f", or {c.name} here" for c in COMMANDS if c.screen == page), "")
            self.ui.show(OpenPage(page, "", f"{item.title}: that's in Settings › {part}{typed}."))
            return
        if not self.title:
            self.set_title("Changing Ombro's settings", "ombro")
        self._lead_says(
            "What would you like to change? For example: “be more proactive”, “use the dark theme” or “pause the "
            "Monday report”."
        )
        self.pending_note += (
            "[App note: the user opened this from a tip that you can change Ombro's settings when they ask, and "
            "you have asked what they would like to change. settings__read and settings__change do it.]\n"
        )
        self._save()

    def _pass_on(self, rest: str) -> None:
        """/pass-on <job> [no]: the buttons on a job's end, offering what its Lead thought someone in your
        circle may want to know. Answered once; a yes shows the wording to confirm, as any offer does."""
        job_id, _, answer = rest.strip().partition(" ")
        try:
            job_dir = jobs.find_job(self.home, job_id)
            meta = jobs.read_job(job_dir)[0]
        except (jobs.JobNotFound, LookupError, OSError):
            self.ui.say(f"There's no job {job_id!r}.")
            return
        s = meta.get("circle_suggestion")
        if not isinstance(s, dict) or not s.get("text"):
            self.ui.say("That job didn't suggest anything to pass on.")
            return
        if s.get("answered"):
            self.ui.say("You've already answered that one. You can still ask me to tell someone any time.")
            return
        jobs.update_job(job_dir, circle_suggestion={**s, "answered": True})
        names = list(s.get("names") or s.get("to") or [])
        if answer.strip().lower() in ("no", "n", "not now"):
            self.update_said_no = True
            circle_mod.offered(
                self.home, str(s.get("kind")), names, str(s["text"]), accepted=False, today=self.today_date
            )
            self.transcript.note(f"Not passed on, from job {job_id}: {_short(str(s['text']), 300)}")
            self.ui.say("Nothing was sent.")
            return
        result = self._update(
            str(s["text"]),
            list(s.get("to") or names),
            kind=str(s.get("kind")),
            why=str(s.get("why") or ""),
            offered=True,
        )
        if result.get("status") == "sent":
            self.pending_note += (
                f"[App note: from job {job_id}, the user sent this update to {', '.join(result['to'])}: "
                f"{result['text']}]\n"
            )

    def _offer_update(self, args: dict) -> dict[str, Any]:
        """The Lead's offer_update: shown to the user, and sent only on their yes."""
        if not self._circle():
            return {"error": "the user has no circle yet, so there's nobody to send an update to"}
        kind = str(args.get("kind") or "").strip()
        why = " ".join(str(args.get("why") or "").split())
        to = args.get("to") or []
        to = [str(t) for t in (to if isinstance(to, list) else [to]) if str(t).strip()]
        if kind not in prompts.CIRCLE_KINDS:
            return {"error": f"kind must be one of {', '.join(prompts.CIRCLE_KINDS)}"}
        if kind != "asked":
            if not why:
                return {"error": "an update you offer unasked needs why: one sentence on why they need it"}
            if self.update_said_no:
                return {
                    "declined": "the user said no to an update earlier in this chat; don't offer again unless they ask"
                }
            if circle_mod.paused(self.home, self.today_date):
                return {"declined": "the user said no to the last three offers, so updates aren't offered this week"}
            if self.update_offered_at == len(self.exchanges):
                return {"declined": "one offer at a time: you've offered an update in this answer already"}
            self.update_offered_at = len(self.exchanges)
        return self._update(str(args.get("text") or ""), to, kind=kind, why=why, offered=kind != "asked")

    def _update(self, text: str, to: list[str], *, kind: str, why: str, offered: bool) -> dict[str, Any]:
        """Show an update with where it goes and who else sees it; sign and write it on the user's yes."""
        text, _ = keys.scrub(self.home, circle_mod.normal_body(text))
        while True:
            problem = circle_mod.body_problem(text)
            try:
                r = circle_mod.route(self.home, to)
            except circle_mod.CircleError as e:
                if not offered and not problem:
                    self.ui.say(f"{e}.")
                return {"error": f"{e}; nothing was sent"}
            names = ", ".join(p.name for p in r.to)
            head = "Ombro offers to tell" if offered else "To tell"
            lines = [f"{head} {names} (written to {', '.join(r.folders)}):", "  " + "\n  ".join(text.splitlines())]
            if offered and why:
                lines.append(f"Why: {why}")
            if r.also():
                lines.append(r.also())
            if problem:
                lines.append(f"(That can't be sent as it is: {problem}.)")
            self.ui.say("\n".join(lines), spaced=True, lead_in=True)
            answer = self.ui.ask(
                Field(
                    "update",
                    "",
                    "choice",
                    mode="Chat",
                    options=[
                        *([] if problem else [Option("y", "yes, send it")]),
                        Option("e", "edit the wording", ("edit",)),
                        Option("w", "change who", ("who",)),
                        Option("n", "no"),
                    ],
                    aside=True,
                    title=f"Tell {names}?",
                )
            )
            if answer == "y" and not problem:
                break
            if answer == "e":
                new = self._input("The wording")
                if new.strip():
                    text, _ = keys.scrub(self.home, circle_mod.normal_body(new))
                continue
            if answer == "w":
                new = self._input("Who is it for? (names, with commas)")
                if new.strip():
                    to = [w.strip() for w in new.split(",") if w.strip()]
                continue
            self.transcript.note(f"Not sent, to {', '.join(to)}: {_short(text, 300)}")
            self.ui.say("Nothing was sent.")
            if offered:
                self.update_said_no = True
                circle_mod.offered(self.home, kind, [p.name for p in r.to], text, accepted=False, today=self.today_date)
            return {"declined": "the user said no; nothing was sent. Don't offer it again in this chat"}
        source = f'chat "{self.title}"' if self.title else "chat"
        try:
            sent = circle_mod.send(self.home, to, text, source=source)
        except circle_mod.CircleError as e:
            self.ui.say(str(e))
            return {"error": f"{e}; nothing was sent"}
        if offered:
            circle_mod.offered(self.home, kind, [p.name for p in r.to], text, accepted=True, today=self.today_date)
        names = [p.name for p in sent.route.to]
        self.transcript.note(f"Sent an update to {', '.join(names)} ({', '.join(sent.written)}): {_short(text, 300)}")
        self.ui.say(f"Sent to {', '.join(names)}.", level="done")
        for folder, why_not in sent.failed.items():
            self.ui.say(f"It couldn't be written to {folder}: {why_not}. The others have it.")
        out: dict[str, Any] = {"status": "sent", "to": names, "folders": sent.written, "text": sent.text}
        if sent.failed:
            out["failed"] = sent.failed
        return out

    # -- skills ------------------------------------------------------------

    def _offer_skill(self, args: dict) -> dict[str, Any]:
        """Write a skill into the library, only once the user has seen it and said yes."""
        name = str(args.get("name") or "").strip()
        source = f"chat {self.path.name}" if getattr(self, "path", None) else "chat"
        text = skills.compose(name, str(args.get("description") or ""), str(args.get("body") or ""))
        text, _ = keys.scrub(self.home, text)
        try:
            skills.check(text, name, self.base_limits.skill_max_chars)
        except skills.SkillError as e:
            return {"error": str(e)}
        raw = args.get("for") or []
        given: list[str] = []
        for who in raw if isinstance(raw, list) else [raw]:
            who = str(who).strip()
            try:
                if not skills._config_path(self.home, who).is_file():
                    raise skills.SkillError("")
            except skills.SkillError:
                return {"error": f"no role {who!r}; name roles as crew/role"}
            if who not in given:
                given.append(who)
        while True:
            live = skills.load(self.home, name)
            signs = material.flags(text)
            what = f"a new version of the skill {name}" if live else f"a new skill, {name}"
            self.ui.say(f"I can write {what}" + (f", for {', '.join(given)}" if given else "") + ".", spaced=True)
            if live:
                self.ui.say(skills.diff(live.text, text, name) or "(no change from today's version)")
            else:
                self.ui.say(text.rstrip())
            if signs:
                line = (
                    f"Note: this skill contains text that looks written to steer a model ({', '.join(signs)}). "
                    "Read it closely before you say yes."
                )
                self.ui.say(line)
                self.transcript.note(line)
            answer = self.ui.ask(
                Field(
                    "skill",
                    "Write it?",
                    "choice",
                    mode="Chat",
                    aside=True,
                    title=f"Save the skill '{name}'?",
                    options=[Option("y", "yes"), Option("e", "edit it first", ("edit",)), Option("n", "no")],
                )
            )
            if answer == "y":
                break
            if answer == "e":
                draft = self.home.chats_dir / f".skill-{name}.md"
                draft.parent.mkdir(parents=True, exist_ok=True)
                draft.write_text(text, encoding="utf-8")
                self.ui.edit([draft])
                new = draft.read_text(encoding="utf-8")
                draft.unlink(missing_ok=True)
                try:
                    skills.check(new, name, None)
                    text = new
                except skills.SkillError as e:
                    self.ui.say(f"That edit was not kept: {e}.")
                continue
            self.transcript.note(f"Skill not written: {name}")
            self.ui.say("Nothing was written.")
            return {"status": "the user declined; nothing was written"}
        kept = skills.write(self.home, name, text, source=source, accepted=self.today_date.isoformat())
        notes = [skills.give(self.home, name, who) for who in given]
        where = self.home.skills_dir / name / "SKILL.md"
        self.transcript.note(
            f"Skill written: {where}"
            + (f"; old version kept in {kept}" if kept else "")
            + (f"; {'; '.join(notes)}" if notes else "")
        )
        self.ui.say(
            f"Written to {where}."
            + (f" The old version is kept in {kept}." if kept else "")
            + (f" {'; '.join(notes).capitalize()}." if notes else ""),
            level="done",
        )
        return {"status": "written", "skill": name, **({"given": notes} if notes else {})}

    # -- brief -------------------------------------------------------------

    def brief_opening(self, text: str, summary: str | None, task: str | None = None) -> str:
        """The task interview's starting point: the user's own chat messages
        (most recent first, within a cap, shown oldest first) and, if the user
        accepted the Lead's offer, its one-line summary and the task as it wrote it."""
        parts = []
        if text.strip():
            parts.append(text.strip())
        picked: list[str] = []
        used = 0
        room = self._window() // 2  # what the model can keep in view: the interview needs some of it too
        for msg in reversed(self.user_said):
            if not picked:  # the latest message is always there, cut if it must be
                msg = _clip(msg, min(BRIEF_CONTEXT_CHARS, room))
            if used + len(msg) > min(BRIEF_CONTEXT_CHARS, room):
                break
            picked.insert(0, msg)
            used += len(msg)
        if picked:
            parts.append(
                "What the user said in the chat before this brief, oldest first:\n"
                + "\n".join("- " + m.replace("\n", "\n  ") for m in picked)
            )
        found = self.chat_findings(min(BRIEF_FOUND_CHARS, max(0, room - used)))
        if found:
            parts.append(
                "What you (Ombro) said and read in the chat before this brief, oldest first. You "
                "already know this: use it, and don't ask the user for what is here (a file's name, "
                "what a report said):\n\n" + found
            )
        if self.attached:
            parts.append(
                "Files the user attached in the chat. The job is given them, in workspace/inputs/, so "
                "the brief can name them there and needn't ask for them again:\n"
                + "\n".join(f"- workspace/inputs/{Path(a).name}" for a in self.attached)
            )
        if self.user_said:
            parts.append(
                f"The job is given this chat too, as workspace/inputs/{attachments.CHAT_FILE}: what was said, and the "
                "task as you wrote it, any draft in it included. The spec itself holds none of that unless you write "
                "it there. So when the job should build on a draft, an outline or something agreed here, say so and "
                "say where it is (that file, or the shared file it was saved to), and say what must be kept. Never "
                'write "the draft in this brief" or "as discussed" and leave it at that.'
            )
        if summary:
            parts.append(f"Ombro's one-line summary in the chat, which the user accepted: {summary}")
        if task and task.strip():
            parts.append(
                "The task as Ombro wrote it in the chat, for the crew. Start the brief from it, and ask "
                "only about what it leaves open:\n\n" + task.strip()
            )
        return "\n\n".join(parts)

    def brief_chat(self, task: str | None) -> str:
        """The chat as a brief's job is given it: the task as Ombro wrote it (with any draft), then what was
        said, the latest BRIEF_CHAT_CHARS of it, oldest first, the interview's questions and answers included.
        The spec isn't repeated, nor are the app's notes, but for the files saved."""
        said: list[str] = []
        for e in self.transcript.entries:
            m = ENTRY.match(e)
            if m:
                if not e[m.end() :].lstrip().startswith(PROPOSED):
                    said.append(e)
            elif SAVED_NOTE.match(e):
                said.append(e)
        task = (task or "").strip()
        room = max(BRIEF_CHAT_LEAST, BRIEF_CHAT_CHARS - len(task))
        kept: list[str] = []
        used = 0
        for e in reversed(said):
            if not kept:
                e = _clip(e, room)
            if used + len(e) > room:
                break
            kept.insert(0, e)
            used += len(e)
        cut = len(said) - len(kept)
        parts = ["# The chat before this brief"]
        if task:
            parts.append("## The task as Ombro wrote it when it offered the brief\n\n" + task)
        parts.append(
            "## What was said, oldest first"
            + (f"\n\n(The chat is long: its first {cut} entries are left out.)" if cut else "")
        )
        text, _ = keys.scrub(self.home, "\n\n".join(parts + kept))
        return text.rstrip() + "\n"

    def chat_findings(self, room: int = BRIEF_FOUND_CHARS) -> str:
        """Ombro's replies and the results of what it read in this chat, newest kept first within
        `room`, each result cut to BRIEF_FOUND_EACH, returned oldest first."""
        items: list[str] = []
        calls: dict[str, str] = {}
        for exchange in self.exchanges:
            for m in exchange:
                if m.get("role") == "assistant":
                    for c in m.get("tool_calls") or []:
                        fn = c.get("function") or {}
                        calls[c.get("id", "")] = f"{fn.get('name', '?')} {fn.get('arguments', '')}".strip()
                    if (m.get("content") or "").strip():
                        items.append("You said: " + m["content"].strip())
                elif m.get("role") == "tool":
                    text = str(m.get("content") or "").strip()
                    if len(text) > BRIEF_FOUND_EACH:
                        text = text[:BRIEF_FOUND_EACH] + " […cut]"
                    items.append(f"You used {calls.get(m.get('tool_call_id', ''), 'a tool')}, which returned:\n{text}")
        kept: list[str] = []
        used = 0
        for item in reversed(items):
            if used + len(item) > room:
                break
            kept.insert(0, item)
            used += len(item)
        return "\n\n".join(kept)

    def _brief(self, crews: list[str], opening: str, revise: str | None = None, task: str | None = None) -> None:
        from ombro.interviews import BriefPurpose, start

        before: dict[str, Any] = {}  # a spec being changed keeps the files and the chat it was made with
        if revise and (old := self.home.specs_dir / f"{revise}.md").is_file():
            before = mdfile.read(old)[0]

        self.mode = "Brief"
        which = f" (starting from crew{'s' if len(crews) > 1 else ''} {', '.join(crews)})" if crews else ""
        self.ui.show(ModeChanged("Brief"))  # one conversation: the brief carries on in the chat, unannounced
        self.transcript.note(f"Switched to Brief mode{which}.")
        try:
            outcome = start(
                self.home,
                BriefPurpose(self.home, self.crew, self.base_limits, opening, crews=crews, revise=revise),
                self.crew,
                self.base_limits,
                ui=BriefModeUI(self.ui, self._stand_in_title),  # a chat can be a brief from its first words
                client_factory=self._client_factory,
                today=self.today_date,
                lookups=BriefLookups(self),
            )
        except (SetupError, ModelError) as e:
            self.ui.show(Failure(f"The brief could not start: {e}"))
            outcome = None
        self.mode = "Chat"
        if outcome is not None:  # the interview is part of this chat: kept in it, in order
            self.transcript.entries += interview_entries(getattr(outcome, "transcript", None), "Brief")
        if outcome is not None and outcome.confirmed:
            name = outcome.proposal.data["name"]
            self.specs.append(name)
            spec_path = self.home.specs_dir / f"{name}.md"
            if spec_path.is_file():  # the brief is given the files attached in this chat, and the chat itself
                meta, body = mdfile.read(spec_path)
                inputs = [*(before.get("inputs") or []), *(meta.get("inputs") or []), *self.attached]
                if inputs:
                    meta["inputs"] = list(dict.fromkeys(inputs))
                chats = [str(c) for c in before.get("from_chat") or []]
                if self.user_said:
                    chats.append(str(attachments.keep_chat(self.home, name, self.id, self.brief_chat(task))))
                if chats:
                    meta["from_chat"] = list(dict.fromkeys(chats))
                mdfile.write(spec_path, meta, body)
            if spec_path.is_file():  # an untitled chat takes the spec's title; a titled one keeps its own
                self.set_title(jobs.first_line(mdfile.read(spec_path)[1], 70) or name, "spec")
            # In the app, the session asks next whether to start it now, schedule it or leave it; on its
            # own (`ombro chat`), the command that starts it.
            later = "" if self.asks_after_brief else f" Start it with:  ombro start --spec {name}"
            self.ui.say(f"Spec saved as {name!r}.{later}", spaced=True, level="done")
            self.transcript.note(f"Brief mode ended: spec {name!r} saved (transcript {outcome.transcript}).")
            self.pending_note += (
                f"[App note: in Brief mode the user confirmed a spec, saved as {name!r}. It has not been started.]\n"
            )
            self.pending_note += self.interview_back(outcome, "the brief")
        else:
            detail = outcome.status if outcome is not None else "could not start"
            self.transcript.note(f"Brief mode ended without a spec ({detail}).")
            self.pending_note += "[App note: the user left Brief mode; no spec was saved.]\n"
            if outcome is not None:
                self.pending_note += self.interview_back(outcome, "the brief")
        # One conversation: the chat carries on, with no line to say so.
        self.ui.show(ModeChanged("Chat"))

    # -- transcript --------------------------------------------------------

    def interview_back(self, outcome, what: str) -> str:
        """An interview just held (a brief, a role), for the chat: it was you (Ombro) asking, so you
        know what was said, however it ended."""
        path = getattr(outcome, "transcript", None)
        try:
            text = mdfile.read(Path(path))[1].strip() if path else ""
        except (OSError, mdfile.FrontMatterError):
            text = ""
        if not text:
            return ""
        if len(text) > BRIEF_BACK_CHARS:
            text = "[…the start is cut]\n" + text[-BRIEF_BACK_CHARS:]
        ended = {"confirmed": "it was accepted and saved", "quit": "the user stopped it; nothing was written"}.get(
            getattr(outcome, "status", ""), f"it ended ({getattr(outcome, 'status', 'unknown')}); nothing was written"
        )
        return (
            f"[App note: {what} you just held with the user, in full ({ended}). You asked these questions "
            "and heard these answers; carry on from here as one conversation. To hold it again, call "
            "offer_role or offer_brief, and the user won't need to repeat themselves.]\n"
            + text
            + f"\n[End of {what}.]\n"
        )

    def _transcript_path(self) -> Path:
        """chats/new-chat-<date-time>.md until the chat has a title; then the title's words."""
        folder = self.home.chats_dir
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"new-chat-{self.stamp}.md"
        n = 2
        while path.exists():
            path = folder / f"new-chat-{self.stamp}-{n}.md"
            n += 1
        return path

    def _pick_chat(self, want: str) -> None:
        """/chats [part of a title]: past chats, starred ones first (with a star), then newest first, to reopen one."""
        from ombro import views

        past = [c for c in views.chat_list(self.home) if Path(c["path"]) != self.path]
        if want:
            past = [c for c in past if want.lower() in c["title"].lower() or want.lower() in c["name"]]
        if not past:
            self.ui.say("There are no other chats" + (f" matching '{want}'." if want else " yet."))
            return
        shown = past[:20]
        pick = self.ui.ask(
            Field(
                "chat",
                "Which chat would you like to carry on? (starred first, then newest)",
                "choice",
                default="1",
                invalid="Please choose one of the numbers shown.",
                mode="Chat",
                aside=True,
                options=[
                    Option(str(i), f"{STAR if c.get('pinned') else ''}{c['title']}  ({c['when']})")
                    for i, c in enumerate(shown, 1)
                ],
            )
        )
        self.reopen(Path(shown[int(pick) - 1]["path"]))
        self.ui.say(f"Here's '{self.title or 'that chat'}' again. Carry on where you left off.", level="lead")

    def _save(self) -> None:
        with self._lock:  # a consult's answer may land, and be saved, from its own thread
            self._save_now()

    def _save_now(self) -> None:
        if not self.transcript.entries and not self.path.exists():
            return  # nothing was said: no file, so the list of chats has no empty ones
        s = self.gate.snapshot()
        said = len(list(turns(self.transcript.entries)))
        unchanged = self.last_used and said == self.turns_seen
        updated = self.last_used if unchanged else utc_now()
        meta = {
            "kind": "chat",
            "labels": LABELS,
            "title": self.title or "",
            "titled_by": self.titled_by or "",
            "default_crew": self.crew,
            "started_at": self.transcript.started,
            "updated_at": updated,
            "ended": self.ended,
            "remembered": self.remembered,
            "specs_saved": self.specs,
            "id": self.id,
            "jobs": self.jobs,
            **({"attached": self.attached} if self.attached else {}),
            **({"via": self.via} if self.via else {}),
            **({"tainted": True} if self.tainted else {}),
            "refused_tools": sorted(set(self.refused)),
            "limits": {"max_tokens": self.limits.max_tokens, "tool_max_calls": self.limits.tool_max_calls},
            "usage": _add_usage(
                self.prior_usage,
                {k: s.get(k) for k in ("total_tokens", "input_tokens", "output_tokens", "model_calls", "tool_calls")},
            ),
        }
        body = (
            f"# {self.title or 'New chat'}\n\nReopen this chat with /chats, or `ombro chat --resume`.\n\n"
            + "\n\n".join(self.transcript.entries)
            + "\n"
        )
        text, _ = keys.scrub(self.home, mdfile.dump(meta, body))
        mdfile.write_atomic(self.path, text)
        self.last_used, self.turns_seen = updated, said
        if self.path != self._announced:  # first written, or renamed with its title
            self._announced = self.path
            try:
                self.on_saved(self.path)
            except Exception:  # noqa: BLE001 - telling a window must never stop a save
                pass
