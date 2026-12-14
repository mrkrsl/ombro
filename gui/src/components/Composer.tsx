// The foot of the conversation: the thinking line (just above it, at the end of the chat), quick
// answers, and one row: Chat/Brief, the input with its slash menu and its drawn caret, the paperclip
// and send. Questions from the Lead are answered
// here, as in the terminal; a secret switches the input to hidden.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ArrowUp, FileText, FolderOpen, Maximize2, Minimize2, Paperclip, X } from "lucide-react";
import type { CommandView, Live } from "../api/types";
import type { Attachment } from "../api/serve";
import { listAnswers, quickAnswers, type Conversation } from "../store/conversation";
import { useStore } from "../store/store";
import { fileManager, isMac } from "../platform";
import { ThinkingAvatar } from "./Avatar";
import { Caret, caretIntoView } from "./Caret";
import { Fences } from "./Fences";
import { bulletise, draft, inCodeBlock, keepDraft, listEdit, unbulletise } from "../typing";

function fileName(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

/** Drafts to edit by hand: they open in the app your Mac uses for them; Done hands them back.
 * With a server elsewhere, a copy is opened here and Done sends it back. */
function Editing({ paths, onDone, onProblem }: { paths: string[]; onDone: () => void; onProblem: (p: string) => void }) {
  const openPath = useStore((s) => s.openPath);
  const remote = useStore((s) => s.remote);
  const open = (p: string) =>
    openPath(p, "open").catch(() =>
      onProblem(`No app would open ${fileName(p)}. Show it in ${fileManager} and open it with a text editor instead.`),
    );
  const opened = useRef("");
  useEffect(() => {
    const key = paths.join("|");
    if (opened.current === key) return;
    opened.current = key;
    paths.forEach((p) => void open(p));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [paths]);
  return (
    <div className="editing">
      {remote ? (
        <p>
          I've opened a copy of the draft from the server in your text editor. Make your changes, save the file, then
          come back and choose Done: your changes go back to the server. To keep it as it was, choose Done without saving.
        </p>
      ) : (
        <p>
          I've opened the draft in your text editor. Make your changes, save the file, then come back and choose Done.
          To keep it as it was, choose Done without saving.
        </p>
      )}
      <div className="quick">
        {paths.map((p) => [
          <button key={`open-${p}`} className="secondary" onClick={() => void open(p)}>
            <FileText size={14} aria-hidden="true" /> Open {fileName(p)}
          </button>,
          <button key={`show-${p}`} className="secondary" onClick={() => void openPath(p, "reveal").catch((e) => onProblem(String(e)))}>
            <FolderOpen size={14} aria-hidden="true" /> Show in {fileManager}
          </button>,
        ])}
        <button className="primary" onClick={onDone}>
          Done
        </button>
      </div>
    </div>
  );
}

/** The listed commands that start with what has been typed after the /. */
export function matching(commands: CommandView[], text: string): CommandView[] {
  if (!text.startsWith("/") || /\s/.test(text)) return [];
  const word = text.toLowerCase();
  return commands.filter((c) => c.name.startsWith(word));
}

/** What happens to each kind of attached file, on its chip. */
const CHIP_HELP: Record<Attachment["kind"], string> = {
  text: "Its text goes to Ombro with your message",
  pdf: "Its text goes to Ombro with your message",
  word: "Its text goes to Ombro with your message",
  image: "Shown to Ombro if its model can see images; a brief from this chat gets the file",
  other: "Ombro can't read this here; a brief from this chat gets the file",
};

/** A file being dragged over the window (not text, or a link). */
function hasFiles(e: DragEvent): boolean {
  return Array.from(e.dataTransfer?.types ?? []).includes("Files");
}

/** True once `on` has held for `ms`, false as soon as it stops. Opening a saved chat works for a
 * moment, as it reads the chat back; that blink of work shows nothing. */
function useHeld(on: boolean, ms: number): boolean {
  const [held, setHeld] = useState(false);
  useEffect(() => {
    setHeld(false);
    if (!on) return;
    const t = setTimeout(() => setHeld(true), ms);
    return () => clearTimeout(t);
  }, [on, ms]);
  return on && held;
}

function capitalise(s: string): string {
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : s;
}

/** What Ombro is doing, in words: a few from its thinking, the tool it's using, or plain "Thinking". */
export function LiveWords({ line }: { line: string }) {
  const words = line.trim() || "Thinking";
  // The dots are drawn (" …"), unless the words already trail off.
  return <span className={words.endsWith("…") ? "thinking-words" : "thinking-word thinking-words"}>{words}</span>;
}

/** How long Ombro has been on this turn, and the tokens it has written so far: a timer that keeps
 * going between updates. "~" while the count is still an estimate. */
export function LiveFacts({ now }: { now: Live }) {
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(t);
  }, []);
  const seconds = Math.max(0, Math.floor(Date.now() / 1000 - now.started));
  const time = seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
  const t = now.tokens ?? 0;
  const tokens = t > 0 ? ` · ${now.estimated ? "~" : ""}${t < 1000 ? t : `${(t / 1000).toFixed(1)}k`} tokens` : "";
  return (
    <span className="live-facts">
      {time}
      {tokens}
    </span>
  );
}

