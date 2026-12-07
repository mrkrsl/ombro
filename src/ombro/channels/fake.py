"""A chat app for tests: messages are put in by the test, and what the bridge sends is kept."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from ombro.channels.base import ChannelError, Incoming, Rows, Sent


class FakeChat:
    name = "telegram"  # it stands in for Telegram
    upload_limit = 50 * 1024 * 1024
    download_limit = 20 * 1024 * 1024
    text_limit = 4096

    def __init__(self, username: str = "invented_ombro_bot"):
        self.username = username
        self.inbox: list[Incoming] = []
        self.sent: list[dict] = []  # each: {"chat", "message", "html", "buttons"} or {"file": path}
        self.edits: list[dict] = []
        self.taps: list[tuple[str, str]] = []
        self.files: dict[str, bytes] = {}
        self.typings = 0
        self.next_id = 1
        self.next_message = 100
        self.lock = threading.Lock()
        self.arrived = threading.Condition(self.lock)
        self.bad_token = False

    # -- the test's side -------------------------------------------------------

    def say(self, user: int, text: str = "", *, chat: int | None = None, private: bool = True, **kw) -> Incoming:
        with self.lock:
            i = Incoming(self.next_id, user, chat or user, private, text=text, sent=kw.pop("sent", time.time()), **kw)
            self.next_id += 1
            self.inbox.append(i)
            self.arrived.notify_all()
            return i

    def tap(self, user: int, data: str, message: int = 0) -> Incoming:
        return self.say(user, tap=data, tap_id=f"tap-{self.next_id}", message=message)

    def texts(self) -> list[str]:
        with self.lock:
            return [m.get("html", "") for m in self.sent]

    def wait_for(self, test, timeout: float = 15.0) -> dict:
        """The first message sent (from the start) that passes the test."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                for m in self.sent:
                    if test(m):
                        return m
            time.sleep(0.02)
        raise AssertionError(f"not sent in {timeout}s; sent: {[m.get('html', m.get('file')) for m in self.sent][-10:]}")

    # -- the adapter -------------------------------------------------------------

    def me(self) -> str:
        if self.bad_token:
            raise ChannelError("Telegram said: Unauthorized", retry=False)
        return self.username

    def receive(self, after: int, wait: float) -> list[Incoming]:
        with self.arrived:
            out = [i for i in self.inbox if i.id > after]
            if not out:
                self.arrived.wait(min(wait, 0.1))
                out = [i for i in self.inbox if i.id > after]
            return out

    def _keep(self, entry: dict) -> Sent:
        with self.lock:
            self.next_message += 1
            entry["message"] = self.next_message
            self.sent.append(entry)
            return Sent(entry.get("chat", 0), self.next_message)

    def send(self, chat: int, html: str, buttons: Rows | None = None) -> Sent:
        return self._keep({"chat": chat, "html": html, "buttons": buttons})

    def edit(self, chat: int, message: int, html: str, buttons: Rows | None = None) -> None:
        with self.lock:
            self.edits.append({"chat": chat, "message": message, "html": html, "buttons": buttons})

    def send_file(self, chat: int, path: Path, caption: str = "") -> Sent:
        return self._keep({"chat": chat, "file": str(path), "html": caption})

    def answer_tap(self, tap_id: str, text: str = "") -> None:
        with self.lock:
            self.taps.append((tap_id, text))

    def typing(self, chat: int) -> None:
        self.typings += 1

    def download(self, file_id: str) -> bytes:
        return self.files[file_id]
