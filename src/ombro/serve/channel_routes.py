"""Settings › Chat apps: the Telegram bot's token, pairing and settings, and starting its bridge.

The bridge runs in the serve that owns the home: the app's own serve in Local mode, the server's
in Remote mode (where the app runs no serve of its own). So in Remote mode this page shows, and
changes, the server's bot.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from starlette.routing import Route

from ombro import keys
from ombro.channels.base import ChannelError
from ombro.channels.store import APPROVE, CONTENT, KINDS, TELL, Store
from ombro.channels.telegram import TOKEN_KEY, Telegram

if TYPE_CHECKING:
    from ombro.serve.app import Serve

log = logging.getLogger("ombro.channels")


def default_factory(home):
    return Telegram(lambda: keys.get_key(home, TOKEN_KEY))


def default_probe(token: str) -> str:
    """The bot's username for a token, before it is kept. Raises ChannelError if it's wrong."""
    return Telegram(lambda: token).me()


def start_bridge(s: "Serve") -> None:
    """Start the bridge if a bot is set up and none is running. Never raises."""
    from ombro.channels.bridge import Bridge

    if s.bridge is not None and s.bridge.running:
        return
    if not s.home.exists() or not keys.get_key(s.home, TOKEN_KEY):
        return
    try:
        bridge = Bridge(s, s.channel_factory(s.home))
        bridge.start()
    except Exception as e:  # noqa: BLE001 - a chat app never stops serve starting
        log.warning("chat app couldn't start: %s", e)
        return
    s.bridge = bridge


def stop_bridge(s: "Serve") -> None:
    if s.bridge is not None:
        s.bridge.stop()


def view(s: "Serve") -> dict[str, Any]:
    st = Store(s.home).read()
    b = s.bridge
    has_token = bool(keys.get_key(s.home, TOKEN_KEY))
    return {
        "telegram": {
            "set": has_token,
            "bot": st.bot,
            "running": bool(b and b.running),
            "problem": (b.error if b else "") if has_token else "",
            "paired": st.paired,
            "username": st.username,
            "name": st.name,
            "code": st.live_code(Store(s.home).clock()) if not st.paired else "",
            "content": st.content,
            "tell": st.tell,
            "approve": st.approve,
            "keep_in_app": st.keep_in_app,
            "server": s.devices_mode,  # this serve is a server: the bot works with the laptop shut
        }
    }


def channel_routes(s: "Serve") -> list[Route]:
    from ombro.serve.app import HttpError, _handler, _need

    home = s.home

    def get(r) -> Any:
        return view(s)

    def set_token(r, data: dict[str, Any]) -> Any:
        token = str(_need(data, "token")).strip()
        if not token or any(c.isspace() for c in token) or ":" not in token:
            raise HttpError(400, "That doesn't look like a bot token. BotFather gives one like 123456789:AAE…")
        try:
            bot = s.channel_probe(token)
        except ChannelError as e:
            raise HttpError(400, f"Telegram didn't take that token. {e}") from None
        stop_bridge(s)
        old = Store(home).read()
        keys.set_key(home, TOKEN_KEY, token)
        if old.bot and old.bot != bot:  # a different bot: start again
            Store(home).forget()
        Store(home).change(bot=bot, offset=0 if old.bot != bot else old.offset)
        if not Store(home).read().paired:
            Store(home).new_code()
        start_bridge(s)
        return view(s)

    def remove(r) -> Any:
        stop_bridge(s)
        s.bridge = None
        keys.remove_key(home, TOKEN_KEY)
        Store(home).forget()
        return view(s)

    def new_code(r) -> Any:
        Store(home).new_code()
        return view(s)

    def unpair(r) -> Any:
        b = s.bridge
        if b is not None and b.running:
            b.cmd_unpair("")
        else:
            Store(home).unpair()
        Store(home).new_code()
        return view(s)

    def settings(r, data: dict[str, Any]) -> Any:
        changes: dict[str, Any] = {}
        if "content" in data:
            if data["content"] not in CONTENT:
                raise HttpError(400, f"content is one of {', '.join(CONTENT)}")
            changes["content"] = data["content"]
        if "tell" in data:
            tell = data["tell"]
            if not isinstance(tell, dict) or any(k not in TELL or not isinstance(v, bool) for k, v in tell.items()):
                raise HttpError(400, f"tell maps {', '.join(TELL)} to true or false")
            changes["tell"] = {**Store(home).read().tell, **tell}
        if "approve" in data:
            if data["approve"] not in APPROVE:
                raise HttpError(400, f"approve is one of {', '.join(APPROVE)}")
            changes["approve"] = data["approve"]
        if "keep_in_app" in data:
            kinds = data["keep_in_app"]
            if not isinstance(kinds, list) or any(k not in KINDS for k in kinds):
                raise HttpError(400, f"keep_in_app lists kinds from {', '.join(KINDS)}")
            changes["keep_in_app"] = list(dict.fromkeys(kinds))
        Store(home).change(**changes)
        return view(s)

    def restart(r) -> Any:
        stop_bridge(s)
        s.bridge = None
        start_bridge(s)
        return view(s)

    return [
        Route("/channels", _handler(get), methods=["GET"]),
        Route("/channels/telegram", _handler(set_token, with_body=True), methods=["PUT"]),
        Route("/channels/telegram", _handler(remove), methods=["DELETE"]),
        Route("/channels/telegram/code", _handler(new_code), methods=["POST"]),
        Route("/channels/telegram/unpair", _handler(unpair), methods=["POST"]),
        Route("/channels/telegram/settings", _handler(settings, with_body=True), methods=["PUT"]),
        Route("/channels/telegram/restart", _handler(restart), methods=["POST"]),
    ]
