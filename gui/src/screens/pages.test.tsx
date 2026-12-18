// The pages' own rules: cron from a choice of when, a report's two parts, and the Hub: its list and its items' pages.
import { act, render, screen, within, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import type { ApprovalDetail, HubItem, Report } from "../api/types";
import { approvalTitle, argumentLines } from "../store/approvals";
import { splitReport } from "../store/conversation";
import { hubDate, hubSections } from "../store/hub";
import { useStore } from "../store/store";
import { AlertPage, takenUpAs } from "./AlertPage";
import { ApprovalPage } from "./ApprovalPage";
import { BriefPage } from "./BriefPage";
import { ACCEPTED_MS } from "../components/HubFrame";
import { Hub } from "./Hub";
import { ReportPage } from "./ReportPage";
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

  it("keeps a page's notice on that page only", () => {
    useStore.setState({ api: null, screen: "hub", toasts: [] });
    useStore.getState().say("That job made no files.");
    useStore.getState().show("hub");
    expect(useStore.getState().toasts.map((t) => t.text)).toEqual(["That job made no files."]);
    useStore.getState().show("scheduled");
    expect(useStore.getState().toasts).toEqual([]);
  });
});

describe("approvals, in words", () => {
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
});

const item = (over: Partial<HubItem>): HubItem => ({
  ref: "j:digest-1", type: "job", state: "completed", starred: false, removable: true, title: "Email digest", preview: "23 kept.",
  body: "", when: "2026-12-14T12:16:00Z", status: "completed", source: "", job_id: "digest-1", approval: "", tool: "", ...over,
});
const running = item({ ref: "j:busy", title: "Teapot prices", state: "running", preview: "", removable: false, job_id: "busy" });
const fresh = item({ ref: "j:fresh", title: "Fresh", state: "new", job_id: "fresh" });
const asks = item({ ref: "a:fresh-1", type: "approval", state: "new", title: "to: rosi", tool: "composio.gmail.CREATE_EMAIL_DRAFT",
  preview: "Hi Rosi, thanks.", removable: false, approval: "fresh-1", starred: true });
const alert = item({ ref: "i:trains", type: "alert", state: "new", title: "Trains to Manchester", body: "The **09:36**.", preview: "The 09:36.", job_id: "" });
const done = item({});
const ALL = { narrow: false, running: true, completed: true, summary: true };

