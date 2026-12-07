"""Approvals from a chat app: each one a message you can decide on from a phone.

The rule: Approve is offered only when the whole thing is in the message or sent with it. Never
ask for a yes to something that can't be seen.

- Short content (up to SHORT characters) is in the message, with Approve and Decline.
- Longer content: its first lines in the message, the whole of it attached as a file, and
  "Approve (full text attached)", so the yes is for all of it.
- A file to be placed in a folder is attached; one too big to send has no Approve, only Decline
  and "open it in Ombro".

A button carries a short key and a hash of what was shown. A tap on an item changed since (edited
in the app) is refused, and the new version sent. An item decided elsewhere has its message
edited to say so, and its buttons taken off. Decisions are recorded as made from the chat app.
"""

from __future__ import annotations

import hashlib
import re
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ombro import outbox, views
from ombro.channels import words
from ombro.channels.base import Button, ChannelError, Rows
from ombro.channels.store import ChannelState

if TYPE_CHECKING:
    from ombro.channels.bridge import Bridge

SHORT = 1000  # characters of content shown in full in the message
HEAD_LINES = 10  # of longer content, shown above the attached file
MAX_TEXT = 2_000_000  # content longer than this isn't sent: open it in Ombro
AT_ONCE = 5  # more new approvals than this at once: one message saying so, not a burst
LIST_MAX = 10  # sent by /approvals

KIND_WORDS = {
    "external": "sending or publishing outside Ombro",
    "internal": "changes inside your tools",
    "skills": "skills",
    "files": "files placed in your folders",
    "forms": "forms on websites",
}


def kind(a: outbox.Action) -> str:
    if a.tool == outbox.SKILL_TOOL:
        return "skills"
    if a.tool == outbox.PLACE_TOOL:
        return "files"
    if a.tool == "browser.submit":
        return "forms"
    return "external" if str(a.meta.get("class") or "") == "external" else "internal"


def allowed(a: outbox.Action, state: ChannelState) -> bool:
    if state.approve == "off":
        return False
    return state.approve == "on" or kind(a) not in state.keep_in_app


def content_hash(a: outbox.Action) -> str:
    """What a yes is for: the arguments, and a skill's text or a placed file's copy."""
    h = hashlib.sha256(outbox.fingerprint(a.arguments).encode())
    if a.tool == outbox.SKILL_TOOL:
        try:
            h.update(outbox.skill_text(a).encode())
        except outbox.OutboxError:
            h.update(b"missing")
    h.update(str(a.meta.get("file_sha256") or "").encode())
    return h.hexdigest()[:10]


# -- in words, as the app's Approvals page says them -----------------------------------


def _words(name: str) -> str:
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)
    return re.sub(r"[_\-.]+", " ", name).strip().lower()


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def place(tool: str) -> str:
    parts = tool.split(".")
    if parts[0] in ("mcp", "api") and len(parts) >= 3:
        return " ".join(_cap(_words(p)) for p in parts[1:-1])
    if parts[0] == "composio" and len(parts) >= 3:
        return f"{_cap(_words(parts[1]))} (via Composio)"
    return ""


def action(tool: str) -> str:
    if tool == outbox.SKILL_TOOL:
        return "Add or change a skill"
    if tool == "browser.submit":
        return "Submit a form on a website"
    if tool == outbox.PLACE_TOOL:
        return "Put a file in a folder"
    if tool == outbox.RUN_AGAIN_TOOL:
        return "Run the job again"
    what = _cap(_words(tool.split(".")[-1] or tool))
    where = place(tool)
    return f"{what} in {where}" if where else what


def _plain(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (str, int, float)):
        return str(v)
    if isinstance(v, list):
        return ", ".join(_plain(x) for x in v)
    if isinstance(v, dict):
        return "; ".join(f"{_cap(_words(str(k)))}: {_plain(x)}" for k, x in v.items())
    return str(v)


def lines(a: outbox.Action) -> list[tuple[str, str]]:
    args = a.arguments
    if args is None:
        return []
    if a.tool == "browser.submit" and isinstance(args, dict):
        out = [("Page", str(args.get("url") or ""))]
        for f in args.get("fields") or []:
            out.append((str(f.get("field") or f.get("selector") or "Field"), str(f.get("value") or "")))
        out.append(("Button", str((args.get("button") or {}).get("label") or "")))
        return out
    if a.tool == outbox.PLACE_TOOL and isinstance(args, dict):
        return [("From", str(a.meta.get("source") or "")), ("To", str(args.get("to") or ""))] + (
            [("Replaces a file", "yes")] if args.get("overwrite") else []
        )
    if not isinstance(args, dict):
        return [("Value", _plain(args))]
    return [(_cap(_words(str(k))), _plain(v)) for k, v in args.items()]


