"""What an adapter for one chat app does, and the messages that pass through it.

An adapter knows one chat app's API and nothing about Ombro. The bridge calls it from its own
threads: `receive` from the one that listens, everything else from the one that sends.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


class ChannelError(Exception):
    """The chat app refused a call or couldn't be reached. `retry` is false when trying again won't help
    (a token that was revoked, a second bridge on the same bot)."""

    def __init__(self, message: str, *, retry: bool = True):
        super().__init__(message)
        self.retry = retry


@dataclass
class Button:
    label: str
    data: str  # sent back when tapped; Telegram allows 64 bytes


@dataclass
class Incoming:
    """Something that arrived: a message (text, and any file) or a tap on a button."""

    id: int  # the app's own number for it, to read on from
    user: int  # who sent it
    chat: int  # where
    private: bool = True  # a one-to-one chat with the bot (not a group)
    text: str = ""
    tap: str = ""  # a button's data
    tap_id: str = ""  # to answer the tap (it stops the button spinning)
    message: int = 0  # the message a tapped button is on
    file_id: str = ""  # a photo or file sent
    file_name: str = ""
    file_size: int = 0
    sent: float = 0.0  # when it was sent (Unix time)
    username: str = ""
    name: str = ""  # their first name, for those with no username


@dataclass
class Sent:
    chat: int
    message: int


@dataclass
class Rows:
    """Buttons, in rows."""

    rows: list[list[Button]] = field(default_factory=list)


class Adapter(Protocol):
    name: str  # telegram
    upload_limit: int  # bytes a bot may send as a file
    download_limit: int  # bytes a bot may fetch of a file sent to it
    text_limit: int  # characters in one message

    def me(self) -> str:
        """The bot's username. Raises ChannelError if the token is wrong."""

    def receive(self, after: int, wait: float) -> list[Incoming]:
        """What arrived after `after`, waiting up to `wait` seconds for something."""

    def send(self, chat: int, html: str, buttons: Rows | None = None) -> Sent: ...

    def edit(self, chat: int, message: int, html: str, buttons: Rows | None = None) -> None: ...

    def send_file(self, chat: int, path: Path, caption: str = "") -> Sent: ...

    def answer_tap(self, tap_id: str, text: str = "") -> None: ...

    def typing(self, chat: int) -> None: ...

    def download(self, file_id: str) -> bytes: ...
