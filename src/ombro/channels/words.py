"""How Ombro's words and events read in a chat app: Telegram's small HTML, in pieces that fit.

Telegram's HTML is safer than its MarkdownV2, which needs nearly every mark escaped. Ombro writes
Markdown, so the few marks a phone shows well are carried over (bold, italics, code, links,
headings as bold lines) and the rest is sent as plain text.
"""

from __future__ import annotations

import html
import re
from typing import Any

from ombro.hub import KIND_LABELS

MAX_PIECES = 3  # a reply longer than this many messages goes as a file


def esc(text: str) -> str:
    return html.escape(str(text), quote=False)


_CODE_BLOCK = re.compile(r"```[^\n]*\n(.*?)```", re.S)
_INLINE = re.compile(
    r"`([^`\n]+)`"  # code
    r"|\*\*([^*\n]+)\*\*"  # bold
    r"|(?<![\w*])\*([^*\n]+)\*(?![\w*])"  # italics
    r"|(?<![\w_])_([^_\n]+)_(?![\w_])"  # italics
    r"|\[([^\]\n]+)\]\((https?://[^)\s]+)\)"  # a link
)


def _inline(line: str) -> str:
    out, at = [], 0
    for m in _INLINE.finditer(line):
        out.append(esc(line[at : m.start()]))
        code, bold, it1, it2, label, url = m.groups()
        if code is not None:
            out.append(f"<code>{esc(code)}</code>")
        elif bold is not None:
            out.append(f"<b>{esc(bold)}</b>")
        elif it1 is not None or it2 is not None:
            out.append(f"<i>{esc(it1 or it2)}</i>")
        else:
            out.append(f'<a href="{html.escape(url, quote=True)}">{esc(label)}</a>')
        at = m.end()
    out.append(esc(line[at:]))
    return "".join(out)


def markdown(text: str) -> str:
    """Ombro's Markdown as Telegram HTML."""
    parts, at = [], 0
    for m in _CODE_BLOCK.finditer(text):
        parts.append(_lines(text[at : m.start()]))
        parts.append(f"<pre>{esc(m.group(1).rstrip())}</pre>")
        at = m.end()
    parts.append(_lines(text[at:]))
    return "".join(parts).strip()


def _lines(text: str) -> str:
    out = []
    for line in text.split("\n"):
        h = re.match(r"^#{1,6}\s+(.*)$", line)
        if h:
            out.append(f"<b>{_inline(h.group(1))}</b>")
            continue
        b = re.match(r"^(\s*)[-*+]\s+(.*)$", line)
        if b:
            out.append(f"{b.group(1)}• {_inline(b.group(2))}")
            continue
        out.append(_inline(line))
    return "\n".join(out)


def split(text_html: str, limit: int = 4096) -> list[str]:
    """Pieces of at most `limit` characters, broken at paragraphs, then lines, then words. A break
    never falls inside a tag; a piece that would cut through formatting is sent without it."""
    pieces: list[str] = []
    rest = text_html
    while len(rest) > limit:
        cut = -1
        for sep in ("\n\n", "\n", " "):
            cut = rest.rfind(sep, 0, limit)
            if cut > limit // 3:
                break
        if cut <= 0:
            cut = limit
        piece, rest = rest[:cut], rest[cut:].lstrip()
        if not _balanced(piece):
            piece = esc(_plain(piece))[:limit]
        pieces.append(piece)
    if rest:
        if not _balanced(rest):
            rest = esc(_plain(rest))
        pieces.append(rest)
    return pieces


def _balanced(h: str) -> bool:
    tags = re.findall(r"<(/?)(b|i|code|pre|a)\b[^>]*>", h)
    stack: list[str] = []
    for closing, name in tags:
        if not closing:
            stack.append(name)
        elif not stack or stack.pop() != name:
            return False
    return not stack and h.count("<") == len(re.findall(r"<[^<>]+>", h))


