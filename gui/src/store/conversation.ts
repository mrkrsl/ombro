// A session's conversation, built from serve's messages. Pure functions, so they can be tested
// against recorded messages without a socket.

import type {
  CoreEvent,
  EditFilesMessage,
  FileView,
  JobOffer,
  Live,
  QuestionMessage,
  ServerMessage,
} from "../api/types";

export type Line =
  // past: from a reopened chat's record, so its avatar shows still, never animating.
  // streamed: it came in live as Ombro wrote it, so it doesn't type itself out again.
  // leadIn: it leads up to the question coming next, whose card takes it in.
  | { key: string; kind: "lead"; text: string; items?: string[]; past?: boolean; streamed?: boolean; leadIn?: boolean }
  | { key: string; kind: "you"; text: string }
  | { key: string; kind: "note"; text: string; items: string[]; level: string; leadIn?: boolean }
  // Ombro changed its own settings: what changed, and the command that puts it back (none once it has).
  | { key: string; kind: "settings"; text: string; items: string[]; undo: string }
  // A question with set answers, as a card; closed once it's answered (or set aside, or stopped).
  | QuestionLine
  | { key: string; kind: "progress"; text: string }
  | { key: string; kind: "error"; text: string }
  | { key: string; kind: "proposal"; files: FileView[]; warnings: string[] }
  | { key: string; kind: "job"; text: string; jobId: string }
  | { key: string; kind: "livereport"; jobId: string }
  | { key: string; kind: "page"; screen: string; args: string; text: string }
  | { key: string; kind: "again"; title: string; text: string; offers: JobOffer[] }
  | { key: string; kind: "idea"; idea: string; title: string; why: string }
  // A crew member the Lead asked, mid-chat: working (with its stop), then what came of it.
  | { key: string; kind: "consult"; id: string; who: string; why: string; status: string }
  // Its answer, credited to it.
  | { key: string; kind: "crew"; who: string; text: string; files: string[] }
  // Ombro needs you in the browser: the way there (the page here, or the browser's window), until it's done.
  | { key: string; kind: "needs"; text: string; browser: string; pid: number; live: string; done: boolean; jobId?: string };

export type Answer = { label: string; value: string | boolean };
export type QuestionLine = {
  key: string;
  kind: "question";
  id: string;
  title: string;
  text: string;
  items: string[];
  plain: boolean; // its text is shown as it is, not as Markdown
  answers: Answer[];
  picked?: string; // the button you chose, until serve says the question has closed
  closed?: string; // your answer, or what became of the question
};

export type Mode = "Chat" | "Brief";
export type SessionState = "working" | "waiting" | "idle" | "ended";

export type Conversation = {
  id: string;
  kind: string;
  lines: Line[];
  seq: number; // the last sequence number applied
  state: SessionState;
  question: QuestionMessage | null;
  editing: EditFilesMessage | null; // drafts to edit by hand, waiting until you say they're saved
  mode: Mode;
  usage: { total: number; max: number | null } | null;
  local: number; // lines added here, not by serve
  now: Live | null; // what Ombro is doing right now, while it works (the reply so far, thinking, a tool)
};

export function newConversation(id: string, kind = "chat", lines: Line[] = []): Conversation {
  return { id, kind, lines, seq: 0, state: "idle", question: null, editing: null, mode: "Chat", usage: null, local: lines.length, now: null };
}

/** A line the window adds itself: what you typed, or the greeting carried over from the home screen. */
export function addLocal(c: Conversation, kind: "you" | "lead", text: string): Conversation {
  const local = c.local + 1;
  return { ...c, local, lines: [...c.lines, { key: `local-${local}`, kind, text }] };
}

/** A handover's two parts: what you read, and the job's details (Ombro's record of how it went). */
export function splitReport(text: string): { head: string; record: string } {
  for (const mark of ["\n---\n# Job details", "\n# Job details", "\n---\n# Ombro's record", "\n# Ombro's record"]) {
    const i = text.indexOf(mark);
    if (i >= 0) return { head: text.slice(0, i).trimEnd(), record: text.slice(i).replace(/^\n---\n/, "\n").trim() };
  }
  return { head: text.trimEnd(), record: "" };
}

