// Home: how things stand, the first five of what's running or new in the Hub, and the crews by name.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import type { HubItem, Summary } from "../api/types";
import { useStore } from "../store/store";
import { Home } from "./Home";

const summary: Summary = {
  name: "Ada", version: "0.12.0", model: "invented-chat", outward: "balanced",
  lead: { name: "lead", title: "Ombro", model: "default", path: "/x" },
  crews: [{ name: "default", title: "Default Crew", description: "", default: true,
    roles: [{ name: "assistant", title: "General Assistant", kind: "specialist", model: "default" }] }],
  counts: { active_jobs: 1, crews: 1, crews_ready: 1, scheduled_jobs: 2, unseen_jobs: 0, waiting: 0, alerts: 0 },
  active_ids: [], unseen: [],
};
const item = (n: number, over: Partial<HubItem> = {}): HubItem => ({
  ref: `j:${n}`, type: "job", state: "new", starred: false, removable: true, title: `Job ${n}`, preview: "", body: "", when: "",
  status: "", source: "", job_id: `${n}`, approval: "", tool: "", ...over,
});

describe("the home screen", () => {
  beforeEach(() => useStore.setState({ summary, counts: null, hub: [] }));

  it("says how things stand, noughts included, and names the crews without their roles", () => {
    render(<Home />);
    const facts = within(screen.getByRole("region", { name: "How things stand" })).getAllByRole("button");
    expect(facts.map((f) => f.textContent?.trim())).toEqual(["1 crew ready to work", "1 active job", "2 scheduled jobs", "0 approvals", "0 alerts", "0 ideas"]);
    expect(screen.getByRole("heading", { name: "Ombro (lead) +" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Default Crew" })).toBeInTheDocument();
    expect(screen.queryByText("General Assistant")).toBeNull();
    expect(screen.getByRole("heading", { name: "In the Hub" })).toBeInTheDocument();
    expect(screen.getByText("Nothing is running or new.")).toBeInTheDocument();
  });

  it("lists the red team as one more crew, last, only while it's on", () => {
    const red_team = { enabled: true, title: "Red team", description: "Tries to find what's wrong.", model: "default", notes: "", character: "" };
    useStore.setState({ summary: { ...summary, red_team } });
    const { unmount } = render(<Home />);
    const names = () => within(screen.getByRole("region", { name: "Crews" })).getAllByRole("button").map((b) => b.textContent?.trim());
    expect(names()).toEqual(["Ombro (lead) +", "Default Crew", "Red team"]);
    unmount();
    useStore.setState({ summary: { ...summary, red_team: { ...red_team, enabled: false } } });
    render(<Home />);
    expect(names()).toEqual(["Ombro (lead) +", "Default Crew"]);
  });

  it("lists five of what's running or new, running first, then how many more", async () => {
    const opened: string[] = [];
    useStore.setState({
      hub: [...[1, 2, 3, 4, 5].map((n) => item(n)), item(6, { state: "running" }), item(7, { state: "completed" })],
      openItem: (i) => { opened.push(i.ref); },
    });
    render(<Home />);
    const hub = screen.getByRole("region", { name: "In the Hub" });
    expect(within(hub).getAllByRole("button").map((b) => b.textContent?.trim()))
      .toEqual(["In the Hub (6)", "Job 6Running", "Job 1", "Job 2", "Job 3", "Job 4", "+1"]);
    await userEvent.click(within(hub).getByRole("button", { name: "Job 2" }));
    expect(opened).toEqual(["j:2"]);
  });
});
