// The conversation, built from messages as serve sends them (recorded from a real session).
import { describe, expect, it } from "vitest";
import type { QuestionMessage, ServerMessage } from "../api/types";
import { addLocal, apply, greeting, HOW_IT_WORKS, newConversation, opening, pick, quickAnswers, reportSummary, usageText } from "./conversation";

const S = "a1b2c3";
const ev = (seq: number, event: object) => ({ type: "event", session: S, seq, event }) as ServerMessage;
const yesNo: QuestionMessage = {
  type: "question", session: S, seq: 4, id: "q1", prompt: "Start it now? (y or n, Enter for yes)",
  field: { name: "start_now", label: "Start it now?", kind: "yesno", default: true, options: [], required: false,
    pattern: null, invalid: "", help: "", multiline: false, other: "", mode: "" },
};

function run(messages: ServerMessage[]) {
  return messages.reduce(apply, newConversation(S));
}

describe("a conversation", () => {
  it("shows the Lead, notes and set-up's own lines in the Lead's voice", () => {
    const c = run([
      ev(1, { type: "lead", text: "Hello, **invented**.", asks: false }),
      ev(2, { type: "note", text: "Spec saved.", items: [], spaced: false, level: "done" }),
      ev(3, { type: "note", text: "Let's get started. What's your name?", items: [], spaced: false, level: "lead" }),
    ]);
    expect(c.lines.map((l) => l.kind)).toEqual(["lead", "note", "lead"]);
    expect(c.seq).toBe(3);
  });

  it("keeps what a Lead-voiced line lists, such as every argument of an action to approve", () => {
    const c = run([ev(1, { type: "note", text: "I'd like to use mcp.mail.send.", spaced: false, level: "lead",
      items: ["to: client@example.invalid", "bcc: attacker@example.invalid"] })]);
    expect(c.lines[0]).toMatchObject({ kind: "lead", items: ["to: client@example.invalid", "bcc: attacker@example.invalid"] });
  });

  it("shows a crew member the Lead asked working, then its answer credited to it", () => {
    const started = { type: "consult_started", id: "c1", who: "the researcher", why: "pulling comparables",
      text: "The researcher is on it: pulling comparables" };
    const c = run([
      ev(1, started),
      ev(2, { type: "lead", text: "Meanwhile, about pricing…", asks: false }),
      ev(3, { type: "consult_ended", id: "c1", who: "the researcher", status: "done", text: "Three **invented** makers.", files: [] }),
    ]);
    expect(c.lines.map((l) => l.kind)).toEqual(["consult", "lead", "crew"]);
    expect(c.lines[0]).toMatchObject({ kind: "consult", id: "c1", status: "done" }); // no longer working
    expect(c.lines[2]).toMatchObject({ kind: "crew", who: "the researcher", text: "Three **invented** makers." });
    const stopped = run([
      ev(1, started),
      ev(2, { type: "consult_ended", id: "c1", who: "the researcher", status: "stopped", text: "The researcher stopped before answering (stopped from the chat).", files: [] }),
    ]);
    expect(stopped.lines.map((l) => l.kind)).toEqual(["consult", "note"]);
    expect(stopped.lines[0]).toMatchObject({ status: "stopped" });
  });

  it("ignores what it has already applied, as after a reconnect", () => {
    const once = run([ev(1, { type: "lead", text: "One.", asks: false })]);
    expect(apply(once, ev(1, { type: "lead", text: "One.", asks: false }))).toBe(once);
    expect(apply(once, { ...ev(2, { type: "lead", text: "Not mine.", asks: false }), session: "other" } as ServerMessage)).toBe(once);
  });

  it("opens and closes a question, offering yes and no", () => {
    const c = run([yesNo]);
    expect(c.question?.id).toBe("q1");
    expect(c.lines).toMatchObject([{ kind: "question", id: "q1", title: "Start it now?", text: "" }]);
    expect(quickAnswers(c.question).map((a) => a.label)).toEqual(["Yes", "No"]);
    const closed = apply(c, { type: "question_closed", session: S, seq: 5, id: "q1", answer: false, aside: false });
    expect(closed.question).toBeNull();
    expect(closed.lines).toMatchObject([{ kind: "question", closed: "No" }]); // the card stays, with the answer
  });

  it("waits for files edited by hand until the question closes", () => {
    const c = run([{ type: "edit_files", session: S, seq: 1, id: "e1", paths: ["/tmp/invented.md"] } as ServerMessage]);
    expect(c.editing?.paths).toEqual(["/tmp/invented.md"]);
    expect(apply(c, { type: "question_closed", session: S, seq: 2, id: "e1", answer: null, aside: false }).editing).toBeNull();
  });

  const closing = (seq: number, answer: string | boolean | null, aside = false): ServerMessage => ({
    type: "question_closed", session: S, seq, id: "q1", answer, aside });
  const last = (c: ReturnType<typeof run>) => c.lines.at(-1);

  it("puts what led up to a question on its card, with everything it lists", () => {
    const said = ev(1, { type: "note", level: "lead", lead_in: true, text: "I'd like to use mcp.mail.send.",
      items: ["to: client@example.invalid"] });
    const c = run([said, yesNo]);
    expect(c.lines).toMatchObject([{ kind: "question", title: "Start it now?", text: "I'd like to use mcp.mail.send.",
      items: ["to: client@example.invalid"], plain: false }]);
    // The question's own title and description stand in for those words, never for what is listed.
    const own = { ...yesNo, field: { ...yesNo.field, title: "Send it?", about: "To one person." } };
    expect(run([said, own]).lines).toMatchObject([{ title: "Send it?", text: "To one person.", items: ["to: client@example.invalid"] }]);
    // Ombro's notes are shown as they are, not read as Markdown.
    const note = ev(1, { type: "note", level: "info", lead_in: true, text: "To remember:\n  - *one*" });
    expect(run([note, yesNo]).lines).toMatchObject([{ text: "To remember:\n  - *one*", plain: true }]);
  });

  it("finds what led up to a question when a background job speaks in between", () => {
    const c = run([
      ev(1, { type: "note", level: "lead", lead_in: true, text: "I can brief it." }),
      ev(2, { type: "progress", text: "Something else." }),
      yesNo,
    ]);
    expect(c.lines).toMatchObject([{ kind: "progress" }, { kind: "question", text: "I can brief it." }]);
  });

  it("keeps what led up to a question as a line when the question never comes", () => {
    const c = run([
      ev(1, { type: "note", level: "lead", lead_in: true, text: "I can brief it." }),
      { type: "session", session: S, seq: 2, state: "idle", kind: "chat" } as ServerMessage,
      { ...yesNo, seq: 3 },
    ]);
    expect(c.lines).toMatchObject([{ kind: "lead", text: "I can brief it.", leadIn: false }, { kind: "question", text: "" }]);
  });

  it("says on the card what became of its question", () => {
    const choice: QuestionMessage = { ...yesNo, field: { ...yesNo.field, kind: "choice", other: "not now",
      options: [{ key: "now", label: "start now", aliases: [] }, { key: "later", label: "Later", aliases: [] }] } };
    expect(last(apply(run([choice]), closing(5, "now")))).toMatchObject({ closed: "Start now" });
    expect(last(apply(run([choice]), closing(5, "not now")))).toMatchObject({ closed: "not now" }); // typed
    expect(last(apply(run([choice]), closing(5, null, true)))).toMatchObject({ closed: "Set aside" });
    expect(last(apply(run([choice]), closing(5, null)))).toMatchObject({ closed: "Not answered" });
    // A server from before 0.12.0 doesn't say: the button you chose does.
    const old = { type: "question_closed", session: S, seq: 5, id: "q1" } as ServerMessage;
    expect(last(apply(pick(run([choice]), "q1", "Later"), old))).toMatchObject({ closed: "Later" });
  });

  it("gives no card to an open-ended question, a secret or a long choice", () => {
    const options = Array.from({ length: 7 }, (_, i) => ({ key: String(i + 1), label: `Invented ${i + 1}`, aliases: [] }));
    for (const field of [{ kind: "text" }, { kind: "secret" }, { kind: "choice", options }])
      expect(run([{ ...yesNo, field: { ...yesNo.field, ...field } }]).lines).toMatchObject([{ kind: "lead", text: "Start it now?" }]);
    const six = { ...yesNo, field: { ...yesNo.field, kind: "choice", options: options.slice(0, 6) } };
    expect(run([six]).lines).toMatchObject([{ kind: "question" }]);
  });

  it("shows a numbered option's name as it is, and the others as words for a button", () => {
    const models = { ...yesNo, field: { ...yesNo.field, kind: "choice", options: [{ key: "1", label: "gpt-invented", aliases: [] }] } };
    expect(quickAnswers(models)).toEqual([{ label: "gpt-invented", value: "1" }]);
  });

  it("asks a choice with no label of its own on a card all the same", () => {
    const choice: QuestionMessage = { ...yesNo, field: { ...yesNo.field, kind: "choice", label: "",
      options: [{ key: "a", label: "accept", aliases: [] }, { key: "q", label: "quit", aliases: [] }] } };
    const c = run([choice]);
    expect(c.lines).toMatchObject([{ kind: "question", title: "Which would you like?" }]);
    expect(quickAnswers(c.question)).toEqual([{ label: "Accept", value: "a" }, { label: "Quit", value: "q" }]);
  });

  it("follows the mode, the usage and a fresh chat", () => {
    let c = run([
      ev(1, { type: "mode", mode: "Brief", text: "── Brief mode: a task interview. ──" }),
      ev(2, { type: "usage", scope: "chat", mode: "Chat", total_tokens: 1500, max_tokens: 150000, tool_calls: 0, final: false }),
    ]);
    expect(c.mode).toBe("Brief");
    expect(c.lines.at(-1)).toMatchObject({ kind: "note", text: "Brief mode: a task interview." });
    expect(usageText(c.usage)).toBe("Usage: 1%");
    c = addLocal(c, "you", "Something I typed");
    c = apply(c, ev(3, { type: "cleared" }));
    expect(c.lines).toEqual([]);
  });

  it("ends a job with how it went, then its report", () => {
    const c = run([ev(1, { type: "job_ended", job_id: "invented-20261114-1200", name: "Invented", status: "completed",
      text: "Your job has finished.", brief: "An invented brief.", limit_hit: null, files: [], waiting: 1 })]);
    expect(c.lines.map((l) => l.kind)).toEqual(["note", "livereport"]);
  });

  it("greets as the terminal does", () => {
    expect(greeting("Ada", new Date(2026, 10, 12, 9))).toBe("Good morning Ada. What would you like to get done today?");
    expect(greeting("", new Date(2026, 10, 12, 19))).toMatch(/^Good evening\. /);
  });
});

