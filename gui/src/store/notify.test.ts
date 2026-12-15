// System notifications: a finished job, and approvals requested. One notification for one thing.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ServerMessage } from "../api/types";

const notify = vi.fn(async (_title: string, _body: string) => undefined);
const bringForward = vi.fn(async (_pid: number) => undefined);
vi.mock("../platform", async (orig) => ({ ...(await orig<typeof import("../platform")>()), notify, bringForward, isMac: true }));

const { APPROVALS_NOTIFY_MS, useStore } = await import("./store");

const counts = (waiting: number) =>
  ({ type: "counts", active: 0, running: [], scheduled: 0, waiting, unseen: 0, crews_ready: 1 }) as ServerMessage;

const ended = (waiting: number) =>
  ({ type: "job", job_id: "job-1", name: "Invented teapots", status: "completed", line: "Your job has finished.",
     event: { type: "job_ended", job_id: "job-1", name: "Invented teapots", status: "completed",
              text: "Your job has finished.", waiting } }) as unknown as ServerMessage;

describe("notifications", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    notify.mockClear();
    useStore.setState({ api: null, counts: null, running: [], feed: [], chats: [], prefs: { notifications: true } as never });
    useStore.getState().receive(counts(0));
  });
  afterEach(() => vi.useRealTimers());

  it("says when an approval is requested", () => {
    useStore.getState().receive(counts(1));
    vi.advanceTimersByTime(APPROVALS_NOTIFY_MS);
    expect(notify).toHaveBeenCalledWith("Ombro", "An approval is requested in your Inbox.");
    useStore.getState().receive(counts(3));
    vi.advanceTimersByTime(APPROVALS_NOTIFY_MS);
    expect(notify).toHaveBeenLastCalledWith("Ombro", "2 approvals are requested: 3 wait for you in your Inbox.");
  });

  it("says when a job needs you in the browser, in Ombro's words", () => {
    const note = "I need you to solve the CAPTCHA on forum.invalid. It's open in Helium: switch to it, and I'll carry on when it's done.";
    useStore.getState().receive({ type: "job", job_id: "job-1", name: "Invented teapots", status: "running", line: "",
      event: { type: "job_progress", job_id: "job-1", name: "Invented teapots", role: "researcher", action: "needs_you",
               note, text: "" } } as unknown as ServerMessage);
    expect(notify).toHaveBeenCalledWith("Invented teapots", note);
    useStore.getState().receive({ type: "job", job_id: "job-1", name: "Invented teapots", status: "running", line: "",
      event: { type: "job_progress", job_id: "job-1", name: "Invented teapots", role: "researcher", action: "returned",
               note: "done", text: "" } } as unknown as ServerMessage);
    expect(notify).toHaveBeenCalledTimes(1);
  });

  it("offers to switch to the browser while a job waits for you, until the wait is over", () => {
    const progress = (action: string, extra: object = {}) =>
      ({ type: "job", job_id: "job-1", name: "Invented teapots", status: "running", line: "",
         event: { type: "job_progress", job_id: "job-1", name: "Invented teapots", role: "researcher", action,
                  note: "I need you to press Post on forum.invalid.", text: "", ...extra } }) as unknown as ServerMessage;
    useStore.getState().receive(progress("needs_you", { browser: "Helium", pid: 4242 }));
    const t = useStore.getState().toasts.find((x) => x.id === "needs-job-1");
    expect(t?.text).toBe("Invented teapots: I need you to press Post on forum.invalid.");
    expect(t?.action?.label).toBe("Switch to Helium");
    t?.action?.run();
    expect(bringForward).toHaveBeenCalledWith(4242);
    useStore.getState().receive(progress("user_done"));
    expect(useStore.getState().toasts.some((x) => x.id === "needs-job-1")).toBe(false);
    // On a server, there is no window here to switch to: the words only.
    useStore.setState({ remote: true });
    useStore.getState().receive(progress("needs_you", { browser: "Helium", pid: 4242 }));
    expect(useStore.getState().toasts.find((x) => x.id === "needs-job-1")?.action).toBeUndefined();
    useStore.setState({ remote: false });
  });

  it("on a server, offers the page itself, and closes it when the wait is over", () => {
    const progress = (action: string, extra: object = {}) =>
      ({ type: "job", job_id: "job-2", name: "Invented post", status: "running", line: "",
         event: { type: "job_progress", job_id: "job-2", name: "Invented post", role: "writer", action,
                  note: "I need you to press Post on forum.invalid. Open the page in the Ombro app, and I'll carry on when it's done.",
                  text: "", ...extra } }) as unknown as ServerMessage;
    useStore.setState({ remote: true, live: null });
    useStore.getState().receive(progress("needs_you", { browser: "Google Chrome", pid: 0, live: "ombro-live-abc" }));
    const t = useStore.getState().toasts.find((x) => x.id === "needs-job-2");
    expect(t?.action?.label).toBe("Open the page");
    t?.action?.run();
    expect(useStore.getState().live?.key).toBe("ombro-live-abc");
    useStore.getState().receive(progress("user_done"));
    expect(useStore.getState().live).toBeNull();
    expect(useStore.getState().toasts.some((x) => x.id === "needs-job-2")).toBe(false);
    useStore.setState({ remote: false });
  });

    it("says it once when a job ends with approvals, whichever comes first", () => {
    useStore.getState().receive(counts(2));
    useStore.getState().receive(ended(2));
    vi.advanceTimersByTime(APPROVALS_NOTIFY_MS);
    expect(notify).toHaveBeenCalledTimes(1);
    expect(notify).toHaveBeenCalledWith("Invented teapots", "Your job has finished. 2 waiting for your approval.");
  });

  it("says nothing when approved already, or when notifications are off", () => {
    useStore.getState().receive(counts(1));
    useStore.getState().receive(counts(0));
    vi.advanceTimersByTime(APPROVALS_NOTIFY_MS);
    useStore.setState({ prefs: { notifications: false } as never });
    useStore.getState().receive(counts(1));
    vi.advanceTimersByTime(APPROVALS_NOTIFY_MS);
    expect(notify).not.toHaveBeenCalled();
  });
});
