"""Upcoming: Ombro's own list of dated things, in lead/upcoming.md.

What you mention in a chat ("I'm in Manchester on Thursday", "the proposal's due on the 20th")
is noted here, one line each, with where it came from:

    - 2026-12-18 10:00 · Meeting in Manchester (from chat, 14 Dec)
    - 2026-12-20 · Proposal due to Acme (from chat, 14 Dec)

It's a kind of memory that runs out: a line goes from view once its day has passed, and is
tidied away KEEP_DAYS after. You can read and change it (Settings › Watching); a line taken out is
forgotten. The built-in `upcoming` watch (ombro.watches) looks at it like a calendar, so Ombro has
something to look ahead at even with no calendar connected.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from ombro import mdfile
from ombro.home import Home

KEEP_DAYS = 7  # how long a past line stays before it's tidied away
MAX_LINES = 200
TEXT_CHARS = 200
BODY = (
    "Dated things Ombro has heard about, so it can look ahead for you. One a line: the date, the time if "
    "there is one, what it is and where it came from. Change or take out any line; past ones are tidied "
    "away after a week.\n"
)
LINE = re.compile(r"^- (\d{4}-\d{2}-\d{2})(?: (\d{1,2}:\d{2}))? · (.+?)(?: \((from [^)]*)\))?\s*$")

MONTHS = (
    "january february march april may june july august september october november december".split()
)  # or their first three letters or more
# A line as someone might type it: "18 Dec 10:00 Meeting", "Fri 18th December 2026: Meeting", "18/12/2026 Meeting".
TYPED = re.compile(
    r"^(?:[-*•]\s*)?(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?"
    r"(?:(?P<iso>\d{4}-\d{1,2}-\d{1,2})|(?P<d>\d{1,2})/(?P<m>\d{1,2})/(?P<y>\d{4})"
    r"|(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?P<month>[a-z]{3,9})\.?(?:,?\s+(?P<year>\d{4}))?)"
    r"(?:[T,]?\s*(?:at\s+)?(?P<at>\d{1,2}:\d{2}))?(?:\s*[·:,–—-]\s*|\s+)(?P<text>\S.*)$",
    re.IGNORECASE,
)


class UpcomingError(ValueError):
    """Shown to the user as it is."""


@dataclass
class Item:
    day: date
    at: time | None
    text: str
    source: str = ""

    @property
    def start(self) -> datetime:
        """When it is, as an aware local time; a day with no time is that day's start."""
        return datetime.combine(self.day, self.at or time()).astimezone()

    @property
    def key(self) -> str:
        return f"{self.day.isoformat()}{'T' + self.at.strftime('%H%M') if self.at else ''}:{_slug(self.text)}"

    def line(self) -> str:
        when = self.day.isoformat() + (f" {self.at.strftime('%H:%M')}" if self.at else "")
        return f"- {when} · {self.text}" + (f" ({self.source})" if self.source else "")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def path(home: Home) -> Path:
    return home.lead_dir / "upcoming.md"


def parse(text: str) -> list[Item]:
    out = []
    for raw in text.splitlines():
        m = LINE.match(raw.strip())
        if not m:
            continue
        try:
            day = date.fromisoformat(m.group(1))
            at = datetime.strptime(m.group(2), "%H:%M").time() if m.group(2) else None
        except ValueError:
            continue
        out.append(Item(day, at, m.group(3).strip(), (m.group(4) or "").strip()))
    return out


def typed(line: str, today: date) -> Item | None:
    """One line written by hand: as Ombro writes them, or with the date as people do. With no year,
    it's the next such day. None if there's no date and words in it."""
    if found := parse("- " + line.strip().lstrip("-*•").strip()):
        return found[0]
    m = TYPED.match(line.strip())
    if not m:
        return None
    try:
        if m["iso"]:
            day = date(*(int(x) for x in m["iso"].split("-")))
        elif m["y"]:
            day = date(int(m["y"]), int(m["m"]), int(m["d"]))
        else:
            month = next(n for n, name in enumerate(MONTHS, 1) if name.startswith(m["month"].lower()))
            day = date(int(m["year"] or today.year), month, int(m["day"]))
            if not m["year"] and day < today:
                day = day.replace(year=today.year + 1)
        at = datetime.strptime(m["at"], "%H:%M").time() if m["at"] else None
    except (ValueError, StopIteration):
        return None
    return Item(day, at, " ".join(m["text"].split())[:TEXT_CHARS].replace("·", "-"))


def items(home: Home) -> list[Item]:
    try:
        return parse(mdfile.read(path(home))[1])
    except (OSError, mdfile.FrontMatterError):
        return []


def _write(home: Home, found: list[Item]) -> None:
    found = sorted(found, key=lambda i: (i.day, i.at or time()))[-MAX_LINES:]
    mdfile.write(path(home), {}, BODY + "\n" + "\n".join(i.line() for i in found) + ("\n" if found else ""))


def parse_when(when: str) -> tuple[date, time | None]:
    """ "2026-12-18", "2026-12-18 10:00" or "2026-12-18T10:00". Raises UpcomingError."""
    m = re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}:\d{2}))?(?::\d{2})?\s*", str(when or ""))
    if not m:
        raise UpcomingError("Give the date as YYYY-MM-DD, with the time as HH:MM if there is one.")
    try:
        day = date.fromisoformat(m.group(1))
        at = datetime.strptime(m.group(2), "%H:%M").time() if m.group(2) else None
    except ValueError:
        raise UpcomingError("That date or time doesn't exist.") from None
    return day, at


def add(home: Home, when: str, text: str, source: str = "", today: date | None = None) -> tuple[Item, bool]:
    """Note one dated thing. The same day and words again changes nothing. Returns (item, new)."""
    day, at = parse_when(when)
    today = today or date.today()
    if day < today:
        raise UpcomingError("That date has passed.")
    text = " ".join(str(text or "").split())
    if not text:
        raise UpcomingError("Say what it is.")
    text = text[:TEXT_CHARS].replace("·", "-")
    item = Item(day, at, text, source)
    found = items(home)
    same = next((i for i in found if i.key == item.key), None)
    if same is not None:
        return same, False
    _write(home, [*found, item])
    return item, True


def remove(home: Home, key: str) -> bool:
    found = items(home)
    kept = [i for i in found if i.key != key]
    if len(kept) == len(found):
        return False
    _write(home, kept)
    return True


def set_text(home: Home, text: str, today: date | None = None) -> list[Item]:
    """The whole list as edited by hand. A line that can't be read is refused, with which: nothing
    written there is ever dropped without a word."""
    found = []
    for line in str(text or "").splitlines():
        if not line.strip():
            continue
        item = typed(line, today or date.today())
        if item is None:
            raise UpcomingError(
                f"I can't find a date in “{line.strip()[:80]}”. Start the line with one, like “18 Dec 10:00 "
                "Meeting in Manchester”. Nothing was saved."
            )
        found.append(item)
    _write(home, found)
    return sorted(found, key=lambda i: (i.day, i.at or time()))


def tidy(home: Home, today: date | None = None) -> int:
    """Take out lines more than KEEP_DAYS past. Returns how many went."""
    today = today or date.today()
    found = items(home)
    kept = [i for i in found if i.day >= today - timedelta(days=KEEP_DAYS)]
    if len(kept) != len(found):
        _write(home, kept)
    return len(found) - len(kept)


def ahead(home: Home, today: date | None = None) -> list[Item]:
    """What hasn't passed yet: shown in Settings › Watching and given to chats."""
    today = today or date.today()
    return [i for i in items(home) if i.day >= today]
