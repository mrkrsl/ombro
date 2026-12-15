"""Calendars a watch can read: a calendar's secret ICS link, or Google Calendar through Composio.

ICS links are secrets (anyone with one can read the calendar), so they live in the home's
owner-only secrets/ folder, in secrets/calendars.env, one `name=link` a line, never in a watch
file or a log. A watch names the calendars it reads: an ICS link by its name, or
`composio:googlecalendar`. What you see is the calendar's own title ("Linda and Mark"), which its
feed gives; titles are kept beside the links, in secrets/calendar-titles.json.

Every source becomes the same list of `Event`s for a window of time, with recurring events
expanded into their occurrences. Nothing here calls a model.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from ombro import mdfile
from ombro.home import Home

NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
MAX_BYTES = 5_000_000  # an ICS feed bigger than this is refused
TIMEOUT = 20.0
COMPOSIO_PREFIX = "composio:"
COMPOSIO_CALENDARS = ("googlecalendar",)


class CalendarError(Exception):
    """Shown to the user as it is."""


@dataclass
class Event:
    id: str  # stable for one occurrence: the event's UID and its start
    title: str
    start: datetime  # aware
    end: datetime  # aware
    all_day: bool = False
    where: str = ""
    busy: bool = True  # shows as busy (not "free"/transparent)
    cancelled: bool = False
    calendar: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "all_day": self.all_day,
            "where": self.where,
            "busy": self.busy,
            "cancelled": self.cancelled,
            "calendar": self.calendar,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Event":
        return cls(
            id=str(d["id"]),
            title=str(d.get("title") or ""),
            start=datetime.fromisoformat(d["start"]),
            end=datetime.fromisoformat(d["end"]),
            all_day=bool(d.get("all_day")),
            where=str(d.get("where") or ""),
            busy=bool(d.get("busy", True)),
            cancelled=bool(d.get("cancelled")),
            calendar=str(d.get("calendar") or ""),
        )


# -- the links, in secrets/ -------------------------------------------------------------------


def _path(home: Home) -> Path:
    return home.secrets / "calendars.env"


def links(home: Home) -> dict[str, str]:
    """Every ICS link by name. Read at the moment of use, never cached."""
    try:
        text = _path(home).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _write(home: Home, found: dict[str, str]) -> None:
    home.ensure_secrets()
    lines = ["# Calendars Ombro reads (their secret ICS links). Keep this file private."]
    lines += [f"{k}={v}" for k, v in found.items()]
    mdfile.write_atomic(_path(home), "\n".join(lines) + "\n", mode=0o600)


def normal_link(url: str) -> str:
    u = str(url or "").strip()
    if u.lower().startswith("webcal://"):
        u = "https://" + u[len("webcal://") :]
    if not re.match(r"^https?://[^\s/]+\S*$", u):
        raise CalendarError("That doesn't look like a calendar link. It starts with https:// or webcal://.")
    return u


def _titles_path(home: Home) -> Path:
    return home.secrets / "calendar-titles.json"


def _kept_titles(home: Home) -> dict[str, str]:
    try:
        data = json.loads(_titles_path(home).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items() if v} if isinstance(data, dict) else {}


def _keep_title(home: Home, name: str, title: str) -> None:
    """Keep what a calendar calls itself; "" forgets it."""
    kept = _kept_titles(home)
    if kept.get(name, "") == title:
        return
    kept.pop(name, None)
    if title:
        kept[name] = title
    home.ensure_secrets()
    mdfile.write_atomic(_titles_path(home), json.dumps(kept, ensure_ascii=False), mode=0o600)


def titles(home: Home) -> dict[str, str]:
    """Every ICS link's title by its name: the calendar's own, or its name in words ("google-2" → "Google 2")."""
    kept = _kept_titles(home)
    return {n: kept.get(n) or re.sub(r"[-_]+", " ", n).capitalize() for n in links(home)}


def feed_title(data: bytes) -> str:
    """What a feed says its calendar is called, or ""."""
    head = data.split(b"BEGIN:VEVENT", 1)[0].decode("utf-8", errors="replace")
    head = re.sub(r"\r?\n[ \t]", "", head)  # a long line is folded over several
    for prop in ("X-WR-CALNAME", "NAME"):
        m = re.search(rf"^{prop}(?:;[^:\r\n]*)?:([^\r\n]*)", head, re.MULTILINE | re.IGNORECASE)
        if m:
            said = re.sub(r"\\([,;\\])", r"\1", re.sub(r"\\[nN]", " ", m.group(1)))
            if title := " ".join(said.split())[:80]:
                return title
    return ""


def suggest_name(home: Home, url: str, title: str = "") -> str:
    """A link's name: from the calendar's title, or its host when it has none."""
    host = re.sub(r"^https?://", "", url).split("/", 1)[0].lower()
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:30].strip("-") or (
        "google"
        if "google" in host
        else "outlook"
        if ("outlook" in host or "office" in host or "live." in host)
        else "icloud"
        if "icloud" in host
        else "calendar"
    )
    have, name, n = links(home), base, 2
    while name in have:
        name, n = f"{base}-{n}", n + 1
    return name


def add_link(home: Home, url: str, name: str = "", title: str = "") -> str:
    """Keep one ICS link under a name (made from its title or host if not given). Returns the name; a
    link already kept keeps the one it has."""
    u = normal_link(url)
    found = links(home)
    name = (name or "").strip().lower()
    if not name:
        name = next((n for n, kept in found.items() if kept == u), "") or suggest_name(home, u, title)
    if not NAME.match(name):
        raise CalendarError("A calendar's name uses lower-case letters, digits, - and _.")
    found[name] = u
    _write(home, found)
    _keep_title(home, name, title)
    return name


def remove_link(home: Home, name: str) -> bool:
    found = links(home)
    if name not in found:
        return False
    del found[name]
    _write(home, found)
    _keep_title(home, name, "")
    return True


def describe(url: str) -> str:
    """A link as it can be shown: its host only (the rest is the secret)."""
    return re.sub(r"^https?://", "", url).split("/", 1)[0]


# -- reading ICS ------------------------------------------------------------------------------


def _http_get(url: str, headers: dict[str, str]) -> tuple[int, bytes, dict[str, str]]:
    """One GET. Replaced in tests."""
    import httpx

    with httpx.stream("GET", url, headers=headers, timeout=TIMEOUT, follow_redirects=True) as r:
        if r.status_code == 304:
            return 304, b"", dict(r.headers)
        body = b""
        for chunk in r.iter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise CalendarError("That calendar is too large to read (over 5 MB).")
        return r.status_code, body, dict(r.headers)


def fetch_ics(url: str, cache: Path) -> bytes:
    """The feed's text, from the cache when the server says it hasn't changed (ETag or date)."""
    meta_path = cache.with_suffix(".json")
    headers: dict[str, str] = {"User-Agent": "Ombro calendar reader"}
    try:
        seen = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        seen = {}
    if cache.is_file():
        if seen.get("etag"):
            headers["If-None-Match"] = seen["etag"]
        if seen.get("modified"):
            headers["If-Modified-Since"] = seen["modified"]
    try:
        status, body, got = _http_get(url, headers)
    except CalendarError:
        raise
    except Exception as e:  # noqa: BLE001 - the network, said plainly
        raise CalendarError(f"The calendar couldn't be reached: {type(e).__name__}.") from None
    if status == 304 and cache.is_file():
        return cache.read_bytes()
    if status in (401, 403, 404):
        raise CalendarError(f"The calendar link was refused ({status}). It may have been reset: copy it again.")
    if status >= 400:
        raise CalendarError(f"The calendar's server answered {status}.")
    if b"BEGIN:VCALENDAR" not in body[:2000]:
        raise CalendarError("That link didn't give a calendar (no ICS data).")
    cache.parent.mkdir(parents=True, exist_ok=True)
    mdfile.write_atomic(cache, body.decode("utf-8", errors="replace"))
    lower = {k.lower(): v for k, v in got.items()}
    meta_path.write_text(json.dumps({"etag": lower.get("etag", ""), "modified": lower.get("last-modified", "")}))
    return body


def _aware(value: Any, end: bool = False) -> tuple[datetime, bool]:
    """An ICS date or time as an aware time; all-day dates are local midnight."""
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.astimezone()), False
    if isinstance(value, date):
        return datetime.combine(value, time()).astimezone(), True
    raise ValueError("not a date")


def parse_ics(data: bytes, start: datetime, end: datetime, calendar: str = "") -> list[Event]:
    """Every occurrence between start and end, recurring events expanded."""
    import icalendar
    import recurring_ical_events

    try:
        cal = icalendar.Calendar.from_ical(data)
        found = recurring_ical_events.of(cal).between(start, end)
    except Exception as e:  # noqa: BLE001 - a feed we can't read, said plainly
        raise CalendarError(f"The calendar couldn't be read: {type(e).__name__}.") from None
    out: list[Event] = []
    for ev in found:
        if ev.name != "VEVENT":
            continue
        try:
            s, all_day = _aware(ev.decoded("DTSTART"))
            if ev.get("DTEND") is not None:
                e, _ = _aware(ev.decoded("DTEND"))
            elif ev.get("DURATION") is not None:
                e = s + ev.decoded("DURATION")
            else:
                e = s + (timedelta(days=1) if all_day else timedelta(0))
        except (ValueError, KeyError, TypeError):
            continue
        uid = str(ev.get("UID") or f"{ev.get('SUMMARY')}-{s.isoformat()}")
        out.append(
            Event(
                id=f"{uid}@{s.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
                title=" ".join(str(ev.get("SUMMARY") or "(no title)").split()),
                start=s,
                end=e,
                all_day=all_day,
                where=" ".join(str(ev.get("LOCATION") or "").split()),
                busy=str(ev.get("TRANSP") or "OPAQUE").upper() != "TRANSPARENT",
                cancelled=str(ev.get("STATUS") or "").upper() == "CANCELLED",
                calendar=calendar,
            )
        )
    return sorted(out, key=lambda x: x.start)


# -- Google Calendar through Composio ---------------------------------------------------------


def composio_events(home: Home, toolkit: str, start: datetime, end: datetime) -> list[Event]:
    """Events from a calendar connected in Composio, by calling its list-events tool directly."""
    from ombro import composio
    from ombro.settings import load_tool_settings
    from ombro.tools import ToolError

    if toolkit not in COMPOSIO_CALENDARS:
        raise CalendarError(f"Ombro can't read {toolkit} through Composio yet.")
    cfg = load_tool_settings(home).composio
    if not cfg:
        raise CalendarError("Composio isn't connected. Connect it in Settings › Tools.")
    try:
        kit = next((k for k in composio.toolkits(home, cfg) if k["slug"] == toolkit), None)
        if kit is None or kit.get("status") != "ACTIVE":
            raise CalendarError("Google Calendar isn't connected in your Composio account.")
        tool = next(
            (t for t in composio.toolkit_tools(home, cfg, toolkit) if str(t["slug"]).upper().endswith("EVENTS_LIST")),
            None,
        )
        if tool is None:
            raise CalendarError("Composio doesn't offer Google Calendar's list of events.")
        args = {
            "calendarId": "primary",
            "timeMin": start.astimezone(timezone.utc).isoformat(),
            "timeMax": end.astimezone(timezone.utc).isoformat(),
            "singleEvents": True,
            "orderBy": "startTime",
            "maxResults": 250,
        }
        text = composio.run(home, cfg, str(tool["slug"]), args, kit, tool.get("version"))
    except ToolError as e:
        raise CalendarError(str(e)) from None
    return parse_google(text, calendar=COMPOSIO_PREFIX + toolkit)


def parse_google(text: str, calendar: str = "") -> list[Event]:
    """Google Calendar's events list (as Composio passes it on) as Events."""
    try:
        data = json.loads(text)
    except ValueError:
        raise CalendarError("Google Calendar's answer couldn't be read.") from None
    items = _find_items(data)
    out: list[Event] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        st, en = it.get("start") or {}, it.get("end") or {}
        try:
            if st.get("dateTime"):
                s = datetime.fromisoformat(str(st["dateTime"]).replace("Z", "+00:00"))
                e = datetime.fromisoformat(str((en or st).get("dateTime")).replace("Z", "+00:00"))
                all_day = False
            else:
                s, all_day = _aware(date.fromisoformat(str(st["date"])))
                e, _ = _aware(date.fromisoformat(str(en.get("date") or st["date"])))
        except (KeyError, ValueError, TypeError):
            continue
        out.append(
            Event(
                id=f"{it.get('id') or it.get('iCalUID')}@{s.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}",
                title=" ".join(str(it.get("summary") or "(no title)").split()),
                start=s if s.tzinfo else s.astimezone(),
                end=e if e.tzinfo else e.astimezone(),
                all_day=all_day,
                where=" ".join(str(it.get("location") or "").split()),
                busy=it.get("transparency") != "transparent",
                cancelled=it.get("status") == "cancelled",
                calendar=calendar,
            )
        )
    return sorted(out, key=lambda x: x.start)