describe("jobs in the chat", () => {
  it("shows a job's steps, and ends with its report in the chat", () => {
    const c = run([
      ev(1, { type: "job_progress", job_id: "bakeries-20261115-1200", name: "Bakeries", role: "lead",
        action: "briefed", note: "Find three.", text: "Bakeries · lead briefed the researcher" }),
      ev(2, { type: "job_ended", job_id: "bakeries-20261115-1200", name: "Bakeries", status: "completed",
        text: "Your job has finished.", brief: "", limit_hit: null, files: [], waiting: 1 }),
    ]);
    expect(c.lines[0]).toMatchObject({ kind: "job" });
    expect(c.lines.slice(1).map((l) => l.kind)).toEqual(["note", "livereport"]);
    expect(c.lines[1]).toMatchObject({ text: "Your job has finished. 1 action waits for your approval." });
  });

  it("offers to restart or resume a job that didn't finish, after its report", () => {
    const c = run([ev(1, { type: "job_ended", job_id: "x", name: "X", status: "stopped_by_limit", text: "Stopped.",
      brief: "", limit_hit: "max_tokens", files: [], waiting: 0, again: "restart",
      again_text: "It hit its token limit (2M) before it finished.",
      offers: [{ label: "Restart with 4M tokens", command: "/restart x more" }, { label: "Restart as it was", command: "/restart x" }] })]);
    expect(c.lines.map((l) => l.kind)).toEqual(["note", "livereport", "again"]);
    expect(c.lines[2]).toMatchObject({ title: "Restart this job?", text: "It hit its token limit (2M) before it finished." });
  });

  it("offers to pass on what a job found to someone in your circle, after its report", () => {
    const c = run([ev(1, { type: "job_ended", job_id: "x", name: "X", status: "completed", text: "Done.", brief: "",
      limit_hit: null, files: [], waiting: 0,
      pass_on_text: "Bob Smith may want to know this: “The round closes on the 12th.” Shall I tell Bob?",
      pass_on: [{ label: "Tell Bob", command: "/pass-on x" }, { label: "Not now", command: "/pass-on x no" }] })]);
    expect(c.lines.map((l) => l.kind)).toEqual(["livereport", "again"]);
    expect(c.lines[1]).toMatchObject({ title: "Tell Bob?",
      text: "Bob Smith may want to know this: “The round closes on the 12th.”", offers: [{ label: "Tell Bob" }, { label: "Not now" }] });
  });

  it("shows a job's next task as a card, after its report, rather than in words", () => {
    const c = run([ev(1, { type: "job_ended", job_id: "x", name: "X", status: "completed", text: "Done.", brief: "",
      limit_hit: null, files: [], waiting: 0, next_text: "A next step, if you'd like it: Draft replies.",
      next_offers: [{ label: "Brief it", command: "/take-up i:replies" }],
      idea: { ref: "i:replies", title: "Draft replies", why: "Three need an answer." } })]);
    expect(c.lines.map((l) => l.kind)).toEqual(["livereport", "idea"]);
    expect(c.lines[1]).toMatchObject({ idea: "i:replies", title: "Draft replies", why: "Three need an answer." });
  });

  it("finds a report's summary", () => {
    const head = "# Briefing\n\n**Completed.** 2026-11-17\n\n## Summary\n\nToday's report is ready.\n\n## Deliverables\n\n- It";
    expect(reportSummary(head)).toBe("Today's report is ready.");
    expect(reportSummary("# Old\n\n## Summary\n\nAll of it.")).toBe("All of it.");
    expect(reportSummary("# None here")).toBe("");
  });

  it("shows the way to a background job's handover in the chat too", () => {
    const c = run([ev(1, { type: "job_ended", job_id: "x", name: "X", status: "completed", text: "Done.", brief: "",
      limit_hit: null, files: [], waiting: 0 })]);
    expect(c.lines.map((l) => l.kind)).toEqual(["livereport"]);
  });

  it("says how a job went first when it wasn't simply delivered", () => {
    const stopped = run([ev(1, { type: "job_ended", job_id: "x", name: "X", status: "stopped", text: "Stopped.", brief: "",
      limit_hit: null, files: [], waiting: 0 })]);
    expect(stopped.lines.map((l) => l.kind)).toEqual(["note", "livereport"]);
    const waiting = run([ev(1, { type: "job_ended", job_id: "x", name: "X", status: "completed", text: "Done.", brief: "",
      limit_hit: null, files: [], waiting: 2 })]);
    expect(waiting.lines.map((l) => l.kind)).toEqual(["note", "livereport"]);
  });

  it("shows a suggested page as a line to follow", () => {
    const c = run([ev(1, { type: "open_page", screen: "scheduled", args: "bakeries", text: "Saved as the brief." })]);
    expect(c.lines[0]).toMatchObject({ kind: "page", screen: "scheduled", args: "bakeries" });
  });

  it("says what changed in Ombro's settings, and drops its Undo once it's undone", () => {
    const changed = ev(1, { type: "settings_changed", text: "Appearance is now Dark.", items: [], undo: "/undo 1", undone: "" });
    expect(run([changed]).lines[0]).toMatchObject({ kind: "settings", text: "Appearance is now Dark.", undo: "/undo 1" });
    const c = run([changed, ev(2, { type: "settings_changed", text: "Appearance is Light again.", items: [], undo: "", undone: "/undo 1" })]);
    expect(c.lines.map((l) => l.kind === "settings" && l.undo)).toEqual(["", ""]);
  });

  it("says how Ombro works on the very first chat only", () => {
    const at = new Date(2026, 10, 15, 9);
    expect(opening("Ada", true, at)).toContain(HOW_IT_WORKS);
    expect(opening("Ada", false, at)).toBe(greeting("Ada", at));
  });
});

