// Slash commands the app answers itself: /open opens a job's folder (no page of its own),
// /handover alone shows the latest job's, and /jobs with anything after it is still the Jobs page.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type Client } from "../api/serve";
import type { CommandView } from "../api/types";
import { useStore } from "./store";

const commands = [
  { name: "/open", help: "", where: "screen", screen: "open" },
  { name: "/handover", help: "", where: "screen", screen: "report" },
  { name: "/jobs", help: "", where: "screen", screen: "jobs" },
] as CommandView[];

const rows = [
  { job_id: "older-20261206-0900", path: "/h/jobs/older-20261206-0900", workspace: "/h/jobs/older-20261206-0900/workspace" },
  { job_id: "gopher-20261206-0955", path: "/h/jobs/gopher-20261206-0955", workspace: "/h/jobs/gopher-20261206-0955/workspace" },
];

function serve(list = rows) {
  const get = vi.fn(async (path: string) => {
    if (path === "/jobs") return list;
    const m = path.match(/^\/jobs\/([^/]+)(\/report)?$/);
    if (m) {
      const row = list.find((r) => r.job_id.includes(decodeURIComponent(m[1])));
      if (!row) throw new ApiError(404, `no job matching '${m[1]}'`);
      return m[2] ? { job_id: row.job_id, report: "Done." } : row;
    }
    return [];
  });
  const post = vi.fn(async () => ({}));
  return { get, post };
}

describe("slash commands answered in the app", () => {
  let openFolder: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    openFolder = vi.fn(async () => undefined);
    useStore.setState({ commands, screen: "home", current: null, notice: null, openFolder } as never);
  });

  it("/open <job> opens that job's workspace and stays on the page", async () => {
    const api = serve();
    useStore.setState({ api: api as unknown as Client });
    await useStore.getState().send("/open gopher");
    await vi.waitFor(() => expect(openFolder).toHaveBeenCalledWith("/h/jobs/gopher-20261206-0955/workspace"));
    expect(useStore.getState().screen).toBe("home");
  });

  it("/open alone opens the latest job's workspace", async () => {
    useStore.setState({ api: serve() as unknown as Client });
    await useStore.getState().send("/open");
    await vi.waitFor(() => expect(openFolder).toHaveBeenCalledWith("/h/jobs/gopher-20261206-0955/workspace"));
  });

  it("/open with no such job says so", async () => {
    useStore.setState({ api: serve() as unknown as Client });
    const say = vi.spyOn(useStore.getState(), "say");
    await useStore.getState().send("/open teapots");
    await vi.waitFor(() => expect(say).toHaveBeenCalledWith("There's no job matching “teapots”.", "error"));
    expect(openFolder).not.toHaveBeenCalled();
  });

  it("/open with no jobs yet says so", async () => {
    useStore.setState({ api: serve([]) as unknown as Client });
    const say = vi.spyOn(useStore.getState(), "say");
    await useStore.getState().send("/open");
    await vi.waitFor(() => expect(say).toHaveBeenCalledWith("No jobs yet. Brief a task with /brief."));
  });

  it("/handover alone shows the latest job's handover", async () => {
    useStore.setState({ api: serve() as unknown as Client });
    await useStore.getState().send("/handover");
    await vi.waitFor(() => expect(useStore.getState().report?.job_id).toBe("gopher-20261206-0955"));
    expect(useStore.getState().screen).toBe("report");
  });

  it("/jobs with more after it is still the Hub's jobs", async () => {
    const api = serve();
    useStore.setState({ api: api as unknown as Client });
    await useStore.getState().send("/jobs extra");
    expect(useStore.getState()).toMatchObject({ screen: "hub", hubFilter: "jobs" });
    expect(api.post).not.toHaveBeenCalled(); // not sent to a chat as an unknown command
  });
});
