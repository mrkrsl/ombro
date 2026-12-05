"""Ready-made skills by Ombro: the skills published at github.com/mrkrsl/ombro-skills, offered to add
with one click instead of downloading a .zip.

Nothing is installed or kept on disk until the user picks a skill. The list is the skills.json on the
repository's latest release (its title, one-line summary, version and each zip's sha256), read at most
once an hour while the process runs, so a new release reaches everyone without an update to the app.
Adding one downloads only its zip, checks it against the sha256 the list gives, then goes through the
same checks and copying as any other import (`skills_cmd.import_files`).
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from typing import Any

import httpx

from ombro import skills
from ombro.home import Home

RELEASE = "https://github.com/mrkrsl/ombro-skills/releases/latest/download/"
INDEX = "skills.json"
FORMAT = 1
CACHE_SECONDS = 3600.0
TIMEOUT = 15.0
INDEX_MAX_BYTES = 1024 * 1024
LABEL = "Ombro's ready-made skills"

TRANSPORT: httpx.BaseTransport | None = None  # tests put a fake GitHub here; nothing else sets it

_lock = threading.Lock()
_cache: tuple[float, list[dict[str, Any]]] | None = None


class CatalogueError(skills.SkillError):
    """Shown to the user as it is."""


def _base() -> str:
    """Where the list and zips are read from. OMBRO_SKILLS_URL points it at another copy, for testing."""
    base = os.environ.get("OMBRO_SKILLS_URL", "").strip() or RELEASE
    return base if base.endswith("/") else base + "/"


def _get(name: str, max_bytes: int) -> bytes:
    url = _base() + name
    try:
        with httpx.Client(transport=TRANSPORT, follow_redirects=True, timeout=TIMEOUT) as client:
            with client.stream("GET", url, headers={"User-Agent": "Ombro"}) as r:
                if r.status_code >= 400:
                    raise CatalogueError(f"the skills library answered {r.status_code} for {name}")
                data = b""
                for chunk in r.iter_bytes():
                    data += chunk
                    if len(data) > max_bytes:
                        raise CatalogueError(f"{name} from the skills library is too big")
                return data
    except httpx.HTTPError as e:
        raise CatalogueError(f"the skills library couldn't be reached ({type(e).__name__})") from None


def _entries(raw: bytes) -> list[dict[str, Any]]:
    import json

    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CatalogueError("the skills library's list couldn't be read") from None
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("skills"), list):
        raise CatalogueError("the skills library's list is in a newer format: update Ombro to see it")
    out = []
    for e in data["skills"]:
        if not isinstance(e, dict):
            continue
        name = str(e.get("name") or "")
        sha = str(e.get("sha256") or "").lower()
        zip_name = str(e.get("zip") or "")
        if not skills.NAME.match(name) or len(sha) != 64 or zip_name != f"{name}.zip":
            continue  # never a path of its own choosing, and never without a checksum
        out.append(
            {
                "name": name,
                "title": str(e.get("title") or name.replace("-", " ").capitalize()),
                "summary": " ".join(str(e.get("summary") or e.get("description") or "").split()),
                "version": str(e.get("version") or ""),
                "use_case": str(e.get("use_case") or "") or None,
                "zip": zip_name,
                "sha256": sha,
            }
        )
    return out


def clear_cache() -> None:
    global _cache
    with _lock:
        _cache = None


def entries(fresh: bool = False) -> list[dict[str, Any]]:
    """Every skill on the latest release. A failed read falls back to the last good one, if any."""
    global _cache
    with _lock:
        if _cache and not fresh and time.monotonic() - _cache[0] < CACHE_SECONDS:
            return _cache[1]
        old = _cache
    try:
        got = _entries(_get(INDEX, INDEX_MAX_BYTES))
    except CatalogueError:
        if old:
            return old[1]
        raise
    with _lock:
        _cache = (time.monotonic(), got)
    return got


def view(home: Home, fresh: bool = False) -> dict[str, Any]:
    """The ready-made skills not in the library yet, by title, for the Skills page. A skill of the same name the
    user already has (theirs, or added earlier) leaves it off the list. Never raises: a list that
    can't be read is {skills: [], problem: why}."""
    try:
        all_ = entries(fresh)
    except CatalogueError as e:
        return {"skills": [], "problem": str(e)[:1].upper() + str(e)[1:] + "."}
    have = set(skills.library(home))
    shown = sorted((e for e in all_ if e["name"] not in have), key=lambda e: e["title"].casefold())
    return {"skills": shown, "problem": None}


def find(name: str) -> dict[str, Any]:
    for e in entries():
        if e["name"] == name:
            return e
    for e in entries(fresh=True):  # perhaps published since the list was read
        if e["name"] == name:
            return e
    raise CatalogueError(f"there's no ready-made skill called {name}")


def download(name: str) -> tuple[dict[str, Any], bytes]:
    """A ready-made skill's entry and its zip, checked against the list's sha256. If the zip doesn't
    match, a newer release may have come out since the list was read: read the list again, once."""
    from ombro.skills_cmd import ARCHIVE_MAX_BYTES

    e = find(name)
    data = _get(e["zip"], ARCHIVE_MAX_BYTES)
    if hashlib.sha256(data).hexdigest() != e["sha256"]:
        e = next((x for x in entries(fresh=True) if x["name"] == name), e)
        data = _get(e["zip"], ARCHIVE_MAX_BYTES)
        if hashlib.sha256(data).hexdigest() != e["sha256"]:
            raise CatalogueError(f"{name}.zip doesn't match the skills library's list, so it wasn't added")
    return e, data


def label(e: dict[str, Any]) -> str:
    return f"{LABEL}, version {e['version']}" if e.get("version") else LABEL


def install(home: Home, name: str, add: bool = False) -> dict[str, Any]:
    """Check (and, with `add`, add) a ready-made skill: the same view and result as an import."""
    from ombro.skills_cmd import from_archive, import_files

    e, data = download(name)
    folder, files, skipped = from_archive(data, e["zip"])
    if folder != name:
        raise CatalogueError(f"{e['zip']} holds {folder}, not {name}")
    out = import_files(home, folder, files, skipped=skipped, label=label(e), add=add)
    return {**out, "title": e["title"], "version": e["version"]}
