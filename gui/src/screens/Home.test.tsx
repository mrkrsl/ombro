// The new chat page lists the red team under the crews, on a line of its own, only while it's on.
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Summary } from "../api/types";
import { useStore } from "../store/store";
import { Home } from "./Home";

const summary: Summary = {
  name: "Ada", version: "0.8.1", model: "invented-chat", outward: "balanced",
  lead: { name: "lead", title: "Ombro", model: "default", path: "/x" },
  crews: [{ name: "default", title: "Default Crew", description: "", default: true,
    roles: [{ name: "assistant", title: "General Assistant", kind: "specialist", model: "default" }] }],
  red_team: { enabled: true, title: "Red team", description: "Tries to find what's wrong.", model: "default",
    notes: "", character: "Find what's wrong with a plan." },
  counts: { active_jobs: 0, crews: 1, crews_ready: 1, scheduled_jobs: 0, unseen_jobs: 0, waiting: 0 },
  active_ids: [], unseen: [],
};

describe("the new chat page", () => {
  it("lists the red team under the crews while it's on", () => {
    useStore.setState({ summary, counts: null });
    render(<Home />);
    expect(screen.getByRole("heading", { name: "Red team · Active" })).toBeInTheDocument();
  });

  it("leaves it out when it's off, or the server has none", () => {
    useStore.setState({ summary: { ...summary, red_team: { ...summary.red_team!, enabled: false } }, counts: null });
    const { unmount } = render(<Home />);
    expect(screen.queryByText(/Red team/)).not.toBeInTheDocument();
    unmount();
    useStore.setState({ summary: { ...summary, red_team: undefined }, counts: null });
    render(<Home />);
    expect(screen.queryByText(/Red team/)).not.toBeInTheDocument();
  });
});
