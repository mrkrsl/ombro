"""How much a model can read at once (its context window, in tokens), so a chat can keep as much in view
as the model holds and no more.

Nothing here is a list of models. The size comes from the provider, in one of two ways:

- asked: Anthropic, OpenRouter, Groq, Mistral, Together and Google say it for each model (`discover`);
- learned: a provider that doesn't say refuses a request that is too long, and its refusal names the
  limit ("maximum context length is 128000 tokens", "prompt is too long: 215000 tokens > 200000
  maximum"). `learn` reads it from there.

Either way it is kept in `model-context.json` in the home folder, by address and model, so each model is
asked (or found out) once. A provider that refuses without naming a number is taken to hold a little
less than what was sent.
"""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

CHARS_PER_TOKEN = 3  # as client.estimate_tokens counts: generous, so a full window still fits
FILL = 0.9  # the share of the context a chat may use; the rest is the reply and room for error
UNKNOWN_CHARS = 700_000  # a chat's window when the model's size isn't known yet (~230,000 tokens)
FILE = "model-context.json"
_LOCK = threading.Lock()

# A provider's refusal because the request was longer than the model reads.
_OVERFLOW = re.compile(
    r"context[ _-]?(?:length|window)|prompt is too long|input is too long|too many (?:input )?tokens|"
    r"maximum context|exceeds? (?:the )?(?:model'?s? )?(?:maximum )?(?:context|input|token limit)|"
    r"reduce the length of the (?:messages|prompt|input)|request too large",
    re.IGNORECASE,
)
# The limit it names, most specific first.
_LIMIT = [
    re.compile(r">\s*([\d,]{4,})\s*(?:tokens\s*)?maximum", re.I),  # Anthropic: 215000 tokens > 200000 maximum
    re.compile(r"maximum (?:context|input)[a-z ]{0,20}?(?:is|of)\s*([\d,]{4,})", re.I),  # OpenAI and those like it
    re.compile(r"context (?:length|window|size)[a-z ]{0,20}?(?:is|of)\s*([\d,]{4,})", re.I),
    re.compile(r"(?:limit|maximum|max) (?:is|of)\s*([\d,]{4,})\s*tokens", re.I),
    re.compile(r"([\d,]{4,})\s*tokens? (?:limit|maximum|context)", re.I),
    re.compile(r"(?:limit|maximum)\D{0,40}?([\d,]{4,})", re.I),
]


def is_overflow(text: str) -> bool:
    return bool(_OVERFLOW.search(text or ""))


def named_limit(text: str) -> int | None:
    """The context size, in tokens, a too-long refusal names; None if it names none."""
    for pattern in _LIMIT:
        m = pattern.search(text or "")
        if m:
            n = int(m.group(1).replace(",", ""))
            if n >= 1000:
                return n
    return None


def _key(endpoint: str | None, model: str) -> str:
    return f"{(endpoint or '').rstrip('/')}|{model}"


def _path(home) -> Path:
    return Path(home.root) / FILE


def _read(home) -> dict[str, Any]:
    try:
        data = json.loads(_path(home).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def known(home, endpoint: str | None, model: str) -> int | None:
    """The model's context size in tokens, if it has been asked or learned."""
    got = _read(home).get(_key(endpoint, model))
    n = got.get("tokens") if isinstance(got, dict) else None
    return n if isinstance(n, int) and n > 0 else None


def remember(home, endpoint: str | None, model: str, tokens: int, how: str) -> None:
    """Keep a model's context size: `how` is "provider" (it said) or "learned" (from a refusal)."""
    from datetime import datetime, timezone

    with _LOCK:
        data = _read(home)
        data[_key(endpoint, model)] = {
            "tokens": int(tokens),
            "how": how,
            "when": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        path = _path(home)
        try:
            tmp = path.with_name(f".{path.name}.part")
            tmp.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
            tmp.replace(path)
        except OSError:
            pass  # a home that can't be written to still runs; the size is asked again next time


def learn(home, endpoint: str | None, model: str, error: str, sent_tokens: int) -> int | None:
    """After a too-long refusal: the model's context size, kept for next time. The number the refusal
    names, or, if it names none, three quarters of what was sent. None if this wasn't such a refusal."""
    if not is_overflow(error):
        return None
    named = named_limit(error)
    tokens = named if named else max(4_000, int(sent_tokens * 0.75))
    before = known(home, endpoint, model)
    if not named and before:
        tokens = min(tokens, before)  # each refusal without a number shrinks the guess
    remember(home, endpoint, model, tokens, "learned" if named else "guessed")
    return tokens


def discover(home, spec, client) -> int | None:
    """The model's context size, asked of the provider the first time and then kept. None when the provider
    doesn't say (it is learned from a refusal instead) or can't be reached."""
    endpoint = getattr(spec, "endpoint", None)
    model = getattr(spec, "model", "")
    if not model or getattr(spec, "api", "") == "fake":
        return known(home, endpoint, model)
    got = known(home, endpoint, model)
    if got:
        return got
    ask = getattr(client, "context_tokens", None)
    if ask is None:
        return None
    try:
        tokens = ask(timeout=10.0)
    except Exception:  # noqa: BLE001 - the size is a nicety: a failure to ask never stops a chat
        tokens = None
    if tokens:
        remember(home, endpoint, model, tokens, "provider")
    return tokens


def window_chars(tokens: int | None, overhead_chars: int, reply_tokens: int) -> int | None:
    """The characters of conversation a chat may keep in view for a model of this size, after its own
    instructions and tools (`overhead_chars`) and the reply. None when the size isn't known."""
    if not tokens:
        return None
    room = int(tokens * FILL) - min(reply_tokens, tokens // 4)
    return max(20_000, room * CHARS_PER_TOKEN - overhead_chars)


# What a provider's model list says of each model's context, by the names providers use.
LIST_FIELDS = ("context_length", "context_window", "max_context_length", "max_input_tokens", "input_token_limit")


def from_model_entry(entry: Any) -> int | None:
    """The context size in one entry of a provider's model list (OpenRouter, Groq, Mistral, Together)."""
    if not isinstance(entry, dict):
        return None
    for name in LIST_FIELDS:
        v = entry.get(name)
        if isinstance(v, int) and not isinstance(v, bool) and v >= 1000:
            return v
    top = entry.get("top_provider")  # OpenRouter also gives it per provider
    return from_model_entry(top) if isinstance(top, dict) else None