/** A handover's Summary: the Lead's short paragraph, what the chat shows when a job is delivered. "" if it has none. */
export function reportSummary(head: string): string {
  const m = /^## Summary[ \t]*\n([\s\S]*?)(?=^## |^# |(?![\s\S]))/m.exec(head);
  if (!m) return "";
  // Ombro's note that it wrote the handover itself stays in the file, not in the chat's summary.
  return m[1].split("\n").filter((l) => !/^_This (report|handover) was written by the harness/.test(l)).join("\n").trim();
}

/** Labels that only say "your turn": the question's prompt isn't shown as a line for them. */
const PLAIN_LABELS = new Set(["You", "answer", ""]);

/** Whether a question's label is worth a line of its own in the conversation. */
export function showsPrompt(q: QuestionMessage): boolean {
  return q.field.kind === "choice" || q.field.kind === "yesno" || !PLAIN_LABELS.has(q.field.label);
}

function eventLines(e: CoreEvent, key: string): Line[] {
  switch (e.type) {
    case "lead":
      return [{ key, kind: "lead", text: e.text }];
    case "past":
      return [e.who === "you" ? { key, kind: "you", text: e.text } : { key, kind: "lead", text: e.text, past: true }];
    case "note":
      if (!e.text && !(e.items ?? []).length) return [];
      // Set-up's own lines are written in the Lead's voice, with what they list beneath (such as
      // every argument of an action it asks you to approve) kept in full.
      if (e.level === "lead")
        return [{ key, kind: "lead", text: e.text, ...((e.items ?? []).length ? { items: e.items } : {}), ...(e.lead_in ? { leadIn: true } : {}) }];
      return [{ key, kind: "note", text: e.text, items: e.items ?? [], level: e.level ?? "info", ...(e.lead_in ? { leadIn: true } : {}) }];
    case "progress":
      return [{ key, kind: "progress", text: e.text }];
    case "error":
      return [{ key, kind: "error", text: e.text }];
    case "proposal":
      return [{ key, kind: "proposal", files: e.files, warnings: e.warnings ?? [] }];
    case "mode":
      return e.text ? [{ key, kind: "note", text: e.text.replace(/^[─\s]+|[─\s]+$/g, ""), items: [], level: "info" }] : [];
    case "job_started":
      return [{ key, kind: "note", text: e.text, items: [], level: "done" }];
    case "job_progress":
      if (e.action === "needs_you")
        return [
          { key, kind: "job", text: e.text, jobId: e.job_id },
          { key: `${key}-needs`, kind: "needs", text: e.note, browser: e.browser ?? "", pid: e.pid ?? 0, live: e.live ?? "", done: false, jobId: e.job_id },
        ];
      return [{ key, kind: "job", text: e.text, jobId: e.job_id }];
    case "needs_you":
      return e.done ? [] : [{ key, kind: "needs", text: e.text, browser: e.browser ?? "", pid: e.pid ?? 0, live: e.live ?? "", done: false }];
    case "job_ended": {
      // Every job ends the same way: the way to its handover, here in the chat; before it, how it
      // went, unless it was simply delivered.
      const waiting = e.waiting ? ` ${e.waiting} ${e.waiting === 1 ? "action waits" : "actions wait"} for your approval.` : "";
      // One that didn't finish: the Lead offers to restart or resume it, with a button for each way.
      const again: Line[] = e.offers?.length
        ? [{ key: `${key}-again`, kind: "again", title: e.again === "resume" ? "Resume this job?" : "Restart this job?", text: e.again_text ?? "", offers: e.offers }]
        : [];
      // Something in it someone in your circle may want to know: offered once, with Tell / Not now.
      const passOn: Line[] = e.pass_on?.length
        ? [{ key: `${key}-pass-on`, kind: "again", title: `${e.pass_on[0].label}?`, text: (e.pass_on_text ?? "").replace(/ Shall I tell [^?]+\?$/, ""), offers: e.pass_on }]
        : [];
      // A next task Ombro suggests, for a job started from a chat: a card (a server from before 0.12.0
      // has no idea to show on one, and offers it in words).
      const next: Line[] = e.idea
        ? [{ key: `${key}-next`, kind: "idea", idea: e.idea.ref, title: e.idea.title, why: e.idea.why }]
        : e.next_offers?.length
        ? [{ key: `${key}-next`, kind: "again", title: "Another task?", text: e.next_text ?? "", offers: e.next_offers }]
        : [];
      const said: Line[] =
        e.status === "completed" && !waiting
          ? []
          : [{ key, kind: "note", text: e.text + waiting, items: [], level: e.status === "completed" ? "done" : "info" }];
      return [
        ...said,
        { key: `${key}-report`, kind: "livereport", jobId: e.job_id },
        ...again,
        ...passOn,
        ...next,
      ];
    }
    case "settings_changed":
      return [{ key, kind: "settings", text: e.text, items: e.items ?? [], undo: e.undo ?? "" }];
    case "open_page":
      return [{ key, kind: "page", screen: e.screen, args: e.args, text: e.text }];
    case "consult_started":
      return [{ key, kind: "consult", id: e.id, who: e.who, why: e.why, status: "running" }];
    default:
      return []; // usage and cleared change the state, not the lines
  }
}

