// The pages' own rules: cron from a choice of when, a report's two parts, and how a job's status reads.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import type { ApprovalRow, JobRow } from "../api/types";
import { approvalTitle, argumentLines } from "../store/approvals";
import { splitReport } from "../store/conversation";
import { useStore } from "../store/store";
import { Approvals } from "./Approvals";
import { BriefPage } from "./BriefPage";
import { Jobs, statusText } from "./Jobs";
import { cronFor, timingFor, whenFields } from "./Scheduled";

describe("the pages", () => {
  it("turns a choice of when into cron", () => {
    expect(cronFor("weekdays", "06:00", 1, "")).toBe("0 6 * * 1-5");
    expect(cronFor("weekly", "18:30", 4, "")).toBe("30 18 * * 4");
    expect(cronFor("daily", "07:05", 0, "")).toBe("5 7 * * *");
    expect(cronFor("monthly", "09:00", 31, "")).toBe("0 9 28 * *");
    expect(cronFor("cron", "", 0, " */15 * * * * ")).toBe("*/15 * * * *");
    expect(cronFor("once", "14:00", 0, "", "2026-12-05")).toBe("0 14 5 12 *");
  });

  it("ends a one-off on its own date, and a repeat on the day given", () => {
    expect(timingFor("once", "09:00", 0, "", "2026-12-08", "2026-12-31")).toEqual({ cron: "0 9 8 12 *", until: "2026-12-08" });
    expect(timingFor("daily", "10:00", 0, "", "2026-12-05", "2026-12-12")).toEqual({ cron: "0 10 * * *", until: "2026-12-12" });
    expect(timingFor("weekdays", "10:00", 0, "", "2026-12-05", "")).toEqual({ cron: "0 10 * * 1-5", until: null });
  });

  it("opens Edit with a schedule's timing as it is now", () => {
    const back = (cron: string, until: string | null) => {
      const f = whenFields(cron, until);
      return timingFor(f.often, f.time, f.day, f.cron, f.date, f.until);
    };
    for (const [cron, until] of [
      ["30 7 * * 1-5", null],
      ["5 18 * * *", "2026-12-31"],
      ["0 9 * * 4", null],
      ["15 6 12 * *", null],
      ["0 14 5 12 *", "2026-12-05"],
      ["*/15 9-17 * * 1-5", null],
      ["0 9 31 * *", null],
    ] as const) {
      expect(back(cron, until)).toEqual({ cron, until });
    }
    expect(whenFields("30 7 * * 1-5", null)).toMatchObject({ often: "weekdays", time: "07:30" });
    expect(whenFields("0 9 * * 4", null)).toMatchObject({ often: "weekly", day: 4 });
    expect(whenFields("0 14 5 12 *", "2026-12-05")).toMatchObject({ often: "once", date: "2026-12-05" });
    expect(whenFields("0 9 31 * *", null).often).toBe("cron"); // the monthly choice stops at 28
  });

  it("splits a report from Ombro's record", () => {
    const { head, record } = splitReport("# Invented\n\nThe part you read.\n\n---\n# Ombro's record\n\nHow it went.");
    expect(head).toBe("# Invented\n\nThe part you read.");
    expect(record).toMatch(/^# Ombro's record/);
    expect(splitReport("Only a report.").record).toBe("");
  });

  it("says how a job stands", () => {
    expect(statusText("running", true, null)).toBe("Running");
    expect(statusText("stopped_by_limit", false, null)).toBe("Stopped by limit");
  });

  it("keeps a page's notice on that page only", () => {
    useStore.setState({ api: null, screen: "jobs", toasts: [] });
    useStore.getState().say("That job made no files.");
    useStore.getState().show("jobs");
    expect(useStore.getState().toasts.map((t) => t.text)).toEqual(["That job made no files."]);
    useStore.getState().show("approvals");
    expect(useStore.getState().toasts).toEqual([]);
  });
});

describe("approvals", () => {
  const row: ApprovalRow = { ref: "ab12-1", crews: ["Default Crew"], long_ref: "invented-20261114-1200-1", job_id: "invented-20261114-1200",
    job_name: "Invented", status: "pending", tool: "mcp.fake.post_message", summary: "text: invented",
    role: "poster", reason: "The spec asks.", class: "external", edited: false,
    arguments: { channel: "news", text: "invented" } };

  beforeEach(() => useStore.setState({ approvals: [row, { ...row, ref: "ab12-2", long_ref: "invented-20261114-1200-2", summary: "text: another",
    arguments: { channel: "news", text: "another" } }] }));

  it("says what an approval will do, in words", () => {
    expect(approvalTitle("mcp.sheets.post_message", { channel: "news", text: "The reservoir is full" }))
      .toBe("Post message in Sheets: “The reservoir is full”");
    expect(approvalTitle("skills.propose", {})).toBe("Add or change a skill");
    expect(argumentLines({ channel: "news", to_address: ["a", "b"] })).toEqual([["Channel", "news"], ["To address", "a, b"]]);
  });

  it("shows a staged form as its page, fields and button", () => {
    const form = { url: "https://bakery.example/order", form: "form", button: { label: "Place order", selector: "button" },
      fields: [{ field: "Your name", selector: 'input[name="name"]', value: "Ada" }] };
    expect(approvalTitle("browser.submit", form)).toBe("Submit a form on bakery.example: “Place order”");
    expect(argumentLines(form, "browser.submit")).toEqual([
      ["Page", "https://bakery.example/order"], ["Your name", "Ada"], ["Button", "Place order"]]);
  });

  it("approves only what is ticked", async () => {
    const seen: string[][] = [];
    useStore.setState({ decide: async (_approve: boolean, refs: string[]) => { seen.push(refs); return []; } });
    render(<Approvals />);
    const approve = screen.getByRole("button", { name: /Approve/ });
    expect(approve).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Choose Post message in Fake: “another”" }));
    expect(approve).toHaveTextContent("Approve (1)");
    await userEvent.click(approve);
    expect(seen).toEqual([["invented-20261114-1200-2"]]);
  });

  it("shows an opened skill as formatted Markdown, with its own Approve and Decline", async () => {
    const seen: [boolean, string[]][] = [];
    const detail = { ...row, ref: "ab12-2", tool: "skills.propose", arguments: { name: "invented" },
      skill: { name: "invented", text: "---\nname: invented\n---\n# Invented skill\n\nDo **this** first.",
        adds: "Every invented job follows it without its brief repeating it.",
        jobs: ["invented-survey-20261101-0900"] } };
    useStore.setState({
      approvals: [row, { ...row, ref: "ab12-2", long_ref: "invented-20261114-1200-2", tool: "skills.propose",
        arguments: { name: "invented" } }],
      call: (async () => detail) as never,
      decide: async (approve: boolean, refs: string[]) => { seen.push([approve, refs]); return []; },
    });
    render(<Approvals />);
    await userEvent.click(screen.getAllByRole("button", { name: "Show the detail" })[1]);
    expect(await screen.findByRole("heading", { name: "Invented skill" })).toBeInTheDocument();
    expect(screen.getByText("this").tagName).toBe("STRONG");
    expect(screen.getByText("What it adds over a brief:")).toBeInTheDocument();
    expect(screen.getByText(/Every invented job follows it/)).toBeInTheDocument();
    expect(screen.getByText("Earlier jobs of its kind:")).toBeInTheDocument();
    expect(screen.getByText(/invented-survey-20261101-0900/)).toBeInTheDocument();
    expect(screen.getByText("If you decline it, Ombro won't suggest it again.")).toBeInTheDocument();
    // Nothing ticked: the opened one's own buttons work all the same.
    const opened = within(document.querySelector(".approval-open") as HTMLElement);
    expect(opened.getByRole("button", { name: "Approve" })).toBeEnabled();
    await userEvent.click(opened.getByRole("button", { name: "Decline" }));
    expect(seen).toEqual([[false, ["invented-20261114-1200-2"]]]);
  });

  it("tells apart two jobs' approvals with the same short reference", async () => {
    // Two jobs started in the same minute: both actions are `1015-1`.
    const asked: string[] = [];
    const seen: string[][] = [];
    useStore.setState({
      approvals: [{ ...row, ref: "1015-1", long_ref: "gophers-20261117-1015-1" },
        { ...row, ref: "1015-1", long_ref: "reservoir-20261117-1015-1", arguments: { channel: "news", text: "another" } }],
      call: (async (fn: (api: { get: (path: string) => Promise<unknown> }) => Promise<unknown>) =>
        fn({ get: async (path: string) => { asked.push(path); return { ...row, skill: null }; } })) as never,
      decide: async (_approve: boolean, refs: string[]) => { seen.push(refs); return []; },
    });
    render(<Approvals />);
    await userEvent.click(screen.getAllByRole("button", { name: "Show the detail" })[1]);
    expect(asked).toEqual(["/approvals/reservoir-20261117-1015-1"]);
    await userEvent.click(within(document.querySelector(".approval-open") as HTMLElement).getByRole("button", { name: "Approve" }));
    expect(seen).toEqual([["reservoir-20261117-1015-1"]]);
  });

  it("closes an approval that can't be opened, rather than leaving it opening", async () => {
    useStore.setState({ call: (async () => undefined) as never });
    render(<Approvals />);
    await userEvent.click(screen.getAllByRole("button", { name: "Show the detail" })[0]);
    expect(screen.queryByText("Opening…")).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Show the detail" })).toHaveLength(2);
  });
});

describe("the Inbox's alerts", () => {
  const alert = { ref: "i:2026-12-14-0930-clash", kind: "heads-up", title: "Thursday's 10:00 clashes with the dentist",
    body: "Move one of them?", when: "2026-12-14T09:30:00Z", urgency: "now", status: "new", source: "watch:calendar",
    job_id: "", approval: "" };

  it("lists alerts under the approvals, each with its actions", async () => {
    const done: [string, string, string | undefined][] = [];
    useStore.setState({ approvals: [], alerts: [alert],
      inboxAct: async (ref: string, action: string, until?: string) => { done.push([ref, action, until]); } });
    render(<Approvals />);
    expect(screen.getByRole("heading", { name: "Inbox" })).toBeInTheDocument();
    expect(screen.getByText("Nothing is waiting for your approval.")).toBeInTheDocument();
    expect(screen.getByText(/clashes with the dentist/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Snooze till tomorrow" }));
    await userEvent.click(screen.getByRole("button", { name: "Not this kind" }));
    expect(done).toEqual([[alert.ref, "snooze", "tomorrow"], [alert.ref, "not_this_kind", undefined]]);
  });

  it("shows no alerts section when there are none", () => {
    useStore.setState({ approvals: [], alerts: [] });
    render(<Approvals />);
    expect(screen.queryByRole("heading", { name: "Heads-up and ideas" })).not.toBeInTheDocument();
  });
});

describe("the Jobs page", () => {
  const job: JobRow = { job_id: "invented-20261117-0900", name: "Invented", crews: ["default"], status: "completed",
    active: false, brief: "An invented brief", source: "chat", created_at: null, started_at: null,
    finished_at: "2026-11-17T09:10:00Z", limit_hit: null, total_tokens: 10, waiting: 0, seen_at: "2026-11-17T09:11:00Z",
    has_report: true, path: "/jobs/invented-20261117-0900", chat: null, cleared_at: null };
  const running: JobRow = { ...job, job_id: "busy-20261117-0930", name: "Busy", status: "running", active: true,
    finished_at: null, seen_at: null, has_report: false };
  const fresh: JobRow = { ...job, job_id: "fresh-20261117-1000", name: "Fresh", seen_at: null };
  const failed: JobRow = { ...job, job_id: "failed-20261117-1005", name: "Failed", status: "failed", seen_at: null,
    has_report: false };
  const gone: JobRow = { ...job, job_id: "old-20261116-0800", name: "Old", cleared_at: "2026-11-17T10:00:00Z" };

  it("offers Job details for running jobs too, and the handover and Clear only for finished ones", async () => {
    const briefs: string[] = [];
    const cleared: (string | undefined)[] = [];
    useStore.setState({
      jobs: [running, job],
      readBrief: async (id: string) => { briefs.push(id); },
      clearJobs: async (id?: string) => { cleared.push(id); },
    });
    render(<Jobs />);
    const busy = screen.getByText("Busy").closest(".item") as HTMLElement;
    expect(within(busy).queryByRole("button", { name: "Clear" })).toBeNull();
    await userEvent.click(within(busy).getByRole("button", { name: "Job details" }));
    const done = screen.getByText("Invented").closest(".item") as HTMLElement;
    const names = within(done).getAllByRole("button").map((b) => b.getAttribute("aria-label") ?? b.textContent);
    expect(names).toEqual(["Invented", "View", "Job details", "Files", "Clear"]);
    await userEvent.click(within(done).getByRole("button", { name: "Clear" }));
    expect(briefs).toEqual(["busy-20261117-0930"]);
    expect(cleared).toEqual(["invented-20261117-0900"]);
  });

  it("lists newly completed, running and past jobs under their own headings", () => {
    useStore.setState({ jobs: [fresh, running, job, failed] });
    render(<Jobs />);
    const lists = screen.getAllByRole("heading", { level: 2 }).map((h) => [
      h.textContent,
      within(h.parentElement as HTMLElement).getAllByText(/^(Fresh|Busy|Invented|Failed)$/).map((n) => n.textContent),
    ]);
    // A job that ended without a handover has nothing to see, so it goes straight to Past Jobs.
    expect(lists).toEqual([
      ["Newly completed", ["Fresh"]],
      ["Running", ["Busy"]],
      ["Past Jobs", ["Invented", "Failed"]],
    ]);
  });

  it("opens a finished job's handover from its name, as View does", async () => {
    const read: string[] = [];
    useStore.setState({ jobs: [running, job], readHandover: async (id: string) => { read.push(id); } });
    render(<Jobs />);
    await userEvent.click(screen.getByRole("button", { name: "Invented" }));
    await userEvent.click(screen.getByRole("button", { name: "View" }));
    expect(read).toEqual(["invented-20261117-0900", "invented-20261117-0900"]);
    expect(screen.queryByRole("button", { name: "Busy" })).toBeNull();
  });

  it("hides a list with no jobs", () => {
    useStore.setState({ jobs: [job] });
    render(<Jobs />);
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual(["Past Jobs"]);
  });

  it("says Save to this computer on a remote server", () => {
    useStore.setState({ jobs: [job], remote: true });
    render(<Jobs />);
    expect(screen.getByRole("button", { name: "Save to this computer" })).toBeInTheDocument();
    useStore.setState({ remote: false });
  });

  it("offers to discuss a brief in a new chat", async () => {
    const discussed: string[] = [];
    useStore.setState({
      brief: { ...job, spec: "# Invented\n\nCount the invented teapots." },
      discussBrief: async (id: string) => { discussed.push(id); },
    });
    render(<BriefPage />);
    await userEvent.click(screen.getByRole("button", { name: "Discuss this brief" }));
    expect(discussed).toEqual(["invented-20261117-0900"]);
  });

  it("asks before clearing all finished jobs", async () => {
    const cleared: (string | undefined)[] = [];
    useStore.setState({ jobs: [running, job], clearJobs: async (id?: string) => { cleared.push(id); } });
    render(<Jobs />);
    await userEvent.click(screen.getByRole("button", { name: "Clear all finished" }));
    expect(cleared).toEqual([]);
    expect(screen.getByText(/Clear 1 finished job from this list\?/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Yes" }));
    expect(cleared).toEqual([undefined]);
  });

  it("hides cleared jobs until asked, and can put one back", async () => {
    const back: string[] = [];
    useStore.setState({ jobs: [job, gone], restoreJob: async (id: string) => { back.push(id); } });
    render(<Jobs />);
    expect(screen.queryByText("Old")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show cleared jobs (1)" }));
    const old = screen.getByText("Old").closest(".item") as HTMLElement;
    await userEvent.click(within(old).getByRole("button", { name: "Put back" }));
    expect(back).toEqual(["old-20261116-0800"]);
  });
});