export function Composer({ conversation }: { conversation: Conversation | null }) {
  const { send, answer, interrupt, setMode, commands, doneEditing, say } = useStore();
  const { attached, attaching, attachFiles, unattach } = useStore();
  const title = useStore((s) => (conversation ? (s.titles[conversation.id] ?? "") : ""));
  // A job from the chat on screen is running: the thinking line stays, working in the background.
  const jobOn = useStore((s) => {
    const chat = s.current === conversation?.id ? s.chats.find((c) => c.name === s.chatOn) : undefined;
    return !!chat?.jobs.some((id) => s.running.includes(id));
  });
  // What that job's step is doing right now, in words, with the crew member whose step it is.
  const jobLine = useStore((s) => {
    const chat = s.current === conversation?.id ? s.chats.find((c) => c.name === s.chatOn) : undefined;
    const id = chat?.jobs.filter((j) => s.running.includes(j) && s.jobNow[j]).at(-1);
    const now = id ? s.jobNow[id] : undefined;
    return now?.line ? `${capitalise(now.role)}: ${now.line}` : "";
  });
  const [dragging, setDragging] = useState(false);
  const picker = useRef<HTMLInputElement | null>(null);
  const editing = conversation?.editing ?? null;
  // What you've typed and not sent is kept for the chat, so going to another page and back (or, for a
  // saved chat, quitting and coming back) leaves it as it was. Never for a secret.
  const draftKey = useStore((s) =>
    s.current === conversation?.id && s.chatOn ? `chat:${s.chatOn}` : `session:${conversation?.id ?? "home"}`,
  );
  const [text, setTextNow] = useState(() => draft(draftKey));
  const keyRef = useRef(draftKey);
  useEffect(() => {
    if (keyRef.current === draftKey) return;
    // A saved chat's name arrives once its first message is sent: what's typed carries over to it.
    const carried = keyRef.current.startsWith("session:") && draftKey.startsWith("chat:") ? draft(keyRef.current) : "";
    if (carried) keepDraft(keyRef.current, "");
    keyRef.current = draftKey;
    const next = draft(draftKey) || carried;
    keepDraft(draftKey, next);
    setTextNow(next);
  }, [draftKey]);
  const secretRef = useRef(false);
  const setText = (v: string | ((t: string) => string)) =>
    setTextNow((t) => {
      const next = typeof v === "function" ? v(t) : v;
      if (!secretRef.current) keepDraft(keyRef.current, next);
      return next;
    });
  // The bigger box for a long message: the same words, with room, opened and closed as often as you like.
  const [big, setBig] = useState(false);
  const [long, setLong] = useState(false);
  const bigArea = useRef<HTMLTextAreaElement | null>(null);
  // A message that didn't reach serve comes back here, to send again.
  const returned = useStore((s) => s.returned);
  const takeReturned = useStore((s) => s.takeReturned);
  useEffect(() => {
    if (!returned) return;
    setText((t) => t || returned);
    takeReturned();
  }, [returned, takeReturned]);
  const [pick, setPick] = useState(0);
  const [menuClosed, setMenuClosed] = useState(false);
  const area = useRef<HTMLTextAreaElement | HTMLInputElement | null>(null);
  const list = useRef<HTMLUListElement | null>(null);

  const question = conversation?.question ?? null;
  const secret = question?.field.kind === "secret";
  secretRef.current = secret;
  const working = conversation?.state === "working" && !question && !editing;
  const thinking = useHeld(working, 400);
  // Esc stops the Lead's reply in an ordinary chat, never an
  // interview: set-up, a new crew member or a brief end only when you say so (/quit, /chat).
  const canStop = working && conversation?.kind === "chat" && (conversation?.mode ?? "Chat") === "Chat";
  // The menu shows while a question is open too: a page or the theme can be opened mid-question.
  const menu = useMemo(() => (menuClosed || secret ? [] : matching(commands, text)), [commands, text, menuClosed, secret]);
  const quick = quickAnswers(question);
  const choices = listAnswers(question);
  const mode = conversation?.mode ?? "Chat";

  useEffect(() => {
    area.current?.focus();
  }, [question?.id, conversation?.id]);

  // The conversation's slot for the thinking line, under its last message (none on the new chat
  // screen). Looked for after each render: the conversation is drawn in the same pass as this.
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  useLayoutEffect(() => {
    const el = document.getElementById("thinking-slot");
    if (el !== slot) setSlot(el);
  });

  // The input is where the window's typing goes: a click on the page or the foot that isn't on
  // something of its own (a button, a link, a field, text being selected) puts the caret back in it,
  // and so does coming back to the window when nothing in it has focus.
  useEffect(() => {
    const MINE = "a, button, input, textarea, select, summary, label, [contenteditable], [role='button'], [role='option'], [tabindex]";
    function click(e: MouseEvent) {
      const t = e.target as Element | null;
      if (!t || !t.closest(".main, .foot-bar") || t.closest(MINE) || t.closest(".big-editor")) return;
      const sel = window.getSelection();
      if (sel && !sel.isCollapsed) return; // reading or copying: leave the selection be
      area.current?.focus({ preventScroll: true });
    }
    function back() {
      if (!document.activeElement || document.activeElement === document.body) area.current?.focus({ preventScroll: true });
    }
    document.addEventListener("click", click);
    window.addEventListener("focus", back);
    return () => {
      document.removeEventListener("click", click);
      window.removeEventListener("focus", back);
    };
  }, []);

  useEffect(() => {
    setPick(0);
  }, [text]);

  // Files dropped anywhere on the window are attached to the next message.
  useEffect(() => {
    let depth = 0;
    function enter(e: DragEvent) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth += 1;
      setDragging(true);
    }
    function over(e: DragEvent) {
      if (hasFiles(e)) e.preventDefault();
    }
    function leave(e: DragEvent) {
      if (!hasFiles(e)) return;
      depth = Math.max(0, depth - 1);
      if (depth === 0) setDragging(false);
    }
    function drop(e: DragEvent) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      setDragging(false);
      const files = Array.from(e.dataTransfer?.files ?? []);
      if (files.length) void attachFiles(files);
      area.current?.focus();
    }
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, [attachFiles]);

  // Cmd / (App.tsx): open the / menu with every command.
  useEffect(() => {
    function open() {
      setText("/");
      setMenuClosed(false);
      area.current?.focus();
    }
    window.addEventListener("ombro:commands", open);
    return () => window.removeEventListener("ombro:commands", open);
  }, []);

  // The list is taller than its box: keep the picked command in view as the arrows move.
  useEffect(() => {
    const el = list.current?.children[pick] as HTMLElement | undefined;
    el?.scrollIntoView?.({ block: "nearest" });
  }, [pick]);

  // The box is as tall as its lines. They rewrap when its width changes (a pane dragged wider or
  // narrower, the window resized), not only as you type, so it's measured again then too.
  function grow(el: HTMLTextAreaElement) {
    // Measuring resets where the box is scrolled to: put it back, and with the caret at the end (a new
    // line, the next item of a list), keep the end in view.
    const top = el.scrollTop;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
    el.scrollTop = document.activeElement === el && el.selectionEnd === el.value.length ? el.scrollHeight : top;
    // Five lines or more: the box is about to stop growing, so the bigger one is offered.
    const line = parseFloat(getComputedStyle(el).lineHeight) || 24;
    setLong(el.scrollHeight >= line * 5);
  }

  useLayoutEffect(() => {
    if (area.current instanceof HTMLTextAreaElement) grow(area.current);
  }, [text, secret]);

  useEffect(() => {
    const el = area.current;
    if (!(el instanceof HTMLTextAreaElement) || typeof ResizeObserver === "undefined") return;
    let width = el.clientWidth;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth === width) return; // its own height changing: nothing to rewrap
      width = el.clientWidth;
      grow(el);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [secret]);

  /** What was typed, with "- " or "* " at the start of a line turned into a bullet. */
  function typed(el: HTMLTextAreaElement): string {
    const at = el.selectionStart;
    const b = at === el.selectionEnd ? bulletise(el.value, at) : null;
    if (b === null) return el.value;
    requestAnimationFrame(() => el.setSelectionRange(at, at));
    return b;
  }

  function submit(value = text) {
    value = secret ? value : unbulletise(value);
    if (question && (secret || !value.trim().startsWith("/"))) {
      void answer(value);
    } else {
      if (!value.trim() && !attached.length) return;
      if (attaching) {
        say("Wait a moment: a file is still being attached.");
        return;
      }
      void send(value);
    }
    setText("");
    setMenuClosed(false);
  }

  function take(cmd: CommandView) {
    setText(cmd.name + " ");
    setMenuClosed(true);
    area.current?.focus();
  }

  function onKey(e: React.KeyboardEvent) {
    if (menu.length) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        setPick((p) => (p + (e.key === "ArrowDown" ? 1 : menu.length - 1)) % menu.length);
        return;
      }
      if (e.key === "Tab" || (e.key === "Enter" && !e.shiftKey && text.trim() !== menu[pick].name)) {
        e.preventDefault();
        take(menu[pick]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setMenuClosed(true);
        return;
      }
    }
    if (e.key === "Escape" && canStop) {
      e.preventDefault();
      void interrupt();
      return;
    }
    if (e.key !== "Enter" || e.nativeEvent.isComposing || secret) return;
    const el = e.currentTarget as HTMLTextAreaElement;
    // Enter sends, except inside a ``` block; Shift+Enter is a new line, and in a list the next item.
    if (!e.shiftKey && !inCodeBlock(el.value, el.selectionStart)) {
      e.preventDefault();
      submit();
      return;
    }
    newLine(e, el);
  }

  /** A new line typed: in a list, the next item (or, on an empty one, the end of the list). */
  function newLine(e: React.KeyboardEvent, el: HTMLTextAreaElement) {
    const edit = listEdit(el.value, el.selectionStart, el.selectionEnd);
    if (!edit) return; // the field's own new line
    e.preventDefault();
    // Typed in as the field's own typing would be: it scrolls to the new line, and Cmd Z undoes it.
    el.setSelectionRange(edit.from, edit.to);
    const done = edit.insert
      ? document.execCommand?.("insertText", false, edit.insert)
      : document.execCommand?.("delete", false);
    if (done) {
      requestAnimationFrame(() => caretIntoView(el)); // after the box has grown to fit
      return;
    }
    // No execCommand (tests): set it by hand.
    setText(el.value.slice(0, edit.from) + edit.insert + el.value.slice(edit.to));
    requestAnimationFrame(() => {
      const at = edit.from + edit.insert.length;
      el.setSelectionRange(at, at);
      caretIntoView(el);
    });
  }

  /** In the bigger box, Enter is a new line and Cmd (Ctrl) Enter sends. */
  function onBigKey(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Escape") {
      e.preventDefault();
      closeBig();
      return;
    }
    if (e.key !== "Enter" || e.nativeEvent.isComposing) return;
    if (isMac ? e.metaKey : e.ctrlKey) {
      e.preventDefault();
      setBig(false);
      submit();
      return;
    }
    newLine(e, e.currentTarget);
  }

  function openBig() {
    const small = area.current;
    const at = small ? [small.selectionStart ?? text.length, small.selectionEnd ?? text.length] : [text.length, text.length];
    setBig(true);
    requestAnimationFrame(() => {
      bigArea.current?.focus();
      bigArea.current?.setSelectionRange(at[0], at[1]);
    });
  }

  function closeBig() {
    const at = bigArea.current ? [bigArea.current.selectionStart, bigArea.current.selectionEnd] : [text.length, text.length];
    setBig(false);
    requestAnimationFrame(() => {
      const small = area.current;
      if (!(small instanceof HTMLTextAreaElement)) return;
      small.focus();
      small.setSelectionRange(at[0], at[1]);
    });
  }

  // Cmd (Ctrl) Shift E opens and closes the bigger box.
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (e.key.toLowerCase() !== "e" || !e.shiftKey || e.altKey || !(isMac ? e.metaKey : e.ctrlKey)) return;
      if (secretRef.current) return;
      e.preventDefault();
      if (bigArea.current) closeBig();
      else openBig();
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text]);

  // The hint shows on an empty chat; once it's under way, a quiet "Reply to Ombro…" says where to type.
  const started = (conversation?.lines.length ?? 0) > 0;
  const placeholder = secret
    ? "Hidden as you type"
    : started
      ? " Reply to Ombro…"
      : question
        ? "Your answer"
        : mode === "Brief"
          ? "Complete the brief interview, or /chat"
          : " Chat or /brief";

  const thinkingLine = (
    <div className="thinking" aria-live="polite">
      {thinking ? (
        <span className="working-pill">
          <ThinkingAvatar title={title} /> <LiveWords line={conversation?.now?.line ?? ""} />
          {conversation?.now && <LiveFacts now={conversation.now} />}
        </span>
      ) : (
        jobOn && !working && (
          <span className="working-pill">
            <ThinkingAvatar title={title} background /> Working in the background
            {jobLine && <span className="live-facts thinking-words">{jobLine}</span>}
          </span>
        )
      )}
    </div>
  );

  return (
    <div className="foot">
      <div className="column">
        {/* At the end of the conversation, under the last message, when there is one (the slot the
            conversation leaves for it); otherwise just above the foot. */}
        {slot ? createPortal(thinkingLine, slot) : thinkingLine}
        {editing && (
          <Editing paths={editing.paths} onDone={() => void doneEditing()} onProblem={(p) => say(p, "error")} />
        )}
        {choices.length > 0 && (
          <ul className="choices" aria-label={question?.field.label || "Choices"}>
            {choices.map((c) => (
              <li key={c.value}>
                <button
                  className="choice"
                  onClick={() => void answer(c.value, c.label)}
                >
                  <span className="key">{c.value}</span> {c.label}
                </button>
              </li>
            ))}
          </ul>
        )}
        {quick.length > 0 && (
          <div className="quick">
            {quick.map((q) => (
              <button key={String(q.value)} className="primary" onClick={() => void answer(q.value, q.label)}>
                {q.label}
              </button>
            ))}
          </div>
        )}
        <div className={dragging ? "composer dropping" : "composer"}>
          {dragging && <div className="drop-hint">Drop to attach to your next message</div>}
          {(attached.length > 0 || attaching > 0) && (
            <ul className="attached" aria-label="Attached files">
              {attached.map((a) => (
                <li key={a.path} className="chip" title={CHIP_HELP[a.kind]}>
                  <Paperclip size={13} aria-hidden="true" /> {a.name}
                  <button className="icon-button" aria-label={`Remove ${a.name}`} onClick={() => unattach(a.path)}>
                    <X size={13} />
                  </button>
                </li>
              ))}
              {attaching > 0 && <li className="chip muted">Attaching…</li>}
            </ul>
          )}
          {menu.length > 0 && (
            <ul ref={list} className="slash" role="listbox" aria-label="Commands">
              {menu.map((c, i) => (
                <li
                  key={c.name}
                  role="option"
                  aria-selected={i === pick}
                  onMouseEnter={() => setPick(i)}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    take(c);
                  }}
                >
                  <span className="cmd">{c.name}</span>
                  <span className="help">{c.help}</span>
                </li>
              ))}
            </ul>
          )}
          <div className="input-box">
            <div className="modes" role="group" aria-label="Mode">
              <button aria-pressed={mode === "Chat"} onClick={() => void setMode("Chat")}>
                Chat
              </button>
              <button aria-pressed={mode === "Brief"} onClick={() => void setMode("Brief")}>
                Brief
              </button>
            </div>
            {!secret && (
              <>
                <button
                  className="icon-button attach"
                  aria-label="Attach files"
                  title="Attach files (or drop them on the window)"
                  onClick={() => picker.current?.click()}
                >
                  <Paperclip size={18} />
                </button>
                <input
                  ref={picker}
                  type="file"
                  multiple
                  hidden
                  data-testid="attach-input"
                  onChange={(e) => {
                    const files = Array.from(e.target.files ?? []);
                    e.target.value = "";
                    if (files.length) void attachFiles(files);
                  }}
                />
              </>
            )}
            {secret ? (
              <input
                ref={(el) => {
                  area.current = el;
                }}
                type="password"
                aria-label={question?.field.label || "Secret"}
                placeholder={placeholder}
                value={text}
                autoComplete="off"
                onChange={(e) => setText(e.target.value)}
                onKeyDown={onKey}
              />
            ) : (
              <textarea
                ref={(el) => {
                  area.current = el;
                }}
                rows={1}
                aria-label={question ? question.field.label || "Your answer" : "Message"}
                placeholder={placeholder}
                value={text}
                onChange={(e) => {
                  setText(typed(e.target));
                  setMenuClosed(false);
                }}
                onKeyDown={onKey}
              />
            )}
            <Caret field={area} text={text} />
            {!secret && <Fences field={area} text={text} />}
            <button className="icon-button send" aria-label="Send" onClick={() => submit()}>
              <ArrowUp size={22} />
            </button>
            {long && !secret && !big && (
              <button
                className="icon-button expand"
                aria-label="Write in a bigger box"
                title={`Write in a bigger box (${isMac ? "⌘⇧E" : "Ctrl+Shift+E"})`}
                onClick={openBig}
              >
                <Maximize2 size={16} />
              </button>
            )}
          </div>
        </div>
      </div>
      {big && !secret && (
        <div className="big-editor" role="dialog" aria-label="Your message">
          <textarea
            ref={bigArea}
            aria-label={question ? question.field.label || "Your answer" : "Message"}
            value={text}
            onChange={(e) => {
              setText(typed(e.target));
              setMenuClosed(false);
            }}
            onKeyDown={onBigKey}
          />
          <Fences field={bigArea} text={text} />
          <div className="big-foot">
            <span className="hint">
              {isMac ? "⌘↩" : "Ctrl+Enter"} sends · {isMac ? "⌘⇧E" : "Ctrl+Shift+E"} or Esc goes back
            </span>
            <button
              className="icon-button"
              aria-label="Back to the small box"
              title={`Back to the small box (${isMac ? "⌘⇧E" : "Ctrl+Shift+E"})`}
              onClick={closeBig}
            >
              <Minimize2 size={16} />
            </button>
            <button
              className="icon-button send"
              aria-label="Send"
              onClick={() => {
                setBig(false);
                submit();
              }}
            >
              <ArrowUp size={22} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
