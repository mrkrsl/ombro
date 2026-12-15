"""The morning digest: one short note in the Hub at the start of the day.

It gathers what Ombro already knows, without asking a model (so it costs nothing): today and
tomorrow from the calendars the watches read and from upcoming.md, tasks due from notes folders,
what waits for your approval, what scheduled jobs did overnight, and alerts and ideas still open. On Keen,
Monday's digest covers the week. A tip (ombro.tips) is named while it's unread, but is never the only
thing said: the digest goes to the chat app, and a tip is worth no message.

It's raised once a day at the digest time (preference digest_at, default 07:30), or when the
machine wakes after it, until midday; never when there's nothing to say, nor when proactivity is
off. Reach sends it to the chat app, and on Keen as a banner too.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from ombro import hub, mdfile, tips
from ombro.home import Home

LATEST = time(12, 0)  # a machine that wakes after this skips the day's digest
MAX_LINES = 12  # a section shows at most this many lines


def _state_path(home: Home):
    from ombro.watches import state_dir

    return state_dir(home) / "digest.json"


def due(home: Home, now: datetime) -> bool:
    from ombro.settings import load_preferences

    prefs = load_preferences(home)
    if prefs.proactivity == "off" or not prefs.digest_at:
        return False
    local = now.astimezone()
    h, m = (int(x) for x in prefs.digest_at.split(":"))
    if not (time(h, m) <= local.time() < LATEST):
        return False
    try:
        last = json.loads(_state_path(home).read_text()).get("day")
    except (OSError, ValueError):
        last = None
    return last != local.date().isoformat()


def _mark(home: Home, now: datetime) -> None:
    path = _state_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    mdfile.write_atomic(path, json.dumps({"day": now.astimezone().date().isoformat(), "at": now.isoformat()}))


def _day_word(d: date, today: date) -> str:
    if d == today:
        return "Today"
    if d == today + timedelta(days=1):
        return "Tomorrow"
    return d.strftime("%A")


def things(home: Home, start: date, end: date) -> list[tuple[datetime, str]]:
    """Dated things between two days: calendar events the watches have seen, upcoming.md, and tasks
    due in notes folders. (when, line)."""
    from ombro import upcoming, watches
    from ombro.calendars import Event

    out: list[tuple[datetime, str]] = []
    seen: set[str] = set()
    for w in watches.all_watches(home):
        st = watches.read_state(home, w.name)
        for raw in (st.get("events") or {}).values():
            try:
                e = Event.from_dict(raw)
            except (KeyError, ValueError, TypeError):
                continue
            d = e.start.astimezone().date()
            if e.cancelled or not (start <= d <= end) or e.id in seen:
                continue
            seen.add(e.id)
            when = "all day" if e.all_day else e.start.astimezone().strftime("%H:%M")
            out.append((e.start, f"{when}: {e.title}" + (f", {e.where}" if e.where else "")))
        for f in (st.get("files") or {}).values():
            for _key, what, day in f.get("dates") or []:
                try:
                    d = date.fromisoformat(day)
                except ValueError:
                    continue
                if start <= d <= end:
                    out.append((datetime.combine(d, time()).astimezone(), f"due: {what}"))
    for i in upcoming.items(home):
        if start <= i.day <= end:
            when = i.at.strftime("%H:%M") if i.at else "the day"
            out.append((i.start, f"{when}: {i.text}"))
    return sorted(out, key=lambda x: x[0])


def build(home: Home, now: datetime) -> tuple[str, str]:
    """The digest's title and body (Markdown). The body is empty when there's nothing to say."""
    from ombro import jobs, outbox
    from ombro.settings import load_preferences

    local = now.astimezone()
    today = local.date()
    week = load_preferences(home).proactivity == "keen" and today.weekday() == 0
    end = today + timedelta(days=6 if week else 1)
    parts: list[str] = []

    by_day: dict[date, list[str]] = {}
    for when, line in things(home, today, end):
        by_day.setdefault(when.astimezone().date(), []).append(line)
    for d in sorted(by_day):
        lines = by_day[d][:MAX_LINES]
        parts.append(f"**{_day_word(d, today)}**\n" + "\n".join(f"- {ln}" for ln in lines))

    waiting = len(outbox.waiting(home))
    if waiting:
        parts.append(f"**Waiting for you**\n- {waiting} approval{'s' if waiting != 1 else ''} in the Hub")

    since = now - timedelta(hours=14)
    overnight = []
    for d in jobs.unseen_jobs(home):
        try:
            meta, _ = jobs.read_job(d)
        except (OSError, mdfile.FrontMatterError):
            continue
        finished = hub.parse_time(meta.get("finished_at"))
        if finished and finished >= since:
            overnight.append(str(meta.get("brief") or jobs.job_name(d.name)).splitlines()[0][:100])
    if overnight:
        parts.append("**Done overnight**\n" + "\n".join(f"- {x}" for x in overnight[:MAX_LINES]))

    still = [it for it in hub.items(home, now=now) if not it.meta.get("digest")]
    told = [it.title for it in still if tips.is_tip(it) and it.status == "new"]
    still = [it for it in still if not tips.is_tip(it)]
    for head, kind in (("Still open", "heads-up"), ("An idea", "idea")):
        titles = [it.title for it in still if it.kind == kind]
        if kind == "idea" and (titles or parts):
            titles += told
        if titles:
            parts.append(f"**{head}**\n" + "\n".join(f"- {t}" for t in titles[:MAX_LINES]))

    title = ("Your week" if week else "Your day") + f": {local.strftime('%a %d %b').replace(' 0', ' ')}"
    return title, "\n\n".join(parts)


def raise_if_due(home: Home, now: datetime | None = None) -> str | None:
    """The day's digest, if it's time and there's something to say. Returns its Hub ref."""
    now = now or datetime.now(timezone.utc)
    if not due(home, now):
        return None
    _mark(home, now)
    title, body = build(home, now)
    if not body:
        return None
    end_of_day = datetime.combine(now.astimezone().date() + timedelta(days=1), time()).astimezone()
    item, _ = hub.raise_item(
        home,
        title=title,
        body=body,
        urgency="whenever",
        source="digest",
        key=f"digest:{now.astimezone().date().isoformat()}",
        expires=end_of_day,
        now=now,
        extra={"digest": True},
    )
    return item.ref