/** Apply one message from serve to the conversation it belongs to. Messages already applied
 * (a replay after reconnecting) are ignored by their sequence number. */
export function apply(c: Conversation, m: ServerMessage): Conversation {
  if (!("session" in m) || m.session !== c.id) return c;
  // The live view isn't numbered: the latest replaces what was there.
  if (m.type === "live") return { ...c, now: m.live ?? null };
  if (m.seq <= c.seq) return c;
  const next: Conversation = { ...c, seq: m.seq };
  const key = `s${m.seq}`;
  switch (m.type) {
    case "event": {
      const e = m.event;
      if (e.type === "cleared") return { ...next, lines: [] };
      if (e.type === "usage") return { ...next, usage: { total: e.total_tokens, max: e.max_tokens ?? null } };
      if (e.type === "mode") next.mode = e.mode === "Brief" ? "Brief" : "Chat";
      if (e.type === "needs_you" && e.done) {
        const lines = c.lines.map((l) =>
          l.kind === "needs" && !l.done && (l.live ? l.live === e.live : l.text === e.text) ? { ...l, done: true } : l,
        );
        return { ...next, lines };
      }
      if (e.type === "job_progress" && (e.action === "user_done" || e.action === "user_away")) {
        const lines = c.lines.map((l) => (l.kind === "needs" && l.jobId === e.job_id ? { ...l, done: true } : l));
        return { ...next, lines: [...lines, ...eventLines(e, key)] };
      }
      if (e.type === "lead" && c.now?.text) {
        // The reply that was streaming in is whole now: it takes the draft's place, as it is.
        return { ...next, now: { ...c.now, text: "" }, lines: [...c.lines, { key, kind: "lead", text: e.text, streamed: true }] };
      }
      if (e.type === "settings_changed" && e.undone) {
        const lines = c.lines.map((l) => (l.kind === "settings" && l.undo === e.undone ? { ...l, undo: "" } : l));
        return { ...next, lines: [...lines, ...eventLines(e, key)] };
      }
      if (e.type === "consult_ended") {
        // The working line says what came of it; the answer joins the conversation where it is now.
        const lines = c.lines.map((l) => (l.kind === "consult" && l.id === e.id ? { ...l, status: e.status } : l));
        const said: Line =
          e.status === "done"
            ? { key, kind: "crew", who: e.who, text: e.text, files: e.files ?? [] }
            : { key, kind: "note", text: e.text, items: [], level: "info" };
        return { ...next, lines: [...lines, said] };
      }
      return { ...next, lines: [...c.lines, ...eventLines(e, key)] };
    }
    case "question": {
      if (quickAnswers(m).length) return { ...next, question: m, lines: withCard(c.lines, m, key) };
      const text = questionText(m);
      const lines = showsPrompt(m) && text ? [...c.lines, { key, kind: "lead" as const, text }] : c.lines;
      return { ...next, question: m, lines };
    }
    case "edit_files":
      return { ...next, editing: m };
    case "question_closed":
      return {
        ...next,
        question: c.question && c.question.id === m.id ? null : c.question,
        editing: c.editing && c.editing.id === m.id ? null : c.editing,
        lines: c.lines.map((l) =>
          l.kind === "question" && l.id === m.id ? { ...l, picked: undefined, closed: outcome(l, m.answer, m.aside) } : l,
        ),
      };
    case "session":
      // A question that never came (you stopped first): what led up to it is a line like any other.
      if (m.state === "idle" && c.lines.some(leadsIn)) next.lines = c.lines.map((l) => (leadsIn(l) ? { ...l, leadIn: false } : l));
      return { ...next, state: m.state, kind: m.kind || c.kind, now: m.state === "working" ? c.now : null };
    default:
      return next;
  }
}