def _plain(h: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", h))


def plain(h: str) -> str:
    return _plain(h)


# -- events --------------------------------------------------------------------------


def event_text(e: dict[str, Any]) -> str | None:
    """What a chat event says in a chat app, as HTML; None for those that stay in the app."""
    kind = e.get("type")
    text = str(e.get("text") or "")
    if kind == "lead":
        return markdown(text) if text.strip() else None
    if kind == "note":
        items = "".join(f"\n• {esc(i)}" for i in e.get("items") or [])
        return (esc(text) + items) if (text or items) else None
    if kind == "error":
        return f"⚠️ {esc(text)}"
    if kind == "job_started":
        return f"▶️ {esc(text)}"
    if kind == "mode":
        return f"<i>{esc(text)}</i>" if text else None
    if kind == "needs_you" and not e.get("done"):
        return (
            f"🖐 {esc(text)}\n\n<i>This needs you at the computer: the browser is open in Ombro.</i>" if text else None
        )
    if kind == "consult_started":
        return f"<i>{esc(text)}</i>" if text else None
    if kind == "settings_changed":
        items = "".join(f"\n• {esc(i)}" for i in e.get("items") or [])
        return f"✅ {esc(text)}{items}" + (f"\n<i>Send {esc(e['undo'])} to put it back.</i>" if e.get("undo") else "")
    if kind == "open_page":
        return esc(text) + "\n<i>That's in the Ombro app.</i>" if text else None
    if kind == "proposal":
        return "Ombro has files for you to look at before they're written. Open Ombro to review them."
    return None  # progress, usage, past turns, consult endings and the like stay in the app


def job_ended(e: dict[str, Any], *, full: bool) -> str:
    """A job's end: its outcome and short report, or only that it ended."""
    if not full:
        return "A job has ended. Its handover is in Ombro."
    mark = {"completed": "✅", "failed": "❌"}.get(str(e.get("status")), "⏹")
    lines = [f"{mark} <b>{esc(e.get('name') or e.get('job_id'))}</b>", esc(e.get("text") or "")]
    if e.get("summary"):
        lines += ["", markdown(str(e["summary"]))]
    waiting = int(e.get("waiting") or 0)
    if waiting:
        lines += ["", f"{waiting} item{'s' if waiting != 1 else ''} waiting for your approval."]
    if e.get("again_text"):
        lines += ["", esc(e["again_text"])]
    return "\n".join(lines).strip()


def catch_up(ended: list[dict[str, Any]], *, full: bool) -> str:
    """Jobs that ended while the bridge was away, in one message."""
    n = len(ended)
    if not full:
        return f"{n} job{'s' if n != 1 else ''} ended while I was away. The handovers are in Ombro."
    lines = [f"While I was away, {n} job{'s' if n != 1 else ''} ended:"]
    for r in ended[:15]:
        mark = {"completed": "✅", "failed": "❌"}.get(str(r.get("status")), "⏹")
        lines.append(f"{mark} {esc(r.get('name') or r.get('job_id'))}")
    if n > 15:
        lines.append(f"…and {n - 15} more.")
    lines.append("\nSend /jobs to see them.")
    return "\n".join(lines)


HELP = (
    "I'm Ombro. Send me a message to chat, as you would in the app.\n\n"
    "/status: what's running, what's waiting, what's next\n"
    "/chats: your recent chats, to carry on in one here\n"
    "/jobs: recent jobs\n"
    "/approvals: what waits for your yes, to approve or decline\n"
    "/hub: everything that wants your attention\n"
    "/scheduled: your scheduled jobs\n"
    "/stop: stop my reply (or /stop &lt;job&gt; to stop a job)\n"
    "/new: start a fresh chat\n"
    "/notify: full messages, or only a note that something needs you\n"
    "/unpair: stop this chat talking to Ombro\n\n"
    "<i>Telegram messages aren't end-to-end encrypted. Send /notify to keep the details in the app.</i>"
)


HUB_SHOWN = 10


def notice(m: dict[str, Any], *, full: bool) -> str:
    """A Hub item that can't wait."""
    if not full:
        return "Something in the Hub needs you. Open Ombro to see it."
    body = str(m.get("body") or "").strip()
    return f"🔔 <b>{esc(m.get('title'))}</b>" + (f"\n{esc(body)}" if body else "")


def hub_list(rows: list[dict[str, Any]], *, full: bool) -> str:
    """/hub: what's in it, by kind; the items themselves unless details stay in the app."""
    if not rows:
        return "Nothing in the Hub."
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["kind"]] = counts.get(r["kind"], 0) + 1
    head = ", ".join(f"{KIND_LABELS.get(k, k)}: {n}" for k, n in counts.items())
    if not full:
        return f"The Hub. {head}. The details are in the app."
    lines = [f"<b>The Hub</b> ({head})"]
    for r in rows[:HUB_SHOWN]:
        lines.append(f"• {KIND_LABELS.get(r['kind'], r['kind'])}: {esc(r['title'])}")
    if len(rows) > HUB_SHOWN:
        lines.append(f"…and {len(rows) - HUB_SHOWN} more in the app.")
    if counts.get("needs-you"):
        lines.append("Send /approvals to decide what waits for you.")
    return "\n".join(lines)
