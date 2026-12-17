// The conversation's lines: the Lead's words, yours, Ombro's notes, progress, and the way to each
// delivered job's handover.

import { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowRight, Check, Paperclip } from "lucide-react";
import type { JobOffer, Report } from "../api/types";
import { leadsIn, reportSummary, splitReport, type Line, type QuestionLine } from "../store/conversation";
import type { Place } from "../store/store";
import { screenFor, useStore } from "../store/store";
import { unreachable } from "../api/serve";
import { bringForward, isMac, whenVisible } from "../platform";
import { Markdown, MarkdownFile } from "./Markdown";
import { blocks, inlineParts } from "../typing";
import { grew } from "../stayAtEnd";
import { ReplyAvatar } from "./Avatar";
import { FlowCard, IdeaCard } from "./FlowCard";
import { TypedMarkdown, hasTyped, markTyped, typingOn } from "./Typing";

/** The Lead's own words: what gets an avatar beside it. */
const spoken = (l: Line | undefined) => l?.kind === "lead" || l?.kind === "again" || l?.kind === "idea" || l?.kind === "question";

/** The lines of a conversation. `chat` names it (so a reply's avatar knows it has played its intro
 * when you come back); `busy`: the Lead is working, and the thinking avatar is the one moving. */
export function Lines({ lines: all, chat = "", busy = false }: { lines: Line[]; chat?: string; busy?: boolean }) {
  const closed = useStore((s) => s.closedCards);
  // A closed card takes its avatar too; what leads up to a question waits for the question's card.
  const lines = all.filter((l, i) => (l.kind !== "idea" || !closed.includes(l.idea)) && !(leadsIn(l) && i === all.length - 1));
  // One avatar per turn of the Lead's: on the first of its lines in a row.
  const turns = lines.map((l, i) => spoken(l) && !spoken(lines[i - 1]));
  // The newest turn may move, unless it came back from a reopened chat's past.
  let newest = -1;
  for (let i = lines.length - 1; i >= 0; i--) {
    if (turns[i]) {
      const l = lines[i];
      newest = l.kind === "lead" && l.past ? -1 : i;
      break;
    }
  }
  // What was already here when this chat was shown never types: only replies arriving while you watch.
  const shown = useRef<{ chat: string; keys: Set<string> } | null>(null);
  if (shown.current?.chat !== chat) shown.current = { chat, keys: new Set(lines.map((l) => l.key)) };
  const typing = (l: Line) =>
    l.kind === "lead" && !l.past && !l.streamed && !l.key.startsWith("local-") && !shown.current!.keys.has(l.key) && !hasTyped(`${chat}:${l.key}`);
  return (
    <div className="lines" role="log" aria-live="polite">
      {lines.map((l, i) =>
        turns[i] ? (
          <div key={l.key} className="turn">
            <ReplyAvatar id={`${chat}:${l.key}`} seed={l.kind === "lead" || l.kind === "again" ? l.text : l.kind === "idea" || l.kind === "question" ? l.title : l.key} moving={i === newest && !busy} quiet={busy} />
            <LineView line={l} typing={typing(l) ? `${chat}:${l.key}` : ""} />
          </div>
        ) : (
          <LineView key={l.key} line={l} typing={typing(l) ? `${chat}:${l.key}` : ""} />
        ),
      )}
    </div>
  );
}

/** The Lead's words: typing themselves out if `typing` names a new reply, else shown whole. */
function LeadWords({ text, typing }: { text: string; typing: string }) {
  // Decided once, when the reply arrives: it types, or it never does.
  const [id] = useState(() => (typing && typingOn() ? typing : ""));
  const [, setDone] = useState(false);
  if (!id || hasTyped(id)) return <Markdown className="line lead" text={text} />;
  return (
    <TypedMarkdown
      className="line lead"
      text={text}
      onDone={() => {
        markTyped(id);
        setDone(true);
      }}
    />
  );
}

