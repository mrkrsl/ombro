"""A chat app's settings and state, kept with the home in secrets/channels.json (owner-only).

The bot's token is a key (keys.py, TELEGRAM_BOT_TOKEN), so it is scrubbed from what Ombro writes
like any other. This file keeps the rest: who is paired, the pairing code while there is one,
which Ombro chat the Telegram chat is, how far updates have been read, and the settings.

Pairing reuses pairing.py's codes (four characters, no look-alikes) with its own limits: a code
lasts an hour, and MAX_WRONG wrong codes in total throw it away.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from ombro.home import Home
from ombro.pairing import new_code, normal_code

CODE_SECONDS = 3600
MAX_WRONG = 10
CONTENT = ("full", "notify")
TELL = ("approvals", "jobs", "scheduled", "needs_you", "alerts")
APPROVE = ("on", "off", "some")  # approvals from the chat: all, none, or all but the kinds kept in the app
KINDS = ("external", "internal", "skills", "files", "forms")


@dataclass
class ChannelState:
    user: int = 0  # the one Telegram user allowed; 0 while none is paired
    chat: int = 0  # their private chat with the bot
    username: str = ""  # theirs, to show "Connected as @you"
    name: str = ""  # their first name, shown when they have no username
    bot: str = ""  # the bot's username
    code: str = ""
    code_made: float = 0.0
    code_wrong: int = 0
    offset: int = 0  # the last update read
    ombro_chat: str = ""  # the Ombro chat (its file's stem) the Telegram chat is
    content: str = "full"  # full | notify
    tell: dict[str, bool] = field(default_factory=lambda: {k: True for k in TELL})
    last_seen: float = 0.0  # when the bridge last ran, for the catch-up after time away
    approve: str = "on"  # on | off | some
    keep_in_app: list[str] = field(default_factory=list)  # with "some": the kinds approved only in the app
    # Approvals sent as messages, by a short key the buttons carry: {"ref", "message", "hash", "text"}.
    told: dict[str, dict] = field(default_factory=dict)
    next_key: int = 0
    synced: bool = False  # what waited when the bot was first set up has been noted (not sent)

    @property
    def paired(self) -> bool:
        return bool(self.user)

    def live_code(self, now: float) -> str:
        return self.code if self.code and now - self.code_made < CODE_SECONDS else ""

    def tells(self, what: str) -> bool:
        return bool(self.tell.get(what, True))


class Store:
    """One home's chat app state. Reads and writes are whole-file, under a lock."""

    def __init__(self, home: Home, name: str = "telegram", *, clock=time.time):
        self.home = home
        self.name = name
        self.clock = clock
        self._lock = threading.RLock()

    @property
    def path(self):
        return self.home.secrets / "channels.json"

    def _all(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, ValueError, OSError):
            return {}

    def read(self) -> ChannelState:
        with self._lock:
            d = self._all().get(self.name) or {}
        known = {k: v for k, v in d.items() if k in ChannelState.__dataclass_fields__}
        s = ChannelState(**known)
        s.tell = {k: bool(s.tell.get(k, True)) for k in TELL}
        if s.content not in CONTENT:
            s.content = "full"
        if s.approve not in APPROVE:
            s.approve = "on"
        s.keep_in_app = [k for k in s.keep_in_app if k in KINDS]
        return s

    def write(self, s: ChannelState) -> None:
        with self._lock:
            data = self._all()
            data[self.name] = asdict(s)
            self.home.ensure_secrets()
            tmp = self.path.with_name(self.path.name + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
            os.replace(tmp, self.path)

    def change(self, **kw: Any) -> ChannelState:
        with self._lock:
            s = self.read()
            for k, v in kw.items():
                setattr(s, k, v)
            self.write(s)
            return s

    # -- pairing -----------------------------------------------------------------

    def new_code(self) -> str:
        code = new_code()
        self.change(code=code, code_made=self.clock(), code_wrong=0)
        return code

    def pair(self, given: str, user: int, chat: int, username: str, name: str = "") -> str | None:
        """Pair this user with a code. Returns why not, or None when paired."""
        with self._lock:
            s = self.read()
            if s.paired:
                return "This bot is already paired. Unpair it in Ombro's Settings first."
            live = s.live_code(self.clock())
            if not live:
                return "There's no pairing code just now. Get one in Ombro: Settings › Chat apps."
            if normal_code(given) != normal_code(live):
                s.code_wrong += 1
                if s.code_wrong >= MAX_WRONG:
                    s.code = ""
                    self.write(s)
                    return "Too many wrong codes, so that one no longer works. Get a new one in Settings."
                self.write(s)
                return "That code isn't right. Check it in Settings › Chat apps."
            s.user, s.chat, s.username, s.name = user, chat, username, name
            s.code, s.code_wrong = "", 0
            self.write(s)
            return None

    def unpair(self) -> None:
        self.change(user=0, chat=0, username="", name="", ombro_chat="", told={}, synced=False)

    def forget(self) -> None:
        """The bot is removed: everything about it goes, its settings included."""
        with self._lock:
            data = self._all()
            if data.pop(self.name, None) is not None:
                tmp = self.path.with_name(self.path.name + ".tmp")
                fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=2)
                os.replace(tmp, self.path)