describe("the Hub", () => {
  beforeEach(() => useStore.setState({ hub: [running, fresh, asks, alert, done], hubFilter: "all", hubPrefs: ALL, api: null, remote: false }));
  const sections = () => screen.queryAllByRole("heading", { level: 2 }).map((h) => h.textContent);
  const line = (title: string, within_ = "New") =>
    within(screen.getByRole("region", { name: within_ })).getByText(title).closest("li") as HTMLElement;

  it("lists running, new, starred and completed, a starred item in both its places", () => {
    render(<Hub />);
    expect(sections()).toEqual(["Running (1)", "New (3)", "Starred (1)", "Completed (1)"]);
    expect(screen.getAllByText("Create email draft in Gmail (via Composio)")).toHaveLength(2);
    expect(within(line("Trains to Manchester")).getByText("The 09:36.")).toBeInTheDocument();
    expect(within(line("Fresh")).getByText(hubDate(fresh.when))).toBeInTheDocument();
  });

  it("filters by type, and to the starred alone", () => {
    const shown = (f: Parameters<typeof hubSections>[1]) => hubSections([running, fresh, asks, alert, done], f, ALL).map((s) => `${s.id} ${s.items.length}`);
    expect(shown("jobs")).toEqual(["running 1", "new 1", "starred 0", "completed 1"]);
    expect(shown("approvals")).toEqual(["new 1", "starred 1", "completed 0"]);
    expect(shown("alerts")).toEqual(["new 1", "starred 0", "completed 0"]);
    expect(shown("ideas")).toEqual([]);
    const thought = item({ ref: "i:idea", type: "idea", state: "new" });
    expect(hubSections([alert, thought], "ideas", ALL).map((s) => s.items)).toEqual([[thought], [], []]);
    expect(shown("starred")).toEqual(["starred 1"]);
  });

  it("counts what's new in the menu, shows no nought, and folds to its icons", async () => {
    useStore.setState({ hub: [fresh, done] });
    render(<Hub />);
    const menu = screen.getByRole("navigation", { name: "Hub" });
    const names = () => within(menu).getAllByRole("button").slice(1).map((b) => b.textContent?.trim());
    expect(names()).toEqual(["All (1)", "Approvals", "Jobs (1)", "Alerts", "Ideas", "Starred"]);
    await userEvent.click(within(menu).getByRole("button", { name: "Hide the menu's names" }));
    expect(names()).toEqual(["", "", "", "", "", ""]);
    expect(within(menu).getByRole("button", { name: "Jobs (1)" })).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("ombro.hub")!).narrow).toBe(true);
  });

  it("heads an empty part with its name, and says what would be there", () => {
    useStore.setState({ hub: [fresh], hubFilter: "ideas" });
    render(<Hub />);
    const part = screen.getByRole("region", { name: "Ideas" });
    expect(within(part).getByRole("heading", { name: "Ideas" })).toBeInTheDocument();
    expect(within(part).getByText("No ideas just now.").tagName).toBe("B");
    expect(within(part).getByText("When Ombro thinks of something worth doing, it shows here.")).toBeInTheDocument();
  });

  it("hides running and completed items from the menu's switches, and remembers", async () => {
    render(<Hub />);
    await userEvent.click(screen.getByRole("switch", { name: "Running (1)" }));
    await userEvent.click(screen.getByRole("switch", { name: "Completed (1)" }));
    expect(sections()).toEqual(["New (3)", "Starred (1)"]);
    expect(screen.getByRole("switch", { name: "Completed (1)" })).not.toBeChecked();
    expect(JSON.parse(localStorage.getItem("ombro.hub")!)).toMatchObject({ running: false, completed: false });
  });

  it("opens a line by its type, stars it and removes it; a running job only stars and stops", async () => {
    const did: string[] = [];
    useStore.setState({
      openItem: (i) => { did.push(`open ${i.ref}`); },
      hubAct: async (ref, action) => { did.push(`${action} ${ref}`); return true; },
      removeItem: async (i) => { did.push(`remove ${i.ref}`); },
      stopJob: async (id) => { did.push(`stop ${id}`); },
    });
    render(<Hub />);
    await userEvent.click(screen.getByRole("button", { name: "Fresh" }));
    await userEvent.click(within(line("Fresh")).getByRole("button", { name: "Star it" }));
    await userEvent.click(screen.getByRole("button", { name: "Mark Fresh as completed" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove Fresh from the Hub" }));
    // Only what's new is marked, and never an approval.
    expect(screen.getAllByRole("button", { name: /^Mark / })).toHaveLength(2);
    // An approval still to decide is declined, not hidden.
    expect(screen.queryByRole("button", { name: /Remove Create email/ })).toBeNull();
    const busy = line("Teapot prices", "Running");
    expect(screen.queryByRole("button", { name: "Teapot prices" })).toBeNull();
    await userEvent.click(within(busy).getByRole("button", { name: "Star it" }));
    await userEvent.click(within(busy).getByRole("button", { name: "Stop" }));
    await userEvent.click(within(busy).getByRole("button", { name: "Yes" }));
    expect(did).toEqual(["open j:fresh", "star j:fresh", "seen j:fresh", "remove j:fresh", "star j:busy", "stop busy"]);
  });

  it("keeps New, Starred and Completed when they're empty, each with a line; Running only while one runs", () => {
    useStore.setState({ hub: [done] });
    const { unmount } = render(<Hub />);
    expect(sections()).toEqual(["New", "Starred", "Completed (1)"]);
    expect(screen.getByText("You're up to date.")).toBeInTheDocument();
    expect(screen.getByText("Starred items appear here.")).toBeInTheDocument();
    unmount();
    useStore.setState({ hub: [] });
    render(<Hub />);
    expect(sections()).toEqual(["New", "Starred", "Completed"]);
    expect(screen.getByText("Completed items appear here.")).toBeInTheDocument();
  });
});

describe("the Hub's item pages", () => {
  const report = { job_id: "digest-1", name: "Email digest", finished_at: done.when, created_at: null, chat: null, deliverables: [],
    report: "# Handover\n\n## Summary\n\nThe digest is ready.\n\n## What was done\n\nI read the mail.\n" } as unknown as Report;

  beforeEach(() => useStore.setState({ hub: [asks, alert, done], hubPrefs: ALL, api: null, remote: false }));

  it("shows a job's handover under its title, and folds the summary for the next one too", async () => {
    useStore.setState({ report, screen: "report" });
    const { unmount } = render(<ReportPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Email digest" })).toBeInTheDocument();
    expect(screen.getByText("The digest is ready.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Summary" }));
    expect(screen.queryByText("The digest is ready.")).toBeNull();
    expect(screen.queryByText("I read the mail.")).toBeNull();
    unmount();
    render(<ReportPage />);
    expect(screen.getByRole("button", { name: "Summary" })).toHaveAttribute("aria-expanded", "false");
    for (const name of ["Back to the Hub", "Star it", "Job details", "Open its files", "Remove it from the Hub"])
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
  });

  it("decides an approval on its page, by its long reference", async () => {
    const decided: [boolean, string[]][] = [];
    const detail = { ref: "1", long_ref: "fresh-1", status: "pending", tool: asks.tool, role: "assistant", reason: "The brief asks.",
      arguments: { to: "rosi", body: "Hi Rosi, thanks." }, job_name: "Fresh", edited: false, skill: null } as unknown as ApprovalDetail;
    const asked: string[] = [];
    let became = "pending";
    useStore.setState({
      screen: "approval",
      screenArgs: asks.ref,
      call: (async (fn: (api: unknown) => unknown) => fn({ get: async (p: string) => { asked.push(p); return detail; } })) as never,
      decide: async (approve, refs) => { decided.push([approve, refs]); useStore.setState({ hub: [{ ...asks, status: became }] }); return []; },
    });
    render(<ApprovalPage />);
    expect(await screen.findByText("Hi Rosi, thanks.")).toBeInTheDocument();
    expect(asked).toEqual(["/approvals/fresh-1"]);
    expect(screen.queryByRole("button", { name: "Remove it from the Hub" })).toBeNull();
    // One that didn't go through stays on its page.
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(decided).toEqual([[true, ["fresh-1"]]]);
    expect(screen.queryByRole("status")).toBeNull();
    became = "declined";
    await userEvent.click(screen.getByRole("button", { name: "Decline" }));
    expect(screen.getByRole("status")).toHaveTextContent("Declined");
    expect(useStore.getState().screen).toBe("approval"); // for a moment, then back to the list
    await waitFor(() => expect(useStore.getState().screen).toBe("hub"));
  });

  it("gives an alert its text, a reminder and Not this kind", async () => {
    const did: [string, string, string | undefined][] = [];
    useStore.setState({
      screen: "alert",
      screenArgs: alert.ref,
      hubAct: async (ref, action, until) => { did.push([ref, action, until]); useStore.setState({ hub: [] }); return true; },
    });
    render(<AlertPage />);
    expect(screen.getByText("09:36")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remind me tomorrow" }));
    // Dealt with: it says so, with the alert still there, then goes back to the list.
    expect(screen.getByRole("status")).toHaveTextContent("Reminder set");
    expect(screen.getByText("09:36")).toBeInTheDocument();
    await waitFor(() => expect(useStore.getState().screen).toBe("hub"));
    act(() => useStore.setState({ hub: [alert], screen: "alert", screenArgs: alert.ref }));
    await userEvent.click(screen.getByRole("button", { name: "Not this kind" }));
    expect(did).toEqual([[alert.ref, "snooze", "tomorrow"], [alert.ref, "not_this_kind", undefined]]);
  });

  it("marks an alert as completed and goes back to the list; a failure, or going elsewhere, doesn't", async () => {
    const did: string[] = [];
    let works = false;
    useStore.setState({ screen: "alert", screenArgs: alert.ref, hubAct: async (_ref, action) => { did.push(action); return works; } });
    const { unmount } = render(<AlertPage />);
    const mark = () => userEvent.click(screen.getByRole("button", { name: "Mark as completed" }));
    await mark();
    expect(screen.queryByRole("status")).toBeNull();
    works = true;
    await mark();
    expect(screen.getByRole("status")).toHaveTextContent("Completed");
    await waitFor(() => expect(useStore.getState().screen).toBe("hub"));
    expect(did).toEqual(["done", "done"]);
    unmount();

    useStore.setState({ screen: "alert", screenArgs: alert.ref });
    const again = render(<AlertPage />);
    await mark();
    again.unmount();
    act(() => useStore.setState({ screen: "scheduled" }));
    await new Promise((r) => setTimeout(r, ACCEPTED_MS + 100));
    expect(useStore.getState().screen).toBe("scheduled");

    useStore.setState({ hub: [{ ...alert, state: "completed", status: "done" }], screen: "alert", screenArgs: alert.ref });
    render(<AlertPage />);
    expect(screen.queryByRole("button", { name: "Mark as completed" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Remind me tomorrow" })).toBeNull(); // the server won't put off a closed one
  });

  it("takes an idea up by what it offers, and an alert as a brief", async () => {
    const idea = (over: Partial<HubItem>) => item({ ref: "i:idea", type: "idea", state: "new", title: "Schedule the roundup?", job_id: "", ...over });
    expect(takenUpAs(idea({ action: "brief" }))).toBe("Brief it");
    expect(takenUpAs(idea({ action: "watch" }))).toBe("Keep an eye on it");
    expect(takenUpAs(idea({ action: "fix" }))).toBe("Fix the brief");
    expect(takenUpAs(idea({ action: "calendar" }))).toBe("");
    expect(takenUpAs(alert)).toBe("Brief it");
    expect(takenUpAs({ ...alert, source: "digest" })).toBe("");
    expect(takenUpAs({ ...alert, action: "sign_in" })).toBe("");
    const taken: string[] = [];
    useStore.setState({ hub: [idea({ action: "schedule" })], screenArgs: "i:idea", takeUp: async (ref) => { taken.push(ref); } });
    render(<AlertPage />);
    expect(screen.getByText("Idea")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Schedule it" }));
    expect(taken).toEqual(["i:idea"]);
  });

  it("leads from the calendar idea to Watching", async () => {
    const went: string[] = [];
    useStore.setState({ hub: [item({ ref: "i:cal", type: "idea", action: "calendar", title: "Connect your calendar?" })], screenArgs: "i:cal", showSettings: (page) => { went.push(String(page)); } });
    render(<AlertPage />);
    await userEvent.click(screen.getByRole("button", { name: "Connect a calendar" }));
    expect(went).toEqual(["watching"]);
  });

  it("leads from a tip to its page or a chat, and ends the tips with Not this kind", async () => {
    const tip = (over: Partial<HubItem>) => item({ ref: "i:tip", type: "idea", state: "new", source: "tips", title: "Share a folder with me", ...over });
    const did: string[] = [];
    useStore.setState({
      hub: [tip({ action: "page", page: "settings/folders", button: "Share a folder" })],
      screenArgs: "i:tip",
      hubAct: async (_ref, action) => { did.push(action); return true; },
      showSettings: (page) => { did.push(String(page)); },
      takeUp: async (ref) => { did.push(ref); },
      say: (text) => { if (text) did.push(text); },
    });
    const { unmount } = render(<AlertPage />);
    await userEvent.click(screen.getByRole("button", { name: "Share a folder" }));
    expect(did).toEqual(["done", "folders"]);
    act(() => useStore.setState({ screenArgs: "i:tip", hub: [tip({ action: "settings", button: "Change a setting" })] }));
    await userEvent.click(screen.getByRole("button", { name: "Change a setting" }));
    expect(did.slice(2)).toEqual(["i:tip"]);
    await userEvent.click(screen.getByRole("button", { name: "Not this kind" }));
    await waitFor(() => expect(did.slice(3)).toEqual(["not_this_kind", "No more tips from now on."]));
    unmount();
  });

  it("offers to discuss a brief in a new chat", async () => {
    const discussed: string[] = [];
    useStore.setState({
      brief: { ...report, spec: "# Invented\n\nCount the invented teapots." } as never,
      discussBrief: async (id: string) => { discussed.push(id); },
    });
    render(<BriefPage />);
    await userEvent.click(screen.getByRole("button", { name: "Discuss this brief" }));
    expect(discussed).toEqual(["digest-1"]);
  });
});
