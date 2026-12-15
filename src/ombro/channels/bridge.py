"""The bridge between a chat app and Ombro, inside `ombro serve`.

It is one more listener on the relay. Two threads of its own:

- the listener reads what arrives (long polling) and acts on it: a message to Ombro, an answer
  to Ombro's question, a command, a tap on a button;
- the sender turns what the relay publishes into messages: Ombro's replies in the chat started
  from the phone, jobs ending, approvals waiting, a job needing you at the computer.

Only one person may use it: the one who paired with a code from Settings. Everyone else is
ignored without a reply, so the bot doesn't even confirm it is Ombro. Group chats are refused.

Only one bridge runs per home (a file lock), since a chat app allows one reader per bot; a serve
that can't take the lock leaves the bot to the serve that has it.

Settings commands stay in the app. Ombro, asked in the chat, may change the everyday settings from
here, but none that gives it more freedom or access, rewrites standing text or deletes anything
(Chat.from_phone): someone else may be holding the phone.
"""

from __future__ import annotations

import fcntl
import logging
import os
import queue
import signal
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from ombro import attachments, jobs, views
from ombro import commands as core_commands
from ombro.channels import words
from ombro.channels.approvals import Approvals
from ombro.channels.base import Adapter, Button, ChannelError, Incoming, Rows
from ombro.channels.store import Store

if TYPE_CHECKING:
    from ombro.serve.app import Serve
    from ombro.serve.live import LiveSession

log = logging.getLogger("ombro.channels")

WAIT = 25  # seconds a long poll waits for something to arrive
TYPING_EVERY = 4.5  # Telegram's typing indicator lasts about five seconds
SEEN_EVERY = 60  # how often the bridge notes that it is running, for the catch-up after time away
AWAY = 5  # seconds of slack: a message sent this long before the bridge started was sent while it was away
BACKOFF = (2, 5, 15, 30, 60)
OURS = (
    "/status",
    "/chats",
    "/jobs",
    "/approvals",
    "/hub",
    "/scheduled",
    "/stop",
    "/new",
    "/notify",
    "/unpair",
    "/help",
    "/start",
)
CHATS_SHOWN = 8