def _person(role: str) -> str:
    r = re.sub(r"[-_]+", " ", role).strip()
    return _cap(r) if r else "A crew member"


# -- the messages ---------------------------------------------------------------------


class Approvals:
    """The bridge's approvals: sending them, keeping their messages up to date, and taps on them."""

    def __init__(self, bridge: "Bridge"):
        self.b = bridge
        self.lock = threading.RLock()

    @property
    def home(self):
        return self.b.home

    def _folder(self) -> Path:
        folder = self.home.secrets / "channel-files"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def compose(self, a: outbox.Action, state: ChannelState) -> tuple[str, list[list[Button]], Path | None]:
        """The message, its buttons (without keys yet: data is "y" or "n"), and a file to send with it."""
        row = views.approval_row(a, self.home)
        head = [
            f"🔔 <b>{words.esc(action(a.tool))}</b>",
            f"{words.esc(_person(row['role']))} asks for your approval"
            + (f": {words.esc(row['reason'].rstrip('.'))}." if row["reason"] else "."),
            "<i>"
            + words.esc(" · ".join(x for x in (row["job_name"], ", ".join(row["crews"])) if x))
            + (" · changed since it was staged" if a.edited else "")
            + "</i>",
        ]
        attach: Path | None = None
        can_approve = allowed(a, state)
        if a.tool == outbox.PLACE_TOOL:
            kept = a.job_dir / str(a.meta.get("file") or "")
            body = "\n".join(f"<b>{words.esc(k)}:</b> {words.esc(v)}" for k, v in lines(a))
            if kept.is_file() and kept.stat().st_size <= self.b.adapter.upload_limit:
                attach, label = kept, "Approve (file attached)"
            else:
                attach, label = None, ""
                body += "\n\nThe file is too large to send here. Open Ombro to review it."
        else:
            if a.tool == outbox.SKILL_TOOL:
                try:
                    full = outbox.skill_text(a)
                except outbox.OutboxError as e:
                    full = f"(the skill's text can't be read: {e})"
                    can_approve = False
            else:
                full = "\n\n".join(f"{k}: {v}" for k, v in lines(a)) or "(nothing more to send)"
            if len(full) <= SHORT:
                body, label = self._shown(a, full), "Approve"
            elif len(full) <= MAX_TEXT:
                first = "\n".join(full.splitlines()[:HEAD_LINES])[:SHORT]
                body = words.esc(first) + "\n…\n\n<i>The whole of it is in the attached file.</i>"
                attach = self._folder() / f"approval-{a.ref}.md"
                attach.write_text(f"# {action(a.tool)}\n\n{full}\n", encoding="utf-8")
                label = "Approve (full text attached)"
            else:
                body, label = "It's too long to send here. Open Ombro to review it.", ""
        if not can_approve and label:
            body += "\n\n<i>Approve this one in Ombro, as your settings ask.</i>"
            label = ""
        buttons = [Button(label, "y")] if label else []
        buttons.append(Button("Decline", "n"))
        return "\n".join(head) + "\n\n" + body, [buttons], attach

    def _shown(self, a: outbox.Action, full: str) -> str:
        if a.tool == outbox.SKILL_TOOL:
            return words.markdown(full)
        return "\n".join(f"<b>{words.esc(k)}:</b> {words.esc(v)}" for k, v in lines(a)) or words.esc(full)

    def send(self, a: outbox.Action, key: str | None = None) -> None:
        """One approval as a message (its file first, so the buttons come last)."""
        state = self.b.store.read()
        if not state.paired:
            return
        if key is None:
            key = str(state.next_key)
            self.b.store.change(next_key=state.next_key + 1)
        text, rows, attach = self.compose(a, state)
        h = content_hash(a)
        keyed = Rows([[Button(b.label, f"a:{key}:{h}:{b.data}") for b in row] for row in rows])
        if attach is not None:
            self.b.adapter.send_file(state.chat, attach)
        message = self.b.adapter.send(state.chat, words.split(text, self.b.adapter.text_limit)[0], keyed)
        told = dict(self.b.store.read().told)
        told[key] = {"ref": a.long_ref, "message": message.message, "hash": h, "text": text}
        self.b.store.change(told=told)

    def sync(self) -> None:
        """New approvals out as messages; those decided elsewhere edited to say so."""
        with self.lock:
            state = self.b.store.read()
            if not state.paired:
                return
            pending = {a.long_ref: a for a in outbox.waiting(self.home) if a.status == "pending"}
            if not state.synced:  # what waited before the bot was set up: /approvals shows it
                told = {str(n): {"ref": ref, "message": 0, "hash": "", "text": ""} for n, ref in enumerate(pending)}
                self.b.store.change(told=told, next_key=len(told), synced=True)
                return
            told = dict(state.told)
            for key, entry in list(told.items()):
                if entry["ref"] not in pending:
                    self._settled(entry)
                    del told[key]
            self.b.store.change(told=told)
            known = {e["ref"] for e in told.values()}
            new = [a for ref, a in pending.items() if ref not in known]
            if not new or not state.tells("approvals"):
                if new:
                    self._note(new)
                return
            if state.content != "full":
                self._note(new)
                self.b.say("Something needs your approval. Open Ombro to see it.")
                return
            if len(new) > AT_ONCE:
                self._note(new)
                self.b.say(f"{len(new)} new items wait for your approval. Send /approvals to go through them.")
                return
            for a in new:
                self.send(a)

    def _note(self, new: list[outbox.Action]) -> None:
        """Taken note of, with no message: /approvals sends them."""
        state = self.b.store.read()
        told, n = dict(state.told), state.next_key
        for a in new:
            told[str(n)] = {"ref": a.long_ref, "message": 0, "hash": "", "text": ""}
            n += 1
        self.b.store.change(told=told, next_key=n)

    def _settled(self, entry: dict, extra: str = "") -> None:
        """An approval's message, once it's been decided: what happened, with no buttons."""
        if not entry.get("message"):
            return
        try:
            a = outbox.find(self.home, entry["ref"])
            outcome = outcome_line(a)
        except (outbox.OutboxError, LookupError):
            outcome = "It's no longer waiting."
        try:
            self.b.adapter.edit(self.b.store.read().chat, entry["message"], f"{entry['text']}\n\n{outcome}{extra}")
        except ChannelError:
            pass  # too old to edit, or deleted

    def list(self) -> None:
        """/approvals: each one waiting, as a message to decide on."""
        state = self.b.store.read()
        pending = [a for a in outbox.waiting(self.home) if a.status == "pending"]
        if not pending:
            self.b.say("Nothing waits for your approval.")
            return
        if state.content != "full":
            n = len(pending)
            self.b.say(f"{n} item{'s' if n != 1 else ''} waiting. Open Ombro to review them.")
            return
        if not state.synced:
            self.sync()
        by_ref = {e["ref"]: k for k, e in self.b.store.read().told.items()}
        for a in pending[:LIST_MAX]:
            self.send(a, by_ref.get(a.long_ref))
        if len(pending) > LIST_MAX:
            self.b.say(f"…and {len(pending) - LIST_MAX} more. Decide on these first, or open Ombro.")

    def tap(self, rest: str, tap_id: str) -> None:
        """A tap on Approve or Decline: key:hash:y|n. Answers the tap itself."""
        key, h, yes = (rest.split(":") + ["", "", ""])[:3]
        state = self.b.store.read()
        entry = state.told.get(key)

        def answer(text: str) -> None:
            try:
                self.b.adapter.answer_tap(tap_id, text)
            except ChannelError:
                pass

        if entry is None:
            answer("That one is no longer waiting.")
            return
        try:
            a = outbox.find(self.home, entry["ref"])
        except (outbox.OutboxError, LookupError):
            answer("That one is no longer waiting.")
            return
        if a.status != "pending":
            answer("That was already decided.")
            self._drop(key, entry)
            return
        if content_hash(a) != h:
            answer("This changed since. Here's the new version.")
            self._mark_changed(entry)
            self.send(a, key)
            return
        if yes == "y" and not allowed(a, state):
            answer("Approve this one in Ombro.")
            return
        answer("Approving…" if yes == "y" else "Declining…")
        with self.lock:
            try:
                with outbox.decided_from("Telegram"):
                    a = outbox.approve(self.home, a) if yes == "y" else outbox.decline(self.home, a)
            except outbox.OutboxError as e:
                self.b.say(f"⚠️ {words.esc(e)}")
                return
            self._drop(key, entry)
        self.b.serve.counts_soon()

    def _drop(self, key: str, entry: dict) -> None:
        with self.lock:
            told = dict(self.b.store.read().told)
            told.pop(key, None)
            self.b.store.change(told=told)
        self._settled(entry)

    def _mark_changed(self, entry: dict) -> None:
        if entry.get("message"):
            try:
                self.b.adapter.edit(
                    self.b.store.read().chat,
                    entry["message"],
                    f"{entry['text']}\n\n<i>This changed since. The new version is below.</i>",
                )
            except ChannelError:
                pass


def outcome_line(a: outbox.Action) -> str:
    via = str(a.meta.get("decided_via") or "")
    where = f" from {via}" if via else " in Ombro"
    return {
        "executed": f"✅ Approved{where}. Done.",
        "declined": f"✖️ Declined{where}.",
        "failed": f"⚠️ Approved{where}, but it failed: {words.esc(str(a.meta.get('error') or '')[:300])}",
        "uncertain": f"❓ Approved{where}, but it isn't certain it happened. Settle it in Ombro.",
        "executing": f"⏳ Approved{where}. Running now.",
    }.get(a.status, "It's no longer waiting.")
