"""Telegram, through the Bot API: plain HTTPS calls, long polling, no library and no public address.

The token is read at the moment of each call (keys.py), never kept or logged; errors are said
without the URL, which carries it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import httpx

from ombro.channels.base import ChannelError, Incoming, Rows, Sent

API = "https://api.telegram.org"
TOKEN_KEY = "TELEGRAM_BOT_TOKEN"


def _markup(buttons: Rows | None) -> dict[str, Any] | None:
    if buttons is None:
        return None
    return {"inline_keyboard": [[{"text": b.label, "callback_data": b.data} for b in row] for row in buttons.rows]}


class Telegram:
    name = "telegram"
    upload_limit = 50 * 1024 * 1024
    download_limit = 20 * 1024 * 1024
    text_limit = 4096

    def __init__(self, token: Callable[[], str | None], *, transport: httpx.BaseTransport | None = None):
        self._token = token
        self.transport = transport

    def _url(self, method: str) -> str:
        token = self._token()
        if not token:
            raise ChannelError("No Telegram bot token is set.", retry=False)
        return f"{API}/bot{token}/{method}"

    def _call(self, method: str, data: dict[str, Any] | None = None, *, timeout: float = 30, files=None) -> Any:
        body = {k: v for k, v in (data or {}).items() if v is not None}
        try:
            with httpx.Client(transport=self.transport, timeout=httpx.Timeout(timeout, connect=15)) as http:
                if files:
                    form = {k: (json.dumps(v) if isinstance(v, (dict, list)) else str(v)) for k, v in body.items()}
                    r = http.post(self._url(method), data=form, files=files)
                else:
                    r = http.post(self._url(method), json=body)
        except httpx.TimeoutException:
            raise ChannelError("Telegram didn't answer in time.") from None
        except httpx.HTTPError as e:
            raise ChannelError(f"Telegram couldn't be reached ({type(e).__name__}).") from None
        try:
            out = r.json()
        except ValueError:
            raise ChannelError(f"Telegram sent something unexpected (HTTP {r.status_code}).") from None
        if not out.get("ok"):
            what = str(out.get("description") or f"HTTP {r.status_code}")
            # 401: the token is wrong or was revoked. 409: another bridge is polling this bot.
            if r.status_code in (401, 404):
                raise ChannelError(
                    "Telegram didn't accept the bot's token. If it was revoked in BotFather, "
                    "remove the bot here and add it again with the new token.",
                    retry=False,
                )
            raise ChannelError(f"Telegram said: {what}", retry=r.status_code != 409)
        return out.get("result")

    def me(self) -> str:
        return str(self._call("getMe", timeout=15).get("username") or "")

    def receive(self, after: int, wait: float) -> list[Incoming]:
        updates = self._call(
            "getUpdates",
            {"offset": after + 1, "timeout": int(wait), "allowed_updates": ["message", "callback_query"]},
            timeout=wait + 15,
        )
        return [i for i in (_incoming(u) for u in updates or []) if i is not None]

    def send(self, chat: int, html: str, buttons: Rows | None = None) -> Sent:
        m = self._call(
            "sendMessage",
            {
                "chat_id": chat,
                "text": html,
                "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
                "reply_markup": _markup(buttons),
            },
        )
        return Sent(chat, int(m["message_id"]))

    def edit(self, chat: int, message: int, html: str, buttons: Rows | None = None) -> None:
        try:
            self._call(
                "editMessageText",
                {
                    "chat_id": chat,
                    "message_id": message,
                    "text": html,
                    "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True},
                    "reply_markup": _markup(buttons) or {"inline_keyboard": []},
                },
            )
        except ChannelError as e:
            if "message is not modified" not in str(e):
                raise

    def send_file(self, chat: int, path: Path, caption: str = "") -> Sent:
        with open(path, "rb") as f:
            m = self._call(
                "sendDocument",
                {"chat_id": chat, "caption": caption or None, "parse_mode": "HTML" if caption else None},
                files={"document": (path.name, f)},
                timeout=300,
            )
        return Sent(chat, int(m["message_id"]))

    def answer_tap(self, tap_id: str, text: str = "") -> None:
        self._call("answerCallbackQuery", {"callback_query_id": tap_id, "text": text or None}, timeout=15)

    def typing(self, chat: int) -> None:
        self._call("sendChatAction", {"chat_id": chat, "action": "typing"}, timeout=15)

    def download(self, file_id: str) -> bytes:
        f = self._call("getFile", {"file_id": file_id})
        path = f.get("file_path")
        if not path:
            raise ChannelError("Telegram didn't give the file.", retry=False)
        token = self._token()
        try:
            with httpx.Client(transport=self.transport, timeout=httpx.Timeout(300, connect=15)) as http:
                r = http.get(f"{API}/file/bot{token}/{path}")
        except httpx.HTTPError as e:
            raise ChannelError(f"The file couldn't be fetched ({type(e).__name__}).") from None
        if r.status_code != 200:
            raise ChannelError(f"The file couldn't be fetched (HTTP {r.status_code}).")
        return r.content


def _incoming(u: dict[str, Any]) -> Incoming | None:
    uid = int(u.get("update_id") or 0)
    if "callback_query" in u:
        q = u["callback_query"]
        m = q.get("message") or {}
        chat = m.get("chat") or {}
        return Incoming(
            uid,
            int((q.get("from") or {}).get("id") or 0),
            int(chat.get("id") or 0),
            private=chat.get("type") == "private",
            tap=str(q.get("data") or ""),
            tap_id=str(q.get("id") or ""),
            message=int(m.get("message_id") or 0),
            sent=float(m.get("date") or 0),
            username=str((q.get("from") or {}).get("username") or ""),
            name=str((q.get("from") or {}).get("first_name") or ""),
        )
    m = u.get("message")
    if not m:
        return Incoming(uid, 0, 0, private=False)  # something we didn't ask for: read past it
    chat = m.get("chat") or {}
    i = Incoming(
        uid,
        int((m.get("from") or {}).get("id") or 0),
        int(chat.get("id") or 0),
        private=chat.get("type") == "private",
        text=str(m.get("text") or m.get("caption") or ""),
        sent=float(m.get("date") or 0),
        username=str((m.get("from") or {}).get("username") or ""),
        name=str((m.get("from") or {}).get("first_name") or ""),
    )
    if m.get("document"):
        d = m["document"]
        i.file_id, i.file_name, i.file_size = (
            d.get("file_id", ""),
            d.get("file_name") or "file",
            int(d.get("file_size") or 0),
        )
    elif m.get("photo"):
        p = m["photo"][-1]  # the largest
        i.file_id, i.file_name, i.file_size = p.get("file_id", ""), f"photo-{i.id}.jpg", int(p.get("file_size") or 0)
    return i
