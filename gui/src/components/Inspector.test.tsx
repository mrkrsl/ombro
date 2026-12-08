// The side panel follows the chat on screen, never a job from somewhere else: chatting, then
// working (the background work, newest first), then delivered (the handover and deliverables).
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import type { JobRow, Report } from "../api/types";
import { newConversation } from "../store/conversation";
import { useStore } from "../store/store";
import { chatJobs, endedAt, Inspector, jobState, panelJob } from "./Inspector";
import { fileKind, handoverSections, RedTeamSection } from "./Handover";

const job: JobRow = { active: true, brief: "Invented", chat: null, created_at: null, crews: ["default"], finished_at: null,
  job_id: "invented-teapots-20261117-1200", limit_hit: null, name: "Invented teapots",
  path: "/invented/jobs/invented-teapots-20261117-1200", seen_at: null, has_report: false, source: "spec", started_at: null,
  status: "running", total_tokens: 10, waiting: 0, cleared_at: null };

const chat = { name: "teapots-20261117-1200", title: "Teapots", path: "", updated_at: "", when: "", id: "c1",
  jobs: [job.job_id], pinned: false };

const HANDOVER = [
  "# Invented teapots", "", "**Completed.** 2026-11-17", "", "## Summary", "", "Two teapot lists are ready.", "",
  "## Deliverables", "", "- teapots.md: /x/teapots.md", "", "## What was done", "", "The researcher counted teapots.", "",
  "---", "", "# Job details", "", "What follows is Ombro's own record.",
].join("\n");

const report = (j: JobRow): Report => ({
  ...j, deliverables: [
    { name: "teapots.md", path: "/x/teapots.md", url: "file:///x/teapots.md", exists: true, kind: "deliverable", role: "r",
      text: "# Teapots\n\nThere are three." },
    { name: "teapots.csv", path: "/x/teapots.csv", url: "file:///x/teapots.csv", exists: true, kind: "deliverable", role: "r" },
  ], report: HANDOVER, report_path: "/x/report.md", workspace: "/x",
});

const status = () => document.querySelector(".status-area")?.textContent ?? "";

