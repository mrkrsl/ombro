// The conversation, built from messages as serve sends them (recorded from a real session).
import { describe, expect, it } from "vitest";
import type { QuestionMessage, ServerMessage } from "../api/types";
import { addLocal, apply, greeting, HOW_IT_WORKS, newConversation, opening, quickAnswers, reportSummary, usageText } from "./conversation";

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
    expect(c.lines.at(-1)).toMatchObject({ kind: "lead", text: "Start it now?" });
    expect(quickAnswers(c.question).map((a) => a.label)).toEqual(["Yes", "No"]);
    const closed = apply(c, { type: "question_closed", session: S, seq: 5, id: "q1" });
    expect(closed.question).toBeNull();
  });

  it("waits for files edited by hand until the question closes", () => {
    const c = run([{ type: "edit_files", session: S, seq: 1, id: "e1", paths: ["/tmp/invented.md"] } as ServerMessage]);
    expect(c.editing?.paths).toEqual(["/tmp/invented.md"]);
    expect(apply(c, { type: "question_closed", session: S, seq: 2, id: "e1" }).editing).toBeNull();
  });

  it("asks a choice with no label of its own by its buttons alone", () => {
    const choice: QuestionMessage = { ...yesNo, field: { ...yesNo.field, kind: "choice", label: "",
      options: [{ key: "a", label: "accept", aliases: [] }, { key: "q", label: "quit", aliases: [] }] } };
    const c = run([choice]);
    expect(c.lines).toEqual([]);
    expect(quickAnswers(c.question)).toEqual([{ label: "accept", value: "a" }, { label: "quit", value: "q" }]);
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
    expect(c.lines[2]).toMatchObject({ text: "It hit its token limit (2M) before it finished." });
  });

  it("offers to pass on what a job found to someone in your circle, after its report", () => {
    const c = run([ev(1, { type: "job_ended", job_id: "x", name: "X", status: "completed", text: "Done.", brief: "",
      limit_hit: null, files: [], waiting: 0,
      pass_on_text: "Bob Smith may want to know this: “The round closes on the 12th.” Shall I tell Bob?",
      pass_on: [{ label: "Tell Bob", command: "/pass-on x" }, { label: "Not now", command: "/pass-on x no" }] })]);
    expect(c.lines.map((l) => l.kind)).toEqual(["livereport", "again"]);
    expect(c.lines[1]).toMatchObject({ offers: [{ label: "Tell Bob" }, { label: "Not now" }] });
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