/** A line held back for the card of the question it leads up to. */
export const leadsIn = (l: Line) => (l.kind === "lead" || l.kind === "note") && !!l.leadIn;

/** The lines with a question's card at the end. What led up to it moves onto the card: its words,
 * unless the question brings its own, and always what it lists (what exactly you'd be approving). */
function withCard(lines: Line[], q: QuestionMessage, key: string): Line[] {
  const f = q.field;
  const said = lines.find(leadsIn);
  const before = said && (said.kind === "lead" || said.kind === "note") ? said : undefined;
  const title = f.title || f.label;
  const card: QuestionLine = {
    key,
    kind: "question",
    id: q.id,
    title: title || "Which would you like?",
    text: f.about || before?.text || "",
    items: before?.items ?? [],
    plain: !f.about && before?.kind === "note",
    answers: quickAnswers(q),
  };
  return [...lines.filter((l) => l !== before), card];
}

/** What a card says once its question has closed: your answer, or that there wasn't one. */
function outcome(l: QuestionLine, answer: string | boolean | null | undefined, aside?: boolean): string {
  if (aside) return "Set aside";
  if (answer === null || answer === undefined) return l.picked ?? "Not answered"; // (a server before 0.12.0 doesn't say)
  return l.answers.find((a) => a.value === answer)?.label ?? String(answer);
}

/** A question's card with the button you chose, or none again if it didn't reach serve. */
export function pick(c: Conversation, id: string, picked: string | undefined): Conversation {
  return { ...c, lines: c.lines.map((l) => (l.kind === "question" && l.id === id && l.closed === undefined ? { ...l, picked } : l)) };
}

/** A question without a card, as the Lead asks it. */
export function questionText(q: QuestionMessage): string {
  return q.field.label || q.prompt;
}

/** The answers on a question's card: a choice's options, or yes and no. None for a question that has
 * no card (open-ended, a secret, or more options than buttons suit). */
export function quickAnswers(q: QuestionMessage | null): Answer[] {
  if (!q) return [];
  const f = q.field;
  if (f.kind === "yesno") {
    const out: Answer[] = [
      { label: "Yes", value: true },
      { label: "No", value: false },
    ];
    if (f.other) out.push({ label: capitalise(f.other), value: f.other });
    return out;
  }
  if (f.kind === "choice" && (f.options ?? []).length <= 6) {
    // A numbered option is a name (a model, say), shown as it is; the others are words for a button.
    return (f.options ?? []).map((o) => ({ label: /^\d+$/.test(o.key) ? o.label : capitalise(o.label), value: o.key }));
  }
  return [];
}

/** A choice with too many options for buttons (the providers, an endpoint's models): shown as a
 * list to pick from, above the input. The number can be typed too. */
export function listAnswers(q: QuestionMessage | null): { label: string; value: string }[] {
  if (!q || q.field.kind !== "choice") return [];
  const options = q.field.options ?? [];
  return options.length > 6 ? options.map((o) => ({ label: o.label, value: o.key })) : [];
}

function capitalise(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** What the chat's usage looks like in the inspector. */
export function usageText(u: Conversation["usage"]): string {
  if (!u) return "";
  if (!u.max) return `Usage: ${u.total.toLocaleString()} tokens`;
  return `Usage: ${Math.floor((u.total * 100) / u.max)}%`;
}

/** The home screen's greeting, as the terminal says it. */
export function greeting(name: string, now = new Date()): string {
  const h = now.getHours();
  const part = h < 12 ? "morning" : h < 18 ? "afternoon" : "evening";
  return `Good ${part}${name ? " " + name : ""}. What would you like to get done today?`;
}

/** How Ombro works, in the Lead's words: the first chat says it (set-up says it too). */
export const HOW_IT_WORKS =
  "Most of what I do happens while you're away: you brief me, the crew works in the background, and I report " +
  "back. Quick things I do here in the chat, or ask one of the crew while we talk. Tell me what you want " +
  "done, and when it's bigger work I'll offer to brief it.";

/** The opening line, with how Ombro works on the very first chat. */
export function opening(name: string, first: boolean, now = new Date()): string {
  return first ? `${greeting(name, now)}\n\n${HOW_IT_WORKS}` : greeting(name, now);
}