function LineView({ line, typing = "" }: { line: Line; typing?: string }) {
  const show = useStore((s) => s.show);
  const showSettings = useStore((s) => s.showSettings);
  const feedOn = useStore((s) => s.prefs?.background_feed !== false);
  switch (line.kind) {
    case "lead":
      return line.items?.length ? (
        <div className="line-with-items">
          <LeadWords text={line.text} typing={typing} />
          <Items items={line.items} />
        </div>
      ) : (
        <LeadWords text={line.text} typing={typing} />
      );
    case "you":
      return <YouLine text={line.text} />;
    case "note":
      return (
        <div className={`line note ${line.level}`}>
          {line.text}
          {line.items.length > 0 && <Items items={line.items} />}
        </div>
      );
    case "settings":
      return <SettingsLine line={line} />;
    case "progress":
      return <div className="line progress">{line.text}</div>;
    case "job":
      // A background job's steps, unless "updates in main chat" is off (the inspector still shows them).
      return feedOn ? (
        <div className="line job">
          <b>Background:</b> {line.text}
        </div>
      ) : null;
    case "livereport":
      return <Delivered jobId={line.jobId} />;
    case "page": {
      const { page } = screenFor(line.screen);
      return (
        <div className="line note done">
          {line.text}{" "}
          <button className="link-button" onClick={() => (page ? showSettings(page) : show(line.screen as Place, line.args))}>
            Open {page ? "Settings" : line.screen[0].toUpperCase() + line.screen.slice(1)}
          </button>
        </div>
      );
    }
    case "again":
      return <AgainOffer title={line.title} text={line.text} offers={line.offers} />;
    case "question":
      return <QuestionCard line={line} />;
    case "idea":
      return <IdeaCard idea={line.idea} title={line.title} why={line.why} />;
    case "needs":
      return <NeedsYou line={line} />;
    case "consult":
      return <Consulting id={line.id} who={line.who} why={line.why} status={line.status} />;
    case "crew":
      return (
        <div className="crew-answer">
          <div className="crew-who">From {line.who}</div>
          <Markdown className="line lead" text={line.text} />
          {line.files.length > 0 && <Items items={line.files} />}
        </div>
      );
    case "error":
      return <div className="line error">{line.text}</div>;
    case "proposal":
      return (
        <div className="line card">
          {line.files.map((f) => (
            <div key={f.path}>
              <h4>
                {f.label} ({f.replaces ? "updates the current file" : "new file"})
              </h4>
              <MarkdownFile text={f.text.trimEnd()} />
              {f.diff && f.diff.length > 0 && <Changes lines={f.diff} />}
            </div>
          ))}
          {line.warnings.map((w, i) => (
            <p key={i} className="line note">
              Note: {w}
            </p>
          ))}
        </div>
      );
  }
}

// An item longer than this shows its start and "Show all", never cut silently. As outward.folded.
const FOLD_CHARS = 600;
const FOLD_LINES = 8;

/** The start of an item too long to show whole at first, or null if it is short enough. */
export function folded(item: string): string | null {
  const lines = item.split("\n");
  if (item.length <= FOLD_CHARS && lines.length <= FOLD_LINES) return null;
  return lines.slice(0, FOLD_LINES).join("\n").slice(0, FOLD_CHARS / 2).trimEnd();
}

/** A list beneath a line, such as every argument of an action you're asked to approve: each in full,
 * a long one folded with a "Show all" that opens it. */
export function Items({ items }: { items: string[] }) {
  return (
    <ul className="line-items">
      {items.map((item, i) => (
        <FoldItem key={i} item={item} />
      ))}
    </ul>
  );
}

function FoldItem({ item }: { item: string }) {
  const [open, setOpen] = useState(false);
  const start = folded(item);
  if (start === null) return <li>{item}</li>;
  return (
    <li>
      {open ? item : `${start} …`}{" "}
      <button className="link-button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Show less" : `Show all (${item.length.toLocaleString("en-GB")} characters)`}
      </button>
    </li>
  );
}

/** What a proposal changes in the current file: apart from the file itself, folded away until asked
 * for, wrapped, with no diff headers. Before, a raw diff under the rendered brief read as part
 * of it, and its long lines widened the page. */
export function Changes({ lines }: { lines: string[] }) {
  return (
    <details className="changes">
      <summary>Changes from the current file</summary>
      <div className="diff">
        {lines
          .filter((l) => !l.startsWith("@@"))
          .map((l, i) => {
            const kind = l.startsWith("+") ? "added" : l.startsWith("-") ? "removed" : l === "⋯" ? "gap" : "same";
            return (
              <div key={i} className={kind}>
                {kind === "added" || kind === "removed" ? l.slice(1) || " " : l.replace(/^ /, "") || " "}
              </div>
            );
          })}
      </div>
    </details>
  );
}