describe("the side panel", () => {
  beforeEach(() =>
    useStore.setState({ api: null, screen: "chat", jobs: [job], chats: [], summary: null, approvals: [], schedules: [],
      feed: [], titles: {}, chatOn: null, current: "s1", panelJob: null, prefs: { name: "Ada" } as never,
      conversations: { s1: newConversation("s1", "chat") } }),
  );

  it("doesn't show a running job from no chat on a new chat", () => {
    render(<Inspector />);
    expect(screen.queryByText("Working")).toBeNull();
    expect(status()).toContain("Status: Chatting with Ada.");
  });

  it("shows the job a chat started, with the newest work first", () => {
    useStore.setState({ chatOn: chat.name, chats: [chat], feed: [
      { key: 1, jobId: job.job_id, name: job.name, line: "first step", status: "running", at: 0 },
      { key: 2, jobId: job.job_id, name: job.name, line: "second step", status: "running", at: 0 },
    ] });
    render(<Inspector />);
    expect(screen.getByText("Working")).toBeTruthy();
    expect(status()).toContain("Status: Job in progress.");
    const lines = screen.getAllByText(/step$/).map((p) => p.textContent);
    expect(lines[0]).toContain("second step");
  });

  it("shows the handover and deliverables once the job is delivered", async () => {
    const done = { ...job, active: false, status: "completed", finished_at: "2026-11-26T09:14:00" };
    const api = { get: async (path: string) => (path.endsWith("/report") ? report(done) : { ...done, limits: {} }), post: async () => ({}) };
    useStore.setState({ api: api as never, jobs: [done], chatOn: chat.name, chats: [chat], titles: { s1: "Teapots" } });
    render(<Inspector />);
    expect(screen.getByText(`Delivered ${endedAt(done.finished_at)}`)).toBeTruthy();
    expect(status()).toContain("Status: Handover.");
    await waitFor(() => expect(screen.getByText("Two teapot lists are ready.")).toBeTruthy());
    expect(screen.getByText("What was done")).toBeTruthy();
    expect(screen.getByText("There are three.")).toBeTruthy();
    expect(screen.getByText("CSV file")).toBeTruthy();
    expect(screen.queryByText(/Updates in main chat/)).toBeNull();
  });
  it("lists a chat's jobs under its title once it has more than one, and shows the one picked", async () => {
    const first = { ...job, active: false, status: "completed", job_id: "teapot-lists-20261117-1200", name: "Teapot lists",
      created_at: "2026-11-17T12:00:00", finished_at: "2026-11-17T12:25:00" };
    const second = { ...job, active: false, status: "completed", job_id: "teapot-prices-20261117-1300", name: "Teapot prices",
      created_at: "2026-11-17T13:00:00", finished_at: "2026-11-17T13:40:00" };
    const two = { ...chat, jobs: [first.job_id, second.job_id] };
    const api = { get: async (path: string) => {
      const j = path.includes(first.job_id) ? first : second;
      return path.endsWith("/report") ? report(j) : { ...j, limits: {} };
    }, post: async () => ({}) };
    useStore.setState({ api: api as never, jobs: [second, first], chatOn: two.name, chats: [two], titles: { s1: "Teapots" } });
    render(<Inspector />);
    // The latest shows, its handover headed by the job's name, not the chat's.
    await waitFor(() => expect(screen.getByRole("heading", { name: "Teapot prices" })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: `Delivered ${endedAt(second.finished_at)} (2 of 2)` }));
    const options = screen.getAllByRole("option");
    expect(options.map((o) => o.querySelector(".job-menu-name")?.textContent)).toEqual(["Teapot lists", "Teapot prices"]);
    await waitFor(() => expect(options[0].textContent).toContain("2 files"));
    fireEvent.click(options[0]);
    expect(screen.queryByRole("listbox")).toBeNull();
    await waitFor(() => expect(screen.getByRole("heading", { name: "Teapot lists" })).toBeTruthy());
    expect(screen.getByRole("button", { name: /\(1 of 2\)$/ })).toBeTruthy();
  });

  it("keeps the title plain with one job", async () => {
    const done = { ...job, active: false, status: "completed", finished_at: "2026-11-26T09:14:00" };
    const api = { get: async (path: string) => (path.endsWith("/report") ? report(done) : { ...done, limits: {} }), post: async () => ({}) };
    useStore.setState({ api: api as never, jobs: [done], chatOn: chat.name, chats: [chat], titles: { s1: "Teapots" } });
    render(<Inspector />);
    expect(screen.queryByRole("button", { name: /^Delivered/ })).toBeNull();
    await waitFor(() => expect(document.querySelector(".handover-title")?.textContent).toBe("Teapots"));
  });
});

describe("the job menu's rows", () => {
  it("puts a chat's jobs in the order it started them", () => {
    const a = { ...job, job_id: "a", created_at: "2026-11-17T13:00:00" };
    const b = { ...job, job_id: "b", created_at: "2026-11-17T12:00:00" };
    expect(chatJobs([a, b, { ...job, job_id: "c" }], ["a", "b"]).map((j) => j.job_id)).toEqual(["b", "a"]);
  });

  it("says how each job stands", () => {
    expect(jobState(job)).toBe("Working…");
    const done = { ...job, active: false, status: "completed", finished_at: "2026-11-17T12:25:00" };
    expect(jobState(done, 3)).toBe("Delivered 12:25, 17 Nov · 3 files");
    expect(jobState(done, 1)).toBe("Delivered 12:25, 17 Nov · 1 file");
    expect(jobState({ ...done, status: "stopped" })).toBe("Stopped 12:25, 17 Nov");
  });
});

