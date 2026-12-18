"""What each provider said when last asked for its models: when that was, and which of the models
set up here it no longer offers.

Kept in `model-checks.json` in the home folder, by connection (never a key's value, only its name).
`ombro serve` asks each provider about once a day (`models.refresh_due`); Settings marks the models
in `missing`, so you hear that one was retired before a job fails on it.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Iterable

from ombro import mdfile

FILE = "model-checks.json"
EVERY = 24 * 3600
# What OpenRouter takes after a model's name without listing each one: how to route the call.
ROUTING = re.compile(r":(nitro|floor|online|exacto)$")


def _path(home) -> Path:
    return Path(home.root) / FILE


def _key(conn: dict[str, Any]) -> str:
    return "|".join(str(conn.get(k) or "") for k in ("api", "endpoint", "key"))


def _read(home) -> dict[str, Any]:
    try:
        data = json.loads(_path(home).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _entry(home, conn: dict[str, Any]) -> dict[str, Any]:
    got = _read(home).get(_key(conn))
    return got if isinstance(got, dict) else {}


def missing(home, conn: dict[str, Any]) -> set[str]:
    """The model ids of this connection its provider no longer listed when last asked."""
    got = _entry(home, conn).get("missing")
    return {str(m) for m in got} if isinstance(got, list) else set()


def due(home, conn: dict[str, Any], now: float | None = None) -> bool:
    """Whether a day has passed since the provider last answered (or it never has)."""
    when = _entry(home, conn).get("when")
    now = time.time() if now is None else now
    return not isinstance(when, (int, float)) or not 0 <= now - when < EVERY


def record(home, conn: dict[str, Any], gone: Iterable[str], current: list[dict[str, Any]]) -> None:
    """Keep an answer. Connections no longer set up (not in `current`) are dropped."""
    keep = {_key(c) for c in current} | {_key(conn)}
    data = {k: v for k, v in _read(home).items() if k in keep}
    data[_key(conn)] = {"when": int(time.time()), "missing": sorted(gone)}
    try:
        mdfile.write_atomic(_path(home), json.dumps(data, indent=1, sort_keys=True) + "\n")
    except OSError:
        pass  # a home that can't be written to still runs; the provider is asked again


def offered(model: str, ids: Iterable[str]) -> bool:
    """Whether a provider's list covers this model, allowing for the other names it takes: Google's
    with or without models/, OpenRouter's routing suffixes, and a name without its date, or with -latest."""
    model = ROUTING.sub("", model.removeprefix("models/"))
    listed = {i.removeprefix("models/") for i in ids}
    if model in listed:
        return True
    dated = re.compile(re.escape(model.removesuffix("-latest")) + r"-(\d{8}|\d{4}-\d{2}-\d{2})$")
    return any(dated.match(i) for i in listed)