const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** A crew member the Lead asked: a pill with its stop while it works, then a quiet line of what it was asked. */
function Consulting({ id, who, why, status }: { id: string; who: string; why: string; status: string }) {
  const stopConsult = useStore((s) => s.stopConsult);
  const [stopping, setStopping] = useState(false);
  if (status !== "running") {
    const how = status === "done" ? "Asked" : status === "stopped" ? "Stopped asking" : "Couldn't ask";
    return <div className="line progress">{`${how} ${who}${why ? `: ${why}` : "."}`}</div>;
  }
  return (
    <div className="consult-pill" role="status">
      <span className="consult-dot" aria-hidden />
      <span>{`${upper(who)} is on it${why ? `: ${why}` : ""}`}</span>
      <button
        className="link-button"
        disabled={stopping}
        onClick={() => {
          setStopping(true);
          void stopConsult(id);
        }}
      >
        {stopping ? "Stopping…" : "Stop"}
      </button>
    </div>
  );
}

/** What was answered, where the buttons were. */
function Answered({ children }: { children: string }) {
  return (
    <span className="flow-card-answer">
      <Check size={16} aria-hidden="true" /> {children}
    </span>
  );
}

/** A question with set answers: a button answers it, and so does typing in the message box. The card
 * stays, with your answer where the buttons were. */
function QuestionCard({ line }: { line: QuestionLine }) {
  const answer = useStore((s) => s.answer);
  const { closed, picked } = line;
  const unanswered = closed === "Set aside" || closed === "Not answered";
  return (
    <FlowCard
      title={line.title}
      foot={
        closed === undefined ? (
          line.answers.map((a, i) => (
            <button
              key={String(a.value)}
              className={i === 0 ? "primary" : "secondary"}
              disabled={picked !== undefined}
              onClick={() => void answer(a.value, a.label, line.id)}
            >
              {a.label}
            </button>
          ))
        ) : unanswered ? (
          <span className="muted">{closed}</span>
        ) : (
          <Answered>{closed}</Answered>
        )
      }
    >
      {(line.text || line.items.length > 0) && (
        <>
          {line.text && (line.plain ? <div className="plain">{line.text}</div> : <Markdown className="line lead" text={line.text} />)}
          {line.items.length > 0 && <Items items={line.items} />}
        </>
      )}
    </FlowCard>
  );
}

/** The Lead's offer after a job (restart or resume one that didn't finish, or pass something on to your circle): a button sends the command, once. */
/** Ombro changed its own settings: what changed, with a way back for as long as there is one. */
function SettingsLine({ line }: { line: Extract<Line, { kind: "settings" }> }) {
  const send = useStore((s) => s.send);
  // Ombro may still be finishing its reply: the undo waits for it, as any message does.
  const busy = useStore((s) => !!s.current && s.conversations[s.current]?.state !== "idle");
  return (
    <div className="line note done">
      {line.text}{" "}
      {line.undo && (
        <button className="link-button" disabled={busy} onClick={() => void send(line.undo, "Undo")}>
          Undo
        </button>
      )}
      {line.items.length > 0 && <Items items={line.items} />}
    </div>
  );
}

function AgainOffer({ title, text, offers }: { title: string; text: string; offers: JobOffer[] }) {
  const send = useStore((s) => s.send);
  const [chosen, setChosen] = useState("");
  return (
    <FlowCard
      title={title}
      foot={
        chosen ? (
          <Answered>{chosen}</Answered>
        ) : (
          offers.map((o, i) => (
            <button
              key={o.command}
              className={i === 0 ? "primary" : "secondary"}
              onClick={() => {
                setChosen(o.label);
                void send(o.command);
              }}
            >
              {o.label}
            </button>
          ))
        )
      }
    >
      {text && <Markdown className="line lead" text={text} />}
    </FlowCard>
  );
}

/** A job delivered: the Lead's summary of it and the way to its handover in the side panel. Its
 * report is fetched when its end arrives, so it sits in the chat where the job ended. */
