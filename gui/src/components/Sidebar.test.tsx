// The sidebar: a chat with a job running shows the small job avatar; the others show none.
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { ChatRow } from "../api/types";
import { useStore } from "../store/store";
import { Sidebar } from "./Sidebar";

const row = (name: string, jobs: string[]): ChatRow =>
  ({ name, title: name, path: `/x/${name}.md`, updated_at: "", when: "", id: null, jobs, pinned: false });

describe("the sidebar", () => {
  it("marks the chats whose jobs are running", () => {
    useStore.setState({ chats: [row("Invented research", ["job-1"]), row("Invented plan", ["job-0"])], running: ["job-1"] });
    render(<Sidebar />);
    expect(screen.getAllByLabelText("A job from this chat is running")).toHaveLength(1);
    expect(screen.getByRole("button", { name: /Invented research/ })).toContainElement(
      screen.getByLabelText("A job from this chat is running"),
    );
  });

  it("deletes a chat from its own cross, with no confirmation", () => {
    const deleteChat = vi.fn(async () => undefined);
    useStore.setState({ chats: [row("Invented research", []), row("Invented plan", [])], running: [], deleteChat });
    render(<Sidebar />);
    const crosses = screen.getAllByRole("button", { name: "Delete this chat" });
    expect(crosses).toHaveLength(2);
    fireEvent.click(crosses[1]);
    expect(deleteChat).toHaveBeenCalledWith("Invented plan");
  });

  it("marks a starred chat, and stars one or takes its star off from its own button", () => {
    const starChat = vi.fn(async () => undefined);
    useStore.setState({ chats: [{ ...row("Invented research", []), pinned: true }, row("Invented plan", [])], running: [], starChat });
    render(<Sidebar />);
    expect(screen.getByRole("button", { name: /Invented research/ })).toContainElement(screen.getByLabelText("Starred"));
    fireEvent.click(screen.getByRole("button", { name: "Take this chat's star off" }));
    expect(starChat).toHaveBeenCalledWith("Invented research", false);
    fireEvent.click(screen.getByRole("button", { name: "Star this chat" }));
    expect(starChat).toHaveBeenCalledWith("Invented plan", true);
  });

  it("counts what's new in the Hub, with a dot while there is any", () => {
    const hub = (unseen: number, waiting: number, alerts: number) => {
      useStore.setState({ chats: [], running: [], counts: { type: "counts", active: 2, running: [], scheduled: 0, waiting, unseen, alerts, crews_ready: 1 } });
      const { unmount } = render(<Sidebar />);
      const out = [screen.getByRole("button", { name: /^Hub/ }).textContent?.trim(), !!screen.queryByLabelText("Something new")];
      unmount();
      return out;
    };
    expect(hub(0, 0, 0)).toEqual(["Hub", false]);
    expect(hub(1, 1, 1)).toEqual(["Hub (3)", true]);
    useStore.setState({ counts: null });
  });
});