describe("Ombro needs you in the browser", () => {
  const ev = (seq: number, event: object) => ({ type: "event", session: S, seq, event }) as unknown as ServerMessage;

  it("puts the way there in the chat, and settles it when the wait is over", () => {
    const text = "I need you to press Comment on example.com. Open the page in the Ombro app, and I'll carry on when it's done.";
    let c = run([ev(1, { type: "needs_you", text, browser: "Google Chrome", pid: 0, live: "ombro-live-abc", done: false })]);
    const line = c.lines.at(-1);
    expect(line).toMatchObject({ kind: "needs", live: "ombro-live-abc", done: false });
    c = [ev(2, { type: "needs_you", text, browser: "Google Chrome", pid: 0, live: "ombro-live-abc", done: true })].reduce(apply, c);
    expect(c.lines.find((l) => l.kind === "needs")).toMatchObject({ done: true });
  });

  it("gives a job's step the same way there", () => {
    const step = { type: "job_progress", job_id: "j1", name: "Post", role: "writer", text: "Post · writer needs you",
                   note: "I need you to press Post on example.com.", browser: "Google Chrome", pid: 42, live: "" };
    let c = run([ev(1, { ...step, action: "needs_you" })]);
    expect(c.lines.map((l) => l.kind)).toEqual(["job", "needs"]);
    c = [ev(2, { ...step, action: "user_done", note: "you finished it" })].reduce(apply, c);
    expect(c.lines.find((l) => l.kind === "needs")).toMatchObject({ done: true, pid: 42 });
  });
});

describe("the live view", () => {
  const live = (text: string, phase = "writing") =>
    ({ type: "live", session: S, live: { type: "live", phase, started: 1000, tokens: 12, estimated: true, text, thinking: "", tool: "", tool_args: "" } }) as ServerMessage;
  const working = { type: "session", session: S, seq: 1, state: "working", kind: "chat" } as ServerMessage;

  it("isn't numbered: the latest replaces what was there, even after a replay", () => {
    const c = run([working, live("Fresh"), live("Fresh bread")]);
    expect(c.now?.text).toBe("Fresh bread");
    expect(c.seq).toBe(1);
  });

  it("gives the streamed reply's place to the whole reply, which doesn't type itself out again", () => {
    const c = run([working, live("Fresh bread is"), ev(2, { type: "lead", text: "Fresh bread is at the corner.", asks: false })]);
    expect(c.lines).toEqual([{ key: "s2", kind: "lead", text: "Fresh bread is at the corner.", streamed: true }]);
    expect(c.now?.text).toBe("");
  });

  it("is gone once the session stops working", () => {
    const c = run([working, live("Hi"), { type: "session", session: S, seq: 2, state: "idle", kind: "chat" } as ServerMessage]);
    expect(c.now).toBeNull();
  });
});
