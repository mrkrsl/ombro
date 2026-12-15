"""What Ombro is doing right now, while it works on a turn: the live view an interface shows under
the conversation (the thinking line, and the reply as it streams in).

A `Watch` follows one turn: every model call in it (their pieces, through `delta`), each tool it
runs, and the time since it began. It hands the interface a `Live` event, at most a few times a
second, and again at once whenever the phase changes:

    waiting   a model call is sent and nothing has come back yet
    thinking  the model is thinking (`thinking` holds the latest of it, where the provider shows any)
    writing   the reply is coming in (`text` holds it so far)
    tool      a tool is running, or the model is asking for one (`tool` is its name)

`line` is what the thinking line says, in words: "Waiting for DeepSeek", a few words from the
latest thinking (changed no more often than every few seconds, so it can be read), "Writing", or
what the tool does ("Searching the web for “rye bread”"). `line_for` and `phrase` say how.

`tokens` is the turn's output so far: recorded figures for the calls that finished, plus a running
estimate for the one under way (`estimated` says so). `started` is when the turn began (epoch
seconds), so an interface can show a timer that keeps going between updates.

Nothing here is saved: the transcript records the finished reply, as before. A call tried again
starts its live view over.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Callable

from ombro.client import Delta
from ombro.ui import Live

THINKING_KEEP = 400  # the end of the thinking a Live event carries
TEXT_EVERY = 0.2  # seconds between updates that only add text or thinking
TOOL_ARGS_KEEP = 300  # the start of a tool call's arguments a Live event carries
PHRASE_EVERY = 2.5  # seconds a phrase from the thinking stays before the next takes its place
PHRASE_WORDS = 8


class Watch:
    def __init__(
        self,
        send: Callable[[Live | None], None],
        *,
        provider: str = "",
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ):
        self.send = send
        self.provider = provider  # who a call waits for, as the line names it ("DeepSeek")
        self.phrase = ""  # the words from the thinking the line shows now
        self.phrase_at = -PHRASE_EVERY
        self.clock = clock
        self.started = wall()
        self.lock = threading.Lock()
        self.done_tokens = 0  # output tokens of the turn's finished calls
        self.call_tokens = 0
        self.phase = "waiting"
        self.text = ""
        self.thinking = ""
        self.tool = ""
        self.tool_args = ""
        self.last_sent = 0.0
        self.ended = False

    # -- what happens ----------------------------------------------------------

    def call_started(self) -> None:
        with self.lock:
            self.call_tokens = 0
            self.text = self.thinking = self.tool = self.tool_args = self.phrase = ""
            self._set("waiting")

    def delta(self, d: Delta) -> None:
        """A piece of the call under way (the clients' `on_delta`)."""
        with self.lock:
            if self.ended:
                return
            if d.kind == "restart":
                self.call_tokens = 0
                self.text = self.thinking = self.tool = self.tool_args = self.phrase = ""
                self._set("waiting")
                return
            self.call_tokens = d.out_tokens
            if d.kind == "thinking":
                self.thinking = (self.thinking + d.text)[-THINKING_KEEP:]
                if self.clock() - self.phrase_at >= PHRASE_EVERY or not self.phrase:
                    words = phrase(self.thinking)
                    if words and words != self.phrase:
                        self.phrase, self.phrase_at = words, self.clock()
                self._set("thinking")
            elif d.kind == "text":
                self.text += d.text
                self._set("writing")
            elif d.kind == "tool":
                if d.name and d.name != self.tool:
                    self.tool, self.tool_args = d.name, ""
                if len(self.tool_args) < TOOL_ARGS_KEEP:
                    self.tool_args = (self.tool_args + d.text)[:TOOL_ARGS_KEEP]
                self._set("tool")

    def call_ended(self, out_tokens: int, tool: str = "") -> None:
        """The call's reply is whole: its figure replaces the estimate. Nothing is sent: the reply
        itself comes next (and the window puts it where its draft was), or the tool it asks for."""
        with self.lock:
            self.done_tokens += max(0, int(out_tokens or 0))
            self.call_tokens = 0
            self.thinking = ""
            if tool:
                self.tool, self.tool_args = tool, ""
            self.phase = "tool" if tool else "waiting"

    def tool_running(self, name: str, args: str = "") -> None:
        """A tool runs. The reply's words are said by now, or hidden behind an offer: the draft goes."""
        with self.lock:
            self.text = ""
            self.tool, self.tool_args = name, args[:TOOL_ARGS_KEEP]
            self._set("tool", force=True)

    def end(self) -> None:
        with self.lock:
            if self.ended:
                return
            self.ended = True
        try:
            self.send(None)
        except Exception:  # noqa: BLE001 - an interface's mistake never stops the chat
            pass

    # -- what is sent ----------------------------------------------------------

    def event(self) -> Live:
        return Live(
            phase=self.phase,
            started=self.started,
            tokens=self.done_tokens + self.call_tokens,
            estimated=self.call_tokens > 0,
            text=self.text,
            thinking=self.thinking,
            tool=self.tool,
            tool_args=self.tool_args,
            line=line_for(self.phase, self.phrase, self.tool, self.tool_args, self.provider),
        )

    def _set(self, phase: str, force: bool = False) -> None:
        now = self.clock()
        changed = phase != self.phase
        self.phase = phase
        if self.ended or not (force or changed or now - self.last_sent >= TEXT_EVERY):
            return
        self.last_sent = now
        try:
            self.send(self.event())
        except Exception:  # noqa: BLE001 - an interface's mistake never stops the chat
            pass


# -- the line, in words ------------------------------------------------------------------------

_FILLER = re.compile(
    r"^(?:(?:ok(?:ay)?|so|alright|right|hmm+|well|wait)\b[,.!:]?\s*)+",
    re.IGNORECASE,
)
_MARKS = re.compile(r"[*_`#>|~]+")
_CLAUSE_END = re.compile(r"(?<=[.!?;:])\s+|\n+")


def phrase(thinking: str, words: int = PHRASE_WORDS) -> str:
    """A few words from the latest of the model's thinking, for the thinking line: its last finished
    clause (or the one under way, once it has `words` words), without Markdown or filler, cut to
    `words` words. "" when there's nothing worth showing yet."""
    text = _MARKS.sub("", thinking or "")
    clauses = [c.strip() for c in _CLAUSE_END.split(text) if c.strip()]
    if not clauses:
        return ""
    last = clauses[-1]
    done = text.rstrip()[-1:] in ".!?;:"
    pick = ""
    if done or len(last.split()) >= words:
        pick = last
    elif len(clauses) > 1:
        pick = clauses[-2]
    pick = _FILLER.sub("", pick.rstrip(".!?;:,")).strip(" \"'“”‘’()-")
    found = pick.split()
    if len(found) < 2:
        return ""
    out = " ".join(found[:words])
    out = out[0].upper() + out[1:]
    return out + ("…" if len(found) > words else "")


def _arg(args: str, key: str) -> str:
    """One string argument from a tool call's arguments, which may be only their start."""
    m = re.search(rf'"{key}"\s*:\s*"((?:[^"\\]|\\.)*)', args or "")
    if not m:
        return ""
    try:
        value = json.loads(f'"{m.group(1)}"')
    except ValueError:
        value = m.group(1)
    return " ".join(str(value).split())


def _short(value: str, n: int = 40) -> str:
    return value if len(value) <= n else value[: n - 1].rstrip() + "…"


def _quoted(value: str) -> str:
    return f"“{_short(value)}”" if value else ""


def _host(url: str) -> str:
    from urllib.parse import urlparse

    host = (urlparse(url if "://" in url else f"https://{url}").hostname or "").removeprefix("www.")
    return host or _short(url)


def _file(path: str) -> str:
    return _short(path.rstrip("/").rsplit("/", 1)[-1]) if path else ""


def _words(name: str) -> str:
    return " ".join(name.replace("_", " ").replace("-", " ").split())


def tool_line(tool: str, args: str = "") -> str:
    """What a tool does, as the thinking line says it: "Searching the web for “rye bread”". "" for one
    that says nothing of its own (an offer, which asks you next)."""
    name = tool.replace("__", ".")
    q, path, url = _arg(args, "query"), _arg(args, "path"), _arg(args, "url")
    if name.startswith(("offer_", "settings.")) or name in (
        "suggest_next",
        "no_next",
        "no_update",
        "no_skill",
        "insufficient",
    ):
        return ""
    simple = {
        "web.search": f"Searching the web for {_quoted(q)}" if q else "Searching the web",
        "web.fetch": f"Reading {_host(url)}" if url else "Reading a web page",
        "browser.open": f"Opening {_host(url)}" if url else "Opening a page",
        "browser.click": "Clicking on the page",
        "browser.type": "Typing into the page",
        "browser.submit": "Sending the form",
        "browser.screenshot": "Looking at the page",
        "browser.hand_over": "Handing the browser to you",
        "memory.search": f"Searching past work for {_quoted(q)}" if q else "Searching past work",
        "memory.list": "Looking through past work",
        "memory.read": f"Reading {_file(path)}" if path else "Reading past work",
        "circle.search": "Searching your circle's updates",
        "code.run": "Running code",
        "skills.read": f"Reading the {_short(_arg(args, 'name'))} skill" if _arg(args, "name") else "Reading a skill",
        "skills.propose": "Thinking about a skill",
        "tools.load": "Getting tools ready",
        "ask_crew": f"Asking the {_words(_arg(args, 'role'))}" if _arg(args, "role") else "Asking the crew",
        "brief": f"Briefing the {_words(_arg(args, 'role'))}" if _arg(args, "role") else "Briefing the crew",
        "red_team": "Asking the Red team",
        "finish": "Wrapping up",
        "ask": "Asking you",
        "propose": "Putting it together",
        "keep_notes": "Updating notes",
        "memory.write_notes": "Updating notes",
        "memory.edit_notes": "Updating notes",
    }
    if name in simple:
        return simple[name]
    area, _, action = name.partition(".")
    if area in ("folders", "workspace"):
        where = _file(path) or ("your shared folders" if area == "folders" else "the workspace")
        verbs = {
            "list": "Looking in",
            "read": "Reading",
            "write": "Writing",
            "edit": "Editing",
            "copy": "Copying",
            "set_aside": "Setting aside",
            "place": "Placing",
        }
        return f"{verbs.get(action, 'Using')} {where}"
    if action:  # a connected tool: an MCP server's, an API's, Composio's
        return f"Using {_words(area)}: {_short(_words(action.replace('.', ' ')), 30)}"
    return f"Using {_short(_words(name), 30)}"


def line_for(phase: str, phrase_now: str, tool: str, tool_args: str, provider: str = "") -> str:
    """The thinking line's words for a moment of the turn."""
    if phase == "waiting":
        return f"Waiting for {provider}" if provider else "Waiting for the model"
    if phase == "writing":
        return "Writing"
    if phase == "tool":
        return tool_line(tool, tool_args) or "Thinking"
    return phrase_now or "Thinking"


_VENDORS = {
    "anthropic": "Claude",
    "openai": "OpenAI",
    "google": "Gemini",
    "deepseek": "DeepSeek",
    "mistralai": "Mistral",
    "meta-llama": "Llama",
    "x-ai": "Grok",
    "qwen": "Qwen",
    "moonshotai": "Kimi",
    "z-ai": "GLM",
}
_HOSTS = {
    "api.anthropic.com": "Claude",
    "api.deepseek.com": "DeepSeek",
    "api.openai.com": "OpenAI",
    "generativelanguage.googleapis.com": "Gemini",
    "api.mistral.ai": "Mistral",
    "api.groq.com": "Groq",
    "api.x.ai": "Grok",
    "api.together.xyz": "Together",
}


def provider_name(spec) -> str:
    """Who a model call waits for, as the thinking line names it: "DeepSeek", "Claude", "your
    local model". Through OpenRouter, the model's maker."""
    from urllib.parse import urlparse

    api = getattr(spec, "api", "")
    if api == "chatgpt":
        return "ChatGPT"
    if api == "fake":
        return "the model"
    if api == "anthropic":
        return "Claude"
    host = (urlparse(getattr(spec, "endpoint", "") or "").hostname or "").lower()
    model = (getattr(spec, "model", "") or "").lower().lstrip("~")
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return "your local model"
    if host == "openrouter.ai" or host.endswith(".openrouter.ai"):
        return _VENDORS.get(model.split("/", 1)[0], "OpenRouter") if "/" in model else "OpenRouter"
    if host in _HOSTS:
        return _HOSTS[host]
    parts = host.split(".")
    return parts[-2].capitalize() if len(parts) >= 2 else "the model"


def facts(live: Live | None, wall: float | None = None) -> str:
    """The timer and token count, as the thinking line shows them: "23s · ~1.4k tokens"."""
    if live is None:
        return ""
    seconds = max(0, int((time.time() if wall is None else wall) - live.started))
    out = f"{seconds}s" if seconds < 60 else f"{seconds // 60}m {seconds % 60:02d}s"
    t = live.tokens or 0
    if t > 0:
        out += f" · {'~' if live.estimated else ''}{t if t < 1000 else f'{t / 1000:.1f}k'} tokens"
    return out


NOW_FILE = "now.json"
NOW_EVERY = 1.0  # seconds between writes of a job's now.json


def job_now_writer(job_dir: Path, role: str, every: float = NOW_EVERY) -> Callable[[Live | None], None]:
    """For a job, which runs in its own process: what a step is doing right now, in the job's
    folder as now.json (the Live event and the role), written at most once a second and removed
    when the step's model call ends. The app reads it to show the job's thinking line."""
    path = Path(job_dir) / NOW_FILE
    last = [0.0]

    def send(event: Live | None) -> None:
        try:
            if event is None:
                path.unlink(missing_ok=True)
                return
            t = time.monotonic()
            if t - last[0] < every:
                return
            last[0] = t
            data = {**event.to_dict(), "role": role}
            data["text"] = data["text"][-THINKING_KEEP:]  # the job's report has the words; this is a glimpse
            tmp = path.with_name(f".{NOW_FILE}.{os.getpid()}")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            pass  # a glimpse that couldn't be written never stops the job

    return send


def job_now(job_dir: Path) -> dict | None:
    """A job's now.json, or None if no step is under way (or it can't be read)."""
    try:
        data = json.loads((Path(job_dir) / NOW_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