function Delivered({ jobId }: { jobId: string }) {
  const api = useStore((s) => s.api);
  const openHandover = useStore((s) => s.openHandover);
  const reloads = useStore((s) => s.reloads);
  const fail = useStore((s) => s.fail);
  const [report, setReport] = useState<Report | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    if (!api) return;
    api
      .get<Report>(`/jobs/${encodeURIComponent(jobId)}/report`)
      .then((r) => {
        setReport(r);
        setProblem("");
        // It's been shown, once the window is: until then the menu bar keeps its alert.
        whenVisible(() => void api.post(`/jobs/${encodeURIComponent(jobId)}/seen`).catch(() => undefined));
      })
      .catch((e: unknown) => {
        // No answer: "Opening the handover…" stays, and it's fetched again once serve is back.
        if (unreachable(e)) fail(e, true);
        else setProblem(e instanceof Error ? e.message : String(e));
      });
  }, [api, jobId, reloads, fail]);
  // The card is taller than the line that held its place: at the end of the chat, keep it in view.
  const box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (report || problem) grew(box.current);
  }, [report, problem]);
  if (problem) return <div ref={box} className="line error">The handover could not be opened: {problem}</div>;
  if (!report) return <div className="line progress">Opening the handover…</div>;
  const summary = report.report ? reportSummary(splitReport(report.report).head) : "";
  const open = () => openHandover(jobId);
  return (
    <div
      ref={box}
      className="delivered-callout"
      role="button"
      tabIndex={0}
      aria-label={`See the handover for ${report.name}`}
      onClick={open}
      onKeyDown={(e: KeyboardEvent) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          open();
        }
      }}
    >
      <ReplyAvatar id={`delivered:${jobId}`} seed={jobId} moving={false} />
      <Markdown className="line lead" text={`${summary || `${report.name} has ended.`} See the handover.`} />
      <ArrowRight className="arrow" size={22} aria-hidden />
    </div>
  );
}

/** Ombro needs you in the browser: the way there, under its words. The page here (Ombro on a
 * server), or its window on this Mac; neither where the app can't reach it (Linux: switch yourself). */
function NeedsYou({ line }: { line: Extract<Line, { kind: "needs" }> }) {
  const remote = useStore((s) => s.remote);
  if (line.done) return <div className="line note done">Done: Ombro has carried on.</div>;
  if (line.live)
    return (
      <div className="line note">
        <button className="primary" onClick={() => useStore.setState({ live: { key: line.live, text: line.text } })}>
          Open the page
        </button>
      </div>
    );
  if (isMac && !remote && line.pid)
    return (
      <div className="line note">
        <button className="primary" onClick={() => void bringForward(line.pid)}>
          Switch to {line.browser || "the browser"}
        </button>
      </div>
    );
  return null;
}

/** Your words as typed, with the little Markdown the input understands: lists from "- " and "1. ",
 * `code`, **bold**, *italic*, and ``` blocks. Nothing else is read as Markdown. */
function YouWords({ text }: { text: string }) {
  const inline = (t: string) =>
    inlineParts(t).map((p, i) =>
      p.kind === "code" ? (
        <code key={i}>{p.text}</code>
      ) : p.kind === "bold" ? (
        <strong key={i}>{p.text}</strong>
      ) : p.kind === "italic" ? (
        <em key={i}>{p.text}</em>
      ) : (
        p.text
      ),
    );
  return (
    <>
      {blocks(text).map((b, i) =>
        b.kind === "code" ? (
          <pre key={i}>
            <code>{b.text}</code>
          </pre>
        ) : b.kind === "ul" ? (
          <ul key={i}>
            {b.items.map((it, j) => (
              <li key={j}>{inline(it)}</li>
            ))}
          </ul>
        ) : b.kind === "ol" ? (
          <ol key={i} start={b.start}>
            {b.items.map((it, j) => (
              <li key={j}>{inline(it)}</li>
            ))}
          </ol>
        ) : (
          <div key={i} className="you-text">
            {inline(b.text)}
          </div>
        ),
      )}
    </>
  );
}

/** Your words, and below them any files sent with them (written "📎 name" when the message was sent),
 * each with the paperclip the input box uses. */
function YouLine({ text }: { text: string }) {
  const cut = text.lastIndexOf("\n\n📎 ");
  const files = text.startsWith("📎 ") ? text : cut >= 0 ? text.slice(cut + 2) : "";
  const words = files === text ? "" : cut >= 0 ? text.slice(0, cut) : text;
  const names = files
    .split("📎 ")
    .map((n) => n.trim())
    .filter(Boolean);
  return (
    <div className="line you">
      <YouWords text={words} />
      {names.length > 0 && (
        <ul className="attached sent" aria-label="Attached files">
          {names.map((n, i) => (
            <li key={i} className="chip">
              <Paperclip size={13} aria-hidden="true" /> {n}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