describe("the handover's parts", () => {
  it("keeps the Lead's sections only, in order", () => {
    expect(handoverSections(HANDOVER).map((s) => s.title)).toEqual(["Summary", "What was done"]);
  });

  it("shows the result a job gave when it saved no file", () => {
    const withIt = HANDOVER.replace("## Deliverables", "## The result\n\nEMAIL DIGEST\n\n## Deliverables");
    expect(handoverSections(withIt).map((s) => s.title)).toEqual(["Summary", "What was done", "The result"]);
  });

  it("shows the red team as a card: its line, every point, and its note with the way to Settings", () => {
    const text = [
      "The Red team checked the outcome and caught 2 things; fixed before delivery.", "",
      "- **Serious:** The invented prices are last year's.", "- Two invented leads look like competitors.", "",
      "_The Red team tries to find what's wrong with a brief or a result before you rely on it._",
    ].join("\n");
    const withIt = HANDOVER.replace("## Deliverables", `## Red team\n\n${text}\n\n## Deliverables`);
    expect(handoverSections(withIt).map((s) => s.title)).toEqual(["Summary", "What was done", "Red team"]);
    const { container } = render(<RedTeamSection text={text} />);
    const card = screen.getByRole("article", { name: "Red team" });
    expect(card).toHaveClass("deliverable");
    expect(card).toHaveTextContent("fixed before delivery");
    expect(card).toHaveTextContent("last year's"); // in view, not folded away
    expect(container.querySelector("details")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Settings › Crews" }));
    expect(useStore.getState().screen).toBe("settings");
    expect(useStore.getState().settingsPage).toBe("crews");
  });

  it("names a file's kind", () => {
    expect(fileKind("/x/a.csv")).toBe("CSV file");
    expect(fileKind("/x/a.weird")).toBe("WEIRD file");
  });

  it("follows a job the chat starts after a handover was picked", () => {
    const old = { ...job, job_id: "a", active: false, status: "completed", created_at: "2026-11-01" };
    const now = { ...job, job_id: "b", created_at: "2026-11-02" };
    const picked = Date.parse("2026-11-01T12:00:00Z");
    expect(panelJob([old, now], ["a", "b"], "a", picked)?.job_id).toBe("b");
    expect(panelJob([old, { ...now, active: false, status: "completed" }], ["a", "b"], "a", picked)?.job_id).toBe("a");
    expect(panelJob([old, now], ["a"], null)?.job_id).toBe("a");
    expect(panelJob([old, now], ["a", "b"], null)?.job_id).toBe("b");
  });

  it("shows a delivered job's handover while another job of the chat runs on", () => {
    // Two jobs briefed in one chat: the second briefed is delivered first.
    const first = { ...job, job_id: "a", created_at: "2026-11-28T10:00:00Z" };
    const second = { ...job, job_id: "b", active: false, status: "completed", created_at: "2026-11-28T10:05:00Z" };
    const delivered = Date.parse("2026-11-28T10:30:00Z");
    expect(panelJob([first, second], ["a", "b"], "b", delivered)?.job_id).toBe("b");
    // Then the first is delivered too: its handover takes the panel.
    const done = { ...first, active: false, status: "completed" };
    expect(panelJob([done, second], ["a", "b"], "a", delivered + 60_000)?.job_id).toBe("a");
  });
});

describe("the side panel on the new chat screen", () => {
  it("stays hidden there until asked for, and comes back with a chat", () => {
    useStore.setState({ screen: "home", inspector: true, homePanel: false });
    useStore.getState().toggleInspector(); // "Show the side panel", on the new chat screen
    expect(useStore.getState()).toMatchObject({ inspector: true, homePanel: true });
    useStore.getState().toggleInspector(); // and hiding it there
    expect(useStore.getState()).toMatchObject({ inspector: false, homePanel: false });
    useStore.setState({ screen: "chat", inspector: true });
    useStore.getState().toggleInspector();
    expect(useStore.getState().inspector).toBe(false);
  });
});