class Bridge:
    def __init__(
        self,
        serve: "Serve",
        adapter: Adapter,
        *,
        store: Store | None = None,
        clock: Callable[[], float] = time.time,
        wait: float = WAIT,
    ):
        self.serve = serve
        self.home = serve.home
        self.adapter = adapter
        self.store = store or Store(self.home, adapter.name)
        self.clock = clock
        self.wait = wait
        self.outgoing: queue.Queue[dict[str, Any]] = queue.Queue()
        self.stopping = threading.Event()
        self.threads: list[threading.Thread] = []
        self.live: "LiveSession | None" = None
        self.questions: dict[str, tuple[int, str]] = {}  # open question id: its message, and the words on it
        self.held: list[Path] = []  # files sent with no words yet: they go with the next message
        self.listed_jobs: list[str] = []  # /jobs, in the order shown, for its buttons
        self.listed_schedules: list[str] = []
        self.listed_chats: list[str] = []
        self.approvals = Approvals(self)
        self.error = ""  # why the bridge stopped, for Settings
        self.running = False
        self.started_at = 0.0
        self.told_away = False
        self._lock_file = None
        self._last_typing = 0.0

    # -- running -----------------------------------------------------------------

    def start(self) -> bool:
        """Start, if the bot's token works and no other serve runs this home's bridge. False if not
        (self.error says why)."""
        if not self._take_lock():
            self.error = "Another Ombro on this computer is already running this bot."
            return False
        try:
            bot = self.adapter.me()
        except ChannelError as e:
            self.error = str(e)
            self._drop_lock()
            return False
        state = self.store.read()
        if bot and bot != state.bot:
            self.store.change(bot=bot)
        self.error = ""
        self.running = True
        self.started_at = self.clock()
        self.stopping.clear()
        self.serve.relay.listeners.append(self.offer)
        for name, target in (("listen", self._listen), ("send", self._send_loop)):
            t = threading.Thread(target=target, name=f"channel-{name}", daemon=True)
            t.start()
            self.threads.append(t)
        self._catch_up(state.last_seen)
        self.outgoing.put({"type": "counts"})  # approvals that came while it was away
        return True

    def stop(self) -> None:
        self.stopping.set()
        try:
            self.serve.relay.listeners.remove(self.offer)
        except ValueError:
            pass
        for t in self.threads:
            if t is not threading.current_thread():
                t.join(timeout=2)
        self.threads = []
        if self.running:
            self.store.change(last_seen=self.clock())
        self.running = False
        self._drop_lock()

    def _take_lock(self) -> bool:
        self.home.ensure_secrets()
        f = open(self.home.secrets / "channels.lock", "a")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self._lock_file = f
        return True

    def _drop_lock(self) -> None:
        if self._lock_file is not None:
            try:
                fcntl.flock(self._lock_file, fcntl.LOCK_UN)
            finally:
                self._lock_file.close()
                self._lock_file = None

    def _fail(self, e: ChannelError) -> None:
        """A chat app error that trying again won't mend (a revoked token, a second reader): stop."""
        log.warning("chat app stopped: %s", e)
        self.error = str(e)
        if "409" in str(e) or "Conflict" in str(e):
            self.error = "Another Ombro is using this bot. One bot works with one Ombro at a time."
        threading.Thread(target=self.stop, daemon=True).start()

    # -- listening ------------------------------------------------------------------

    def _listen(self) -> None:
        tries = 0
        last_seen_note = 0.0
        while not self.stopping.is_set():
            try:
                arrived = self.adapter.receive(self.store.read().offset, self.wait)
                tries = 0
            except ChannelError as e:
                if not e.retry:
                    self._fail(e)
                    return
                self.stopping.wait(BACKOFF[min(tries, len(BACKOFF) - 1)])
                tries += 1
                continue
            for i in arrived:
                if self.stopping.is_set():
                    return
                try:
                    self.handle(i)
                except ChannelError as e:
                    if not e.retry:
                        self._fail(e)
                        return
                    log.info("chat app: %s", e)
                except Exception:  # noqa: BLE001 - one bad message never stops the bridge
                    log.exception("chat app: a message couldn't be handled")
                self.store.change(offset=max(i.id, self.store.read().offset))
            if self.clock() - last_seen_note > SEEN_EVERY:
                last_seen_note = self.clock()
                self.store.change(last_seen=last_seen_note)

    def handle(self, i: Incoming) -> None:
        if not i.user or not i.chat:
            return
        state = self.store.read()
        if not i.private:
            log.info("chat app: a group chat was ignored")
            return
        if i.user != state.user:
            word, _, rest = i.text.strip().partition(" ")
            if word.split("@")[0].lower() == "/pair" and not state.paired:
                why = self.store.pair(rest.strip(), i.user, i.chat, i.username, i.name)
                if why is None:
                    self.approvals.sync()  # what waits now is noted, not sent: /approvals shows it
                    self.say(
                        "Paired. This chat now talks to your Ombro.\n\n" + words.HELP,
                    )
                    self.serve.relay.publish({"type": "channels", "channel": self.adapter.name})
                else:
                    self.adapter.send(i.chat, words.esc(why))
            else:
                log.info("chat app: a message from someone not paired was ignored")
            return
        if (i.username, i.name) != (state.username, state.name) and (i.username or i.name):
            self.store.change(username=i.username, name=i.name)  # changed in Telegram, or paired before names were kept
        if not self.told_away and i.sent and i.sent < self.started_at - AWAY:
            self.told_away = True
            self.say("Sorry, I was away. Picking up your messages now.")
        if i.tap:
            self.on_tap(i)
        elif i.file_id:
            self.on_file(i)
        else:
            self.on_text(i.text)

    # -- what you send -----------------------------------------------------------------

    def on_text(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        word, _, rest = text.partition(" ")
        word = word.split("@")[0].lower()  # /status@my_bot in a menu
        if word in ("/schedules", "/schedule") and not rest:  # other names people reach for
            word = "/scheduled"
        if word in OURS and not (word == "/start" and rest):
            getattr(self, "cmd_" + word[1:])(rest.strip())
            return
        if word.startswith("/"):
            where, cmd = core_commands.route(f"{word} {rest}".strip())
            if cmd is not None and where not in ("chat", "session"):
                self.say(
                    f"{words.esc(cmd.name)} is in the Ombro app. From here you can chat, and send /help for the rest."
                )
                return
            text = f"{word} {rest}".strip()
        self.to_ombro(text)

    def to_ombro(self, text: str) -> None:
        from ombro.serve.live import Busy

        live = self.session()
        attached, self.held = self.held, []
        q = live.question
        if q is not None and q.kind == "question":
            problem = live.answer(q.id, text, attached or None)
            if problem:
                self.say(words.esc(problem))
            return
        try:
            live.input(text, attached or None)
        except Busy:
            self.held = attached + self.held
            self.say("I'm still working on the last thing. Send /stop to stop it, or wait for my reply.")
        except LookupError:
            self.live = None
            self.to_ombro(text)

    def on_file(self, i: Incoming) -> None:
        name = attachments.clean_name(i.file_name or "file")
        if i.file_size > self.adapter.download_limit:
            self.say(f"{words.esc(name)} is too large to fetch from here. Attach it in the Ombro app.")
            return
        data = self.adapter.download(i.file_id)
        path = attachments.save(self.home, name, data)
        self.held.append(path)
        if i.text.strip():
            self.on_text(i.text)
        else:
            self.say(f"Got {words.esc(name)}. What would you like me to do with it?")

    def on_tap(self, i: Incoming) -> None:
        kind, _, rest = i.tap.partition(":")
        if kind == "a":
            self.approvals.tap(rest, i.tap_id)  # it answers the tap itself, before acting
            return
        note = ""
        try:
            if kind == "q":
                note = self.tap_answer(rest)
            elif kind == "j":
                self.tap_job(rest)
            elif kind == "c":
                note = self.tap_chat(rest)
            elif kind == "s":
                note = self.tap_schedule(rest)
        finally:
            self.adapter.answer_tap(i.tap_id, note)

    def tap_answer(self, rest: str) -> str:
        qid, _, n = rest.partition(":")
        live = self.live
        q = live.question if live else None
        if q is None or q.id != qid:
            return "That question has closed."
        f = q.field
        if f is None:
            live.answer(qid, True)
            return ""
        if f.kind in ("yesno", "wait"):
            value: Any = n == "y" if f.kind == "yesno" else True
        else:
            try:
                value = f.options[int(n)].key
            except (ValueError, IndexError):
                return "That choice has gone."
        problem = live.answer(qid, value)
        return problem or ""

    # -- the session ----------------------------------------------------------------

    def session(self) -> "LiveSession":
        """The Ombro chat this chat app's chat is: the open one, or the last one reopened."""
        live = self.live
        if live is not None and not live.closed:
            return live
        state = self.store.read()
        live = self.serve.sessions.new("chat")
        live.session.ensure_chat().via = self.adapter.name
        live.session.ensure_chat().from_phone = True
        path = self.home.chats_dir / f"{state.ombro_chat}.md" if state.ombro_chat else None
        self.live = live
        if path is not None and path.is_file():
            live.reopen(path)  # keeps the chat's own mark: one from the app stays the app's
            if live.worker is not None:
                live.worker.join(timeout=60)
        return live

    # -- what Ombro says -----------------------------------------------------------------

    def offer(self, message: dict[str, Any]) -> None:
        """From the relay, on any thread: kept for the sender. The live view (what Ombro is doing right
        now) is the app's; a chat app gets the typing indicator instead."""
        if message.get("type") in ("live", "job_live"):
            return
        self.outgoing.put(message)

    def _send_loop(self) -> None:
        while not self.stopping.is_set():
            try:
                m = self.outgoing.get(timeout=0.5)
            except queue.Empty:
                m = None
            try:
                if m is not None:
                    self.on_relay(m)
                self._typing()
            except ChannelError as e:
                if not e.retry:
                    self._fail(e)
                    return
                log.info("chat app: %s", e)
            except Exception:  # noqa: BLE001 - one bad message never stops the bridge
                log.exception("chat app: a message couldn't be sent")

    def _typing(self) -> None:
        live = self.live
        if live is None or live.state != "working" or not self.store.read().paired:
            return
        if self.clock() - self._last_typing >= TYPING_EVERY:
            self._last_typing = self.clock()
            self.adapter.typing(self.store.read().chat)

    def say(self, html: str, buttons: Rows | None = None) -> int:
        """Send to the paired chat, in pieces if long; a reply too long for MAX_PIECES goes as a file.
        Returns the last message's number (0 if no one is paired)."""
        state = self.store.read()
        if not state.paired:
            return 0
        pieces = words.split(html, self.adapter.text_limit)
        if len(pieces) > words.MAX_PIECES:
            path = self._as_file(words.plain(html))
            first = words.split(html, 1000)[0]
            self.adapter.send(state.chat, first + "\n\n<i>The rest is in the attached file.</i>")
            return self.adapter.send_file(state.chat, path).message
        sent = 0
        for n, piece in enumerate(pieces):
            sent = self.adapter.send(state.chat, piece, buttons if n == len(pieces) - 1 else None).message
        return sent

    def _as_file(self, text: str) -> Path:
        folder = self.home.secrets / "channel-files"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"ombro-reply-{int(self.clock())}.md"
        path.write_text(text, encoding="utf-8")
        return path

    def on_relay(self, m: dict[str, Any]) -> None:
        kind = m.get("type")
        live = self.live
        if m.get("session"):
            if live is None or m["session"] != live.id:
                return
            if kind == "event":
                text = words.event_text(m["event"])
                if text:
                    self.say(text)
            elif kind == "question":
                self.ask(m)
            elif kind == "question_closed":
                shown = self.questions.pop(m.get("id", ""), None)
                if shown:  # answered here or in the app: the buttons go
                    self.adapter.edit(self.store.read().chat, shown[0], shown[1])
            elif kind == "chat_saved":
                self.store.change(ombro_chat=m.get("chat") or "")
            return
        if kind == "job":
            self.on_job(m)
        elif kind == "counts":
            self.on_counts(m)
        elif kind == "notice":
            self.on_notice(m)

    def ask(self, m: dict[str, Any]) -> None:
        f = m.get("field") or {}
        qid = m["id"]
        if f.get("kind") == "text" and f.get("aside"):
            return  # the chat's own open question: Ombro has just asked it, and a reply answers it
        rows: list[list[Button]] = []
        if f.get("kind") == "yesno":
            rows = [[Button("Yes", f"q:{qid}:y"), Button("No", f"q:{qid}:n")]]
        elif f.get("kind") == "wait":
            rows = [[Button("Go on", f"q:{qid}:y")]]
        elif f.get("kind") == "choice":
            rows = [[Button(o["label"] or o["key"], f"q:{qid}:{n}")] for n, o in enumerate(f.get("options") or [])]
        text = self._question_text(m)
        msg = self.say(text, Rows(rows) if rows else None)
        if rows and msg:
            self.questions[qid] = (msg, text)

    def _question_text(self, m: dict[str, Any]) -> str:
        f = m.get("field") or {}
        text = str(m.get("prompt") or f.get("label") or "")
        if f.get("help"):
            text += f"\n{f['help']}"
        return words.esc(text)

    def on_job(self, m: dict[str, Any]) -> None:
        e = m.get("event") or {}
        state = self.store.read()
        if not state.paired:
            return
        mine = self.live is not None and m.get("job_id") in self.live.session.started
        if e.get("type") == "job_progress" and e.get("action") == "needs_you":
            if mine or state.tells("needs_you"):
                if state.content == "full":
                    self.say(
                        f"🖐 <b>{words.esc(e.get('name'))}</b> needs you at the computer.\n{words.esc(e.get('note') or '')}"
                    )
                else:
                    self.say("A job needs you at the computer.")
            return
        if e.get("type") != "job_ended" or e.get("quiet"):
            return  # a scheduled run that found nothing new ends quietly
        scheduled = _scheduled(self.home, m.get("job_id", ""))
        if not (mine or state.tells("scheduled" if scheduled else "jobs")):
            return
        self.send_ended(e, full=state.content == "full")

    def send_ended(self, e: dict[str, Any], *, full: bool) -> None:
        self.say(words.job_ended(e, full=full))
        if not full:
            return
        for f in e.get("files") or []:
            path = Path(f.get("path") or "")
            if not f.get("exists") or not path.is_file():
                continue
            if path.stat().st_size > self.adapter.upload_limit:
                self.say(f"{words.esc(path.name)} is too large to send here. Open it in Ombro.")
                continue
            self.adapter.send_file(self.store.read().chat, path)

    def on_notice(self, m: dict[str, Any]) -> None:
        """Something in the Hub can't wait (ombro.reach): said here, if alerts are wanted here."""
        state = self.store.read()
        if not m.get("chat") or not state.paired or not state.tells("alerts"):
            return
        self.say(words.notice(m, full=state.content == "full"))

    def on_counts(self, m: dict[str, Any]) -> None:
        """The counts changed: an approval may have arrived, or been decided in the app."""
        self.approvals.sync()

    def _catch_up(self, last_seen: float) -> None:
        """Jobs that ended while the bridge was away (the app closed, the laptop asleep): one message."""
        state = self.store.read()
        if not last_seen or not state.paired or not (state.tells("jobs") or state.tells("scheduled")):
            return
        ended = []
        for r in views.job_list(self.home):
            when = _timestamp(r.get("finished_at"))
            if r["active"] or when is None or when <= last_seen or r.get("nothing_new"):
                continue
            scheduled = str(r.get("source") or "").startswith("schedule ")
            if state.tells("scheduled" if scheduled else "jobs"):
                ended.append(r)
        if ended:
            try:
                self.say(words.catch_up(ended, full=state.content == "full"))
            except ChannelError as e:
                log.info("chat app: %s", e)

    # -- commands ---------------------------------------------------------------------

    def cmd_help(self, rest: str) -> None:
        self.say(words.HELP)

    cmd_start = cmd_help

    def cmd_status(self, rest: str) -> None:
        s = views.summary(self.home)
        c = s["counts"]
        rows = {r["job_id"]: r for r in views.job_list(self.home)}
        lines = []
        running = [rows[j]["name"] if j in rows else j for j in s["active_ids"]]
        if running:
            lines.append(f"<b>Running ({len(running)})</b>")
            lines += [f"• {words.esc(n)}" for n in running]
        else:
            lines.append("No jobs are running.")
        w = c["waiting"]
        lines.append(
            f"\n{w} item{'s' if w != 1 else ''} waiting for your approval."
            if w
            else "\nNothing waits for your approval."
        )
        nxt = [r for r in views.schedule_list(self.home) if r["enabled"] and r.get("next")]
        nxt.sort(key=lambda r: str(r["next"]))
        if nxt:
            lines.append(
                f"Next scheduled: {words.esc(nxt[0]['spec_title'] or nxt[0]['name'])}, {words.esc(nxt[0]['next'])}."
            )
        self.say("\n".join(lines))

    def cmd_jobs(self, rest: str) -> None:
        rows = [r for r in views.job_list(self.home) if not r.get("cleared_at")]
        rows.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        rows = rows[:8]
        if not rows:
            self.say("No jobs yet.")
            return
        self.listed_jobs = [r["job_id"] for r in rows]
        mark = {"completed": "✅", "failed": "❌", "running": "▶️"}
        buttons = [
            [Button(f"{mark.get(str(r['status']), '⏹')} {r['name']}"[:60], f"j:{n}")] for n, r in enumerate(rows)
        ]
        self.say("Your recent jobs. Tap one for its handover.", Rows(buttons))

    def tap_job(self, n: str) -> None:
        from ombro.session import job_ended

        try:
            job_id = self.listed_jobs[int(n)]
        except (ValueError, IndexError):
            self.say("That list is out of date. Send /jobs again.")
            return
        rows = {r["job_id"]: r for r in views.job_list(self.home)}
        if rows.get(job_id, {}).get("active"):
            self.say(f"{words.esc(rows[job_id]['name'])} is still running.")
            return
        self.send_ended(job_ended(self.home, job_id).to_dict(), full=self.store.read().content == "full")

    def cmd_approvals(self, rest: str) -> None:
        self.approvals.list()

    def cmd_hub(self, rest: str) -> None:
        from ombro import hub

        self.say(words.hub_list(hub.feed(self.home), full=self.store.read().content == "full"))

    def cmd_scheduled(self, rest: str) -> None:
        rows = [r for r in views.schedule_list(self.home) if not r.get("ended")]
        if not rows:
            self.say("No scheduled jobs.")
            return
        self.listed_schedules = [r["name"] for r in rows[:10]]
        lines, buttons = ["<b>Scheduled</b>"], []
        for n, r in enumerate(rows[:10]):
            title = r["spec_title"] or r["name"]
            on = "" if r["enabled"] else " (paused)"
            lines.append(f"• {words.esc(title)}{on}: {words.esc(r['when'])}")
            label = f"{'Pause' if r['enabled'] else 'Resume'} {title}"[:60]
            buttons.append([Button(label, f"s:{'p' if r['enabled'] else 'r'}:{n}")])
        self.say("\n".join(lines), Rows(buttons))

    def tap_schedule(self, rest: str) -> str:
        from ombro import schedules
        from ombro.settings import SetupError

        what, _, n = rest.partition(":")
        try:
            name = self.listed_schedules[int(n)]
            sch = schedules.find_schedule(self.home, name)
        except (ValueError, IndexError, SetupError, LookupError):
            return "That list is out of date. Send /scheduled again."
        on = what == "r"
        schedules.set_enabled(sch.path, on)
        if on:
            self.serve.ensure_scheduler()
        self.say(f"{'Resumed' if on else 'Paused'} {words.esc(sch.name)}.")
        return "Resumed" if on else "Paused"

    def cmd_stop(self, rest: str) -> None:
        if not rest:
            live = self.live
            if live is None or live.state not in ("working", "waiting"):
                self.say("I'm not doing anything just now. To stop a job, send /stop and its name.")
                return
            live.interrupt()
            return
        want = rest.lower()
        rows = [r for r in views.job_list(self.home) if r["active"]]
        found = [r for r in rows if want in (r["job_id"].lower(), r["name"].lower())] or [
            r for r in rows if want in r["name"].lower()
        ]
        if len(found) != 1:
            self.say(
                "No running job by that name." if not found else "More than one running job matches. Be more exact."
            )
            return
        job_dir = Path(found[0]["path"])
        meta, _ = jobs.read_job(job_dir)
        pid = meta.get("pid")
        if pid and jobs.pid_alive(int(pid)):
            os.kill(int(pid), signal.SIGTERM)
            self.say(f"Stopping {words.esc(found[0]['name'])}. It writes its handover first.")
        else:
            jobs.reap_dead_jobs(self.home)
            self.say(f"{words.esc(found[0]['name'])} had already stopped.")

    def cmd_chats(self, rest: str) -> None:
        """Your recent chats, the app's and the phone's: tap one to carry on in it here."""
        rows = views.chat_list(self.home)[:CHATS_SHOWN]
        if not rows:
            self.say("No chats yet. Send a message to start one.")
            return
        current = self.store.read().ombro_chat
        self.listed_chats = [r["name"] for r in rows]
        buttons = [
            [Button(("• " if r["name"] == current else "") + f"{r['title']} ({r['when']})"[:60], f"c:{n}")]
            for n, r in enumerate(rows)
        ]
        self.say("Your recent chats. Tap one to carry on in it here.", Rows(buttons))

    def tap_chat(self, n: str) -> str:
        try:
            name = self.listed_chats[int(n)]
            chat = views.chat(self.home, name)
        except (ValueError, IndexError, LookupError, OSError):
            return "That list is out of date. Send /chats again."
        live, self.live = self.live, None
        self.held = []
        if live is not None:
            self.serve.sessions.remove(live.id)
        self.store.change(ombro_chat=name)
        lines = [f"Carrying on in <b>{words.esc(chat['title'])}</b>."]
        last = next((t for t in reversed(chat["turns"]) if t["who"] == "lead" and t["text"].strip()), None)
        if last:
            text = last["text"].strip()
            text = text if len(text) <= 800 else text[:799] + "…"
            lines += ["", "<i>Where it got to:</i>", words.markdown(text)]
        self.say("\n".join(lines))
        return ""

    def cmd_new(self, rest: str) -> None:
        live, self.live = self.live, None
        self.held = []
        if live is not None:
            self.serve.sessions.remove(live.id)
        self.store.change(ombro_chat="")
        self.say("A fresh chat. What's on your mind?")
        if rest:
            self.to_ombro(rest)

    def cmd_notify(self, rest: str) -> None:
        state = self.store.read()
        content = "notify" if state.content == "full" else "full"
        self.store.change(content=content)
        if content == "notify":
            self.say(
                "Notify only: I'll say when something needs you, and keep the details in the app. Send /notify to switch back."
            )
        else:
            self.say("Full messages: job handovers and what waits for you are sent here in full.")

    def cmd_unpair(self, rest: str) -> None:
        self.say("Unpaired. This chat no longer talks to Ombro. Pair again from Settings › Chat apps.")
        live, self.live = self.live, None
        if live is not None:
            self.serve.sessions.remove(live.id)
        self.store.unpair()
        self.serve.relay.publish({"type": "channels", "channel": self.adapter.name})


def _scheduled(home, job_id: str) -> bool:
    try:
        meta, _ = jobs.read_job(jobs.find_job(home, job_id))
    except Exception:  # noqa: BLE001 - gone, or being written
        return False
    return str(meta.get("source") or "").startswith("schedule ")


def _timestamp(text: Any) -> float | None:
    from datetime import datetime

    if not text:
        return None
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None