def _find_items(data: Any) -> list[Any]:
    """The `items` list, wherever Composio's wrapping puts it."""
    if isinstance(data, dict):
        if isinstance(data.get("items"), list):
            return data["items"]
        for v in data.values():
            found = _find_items(v)
            if found:
                return found
    if isinstance(data, list) and data and isinstance(data[0], dict) and "start" in data[0]:
        return data
    return []


# -- one place to read from -------------------------------------------------------------------


def events(
    home: Home,
    names: list[str],
    start: datetime,
    end: datetime,
    cache_dir: Path,
    *,
    composio_read: Callable[[Home, str, datetime, datetime], list[Event]] | None = None,
) -> tuple[list[Event], list[str]]:
    """Events from every calendar named (all ICS links if none are), and the problems met, one a calendar."""
    have = links(home)
    wanted = names or list(have)
    out: list[Event] = []
    problems: list[str] = []
    for name in wanted:
        try:
            if name.startswith(COMPOSIO_PREFIX):
                read = composio_read or composio_events
                out += read(home, name[len(COMPOSIO_PREFIX) :], start, end)
            elif name in have:
                data = fetch_ics(have[name], cache_dir / f"cal-{name}.ics")
                out += parse_ics(data, start, end, calendar=name)
                if title := feed_title(data):  # renamed, or added before titles were kept
                    _keep_title(home, name, title)
            else:
                problems.append(f"{name}: there's no calendar of that name (Settings › Watching)")
        except CalendarError as e:
            problems.append(f"{name}: {e}")
    return sorted(out, key=lambda x: x.start), problems


def try_link(url: str, cache_dir: Path, days: int = 14) -> tuple[int, str]:
    """For adding a link: read it now; how many events in the next `days`, and the calendar's title
    ("" if it gives none). Raises CalendarError."""
    u = normal_link(url)
    now = datetime.now().astimezone()
    tmp = cache_dir / f"try-{os.getpid()}.ics"
    try:
        data = fetch_ics(u, tmp)
        return len(parse_ics(data, now, now + timedelta(days=days))), feed_title(data)
    finally:
        for p in (tmp, tmp.with_suffix(".json")):
            try:
                p.unlink()
            except OSError:
                pass
