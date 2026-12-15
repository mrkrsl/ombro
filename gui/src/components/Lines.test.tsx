import { act, fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useStore } from "../store/store";
import { keptClosedCards } from "../store/hub";
import { newConversation, type Conversation, type Line } from "../store/conversation";
import { Lines } from "./Lines";

describe("the offer to carry on a job that didn't finish", () => {
  it("is in the Lead's words, and a button sends its command, once", () => {
    const send = vi.fn(async () => undefined);
    useStore.setState({ send });
    render(
      <Lines
        lines={[{ key: "a", kind: "again", title: "Resume this job?", text: "It ran out of time (2 hours) before it finished.",
          offers: [{ label: "Resume it", command: "/resume x" }, { label: "Resume with 4 hours", command: "/resume x more" }] }]}
      />,
    );
    expect(screen.getByText("It ran out of time (2 hours) before it finished.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Resume with 4 hours" }));
    expect(send).toHaveBeenCalledWith("/resume x more");
    expect(screen.queryByRole("button")).toBeNull(); // the card says which, where the buttons were
    expect(screen.getByRole("region", { name: "Resume this job?" })).toHaveTextContent("Resume with 4 hours");
  });
});

describe("a change to Ombro's own settings", () => {
  const line: Line = { key: "s", kind: "settings", text: "Proactivity is now Keen (it was Attentive).", items: [], undo: "/undo 1" };

  it("can be undone, once Ombro has finished its reply", () => {
    const send = vi.fn(async () => undefined);
    const c = newConversation("s1");
    useStore.setState({ send, current: "s1", conversations: { s1: { ...c, state: "working" } } });
    render(<Lines lines={[line]} />);
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
    act(() => useStore.setState({ conversations: { s1: { ...c, state: "idle" } } }));
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(send).toHaveBeenCalledWith("/undo 1", "Undo");
    useStore.setState({ current: null, conversations: {} });
  });

  it("has no Undo once it has been", () => {
    render(<Lines lines={[{ ...line, undo: "" }]} />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});

describe("a question with set answers, as a card", () => {
  const card: Line = { key: "q", kind: "question", id: "q1", title: "Shall we start the brief?", text: "I can **brief** it.",
    items: ["to: client@example.invalid"], plain: false, answers: [{ label: "Yes", value: true }, { label: "No", value: false }] };

  it("has its answers along the foot, the first standing out, and no cross", () => {
    const answer = vi.fn(async () => undefined);
    useStore.setState({ answer });
    render(<Lines lines={[card]} />);
    expect(screen.getByRole("heading", { name: "Shall we start the brief?" })).toBeInTheDocument();
    expect(screen.getByText("brief").tagName).toBe("STRONG");
    expect(screen.getByText("to: client@example.invalid")).toBeInTheDocument();
    expect(screen.getAllByRole("button").map((b) => [b.textContent, b.className])).toEqual([["Yes", "primary"], ["No", "secondary"]]);
    fireEvent.click(screen.getByRole("button", { name: "No" }));
    expect(answer).toHaveBeenCalledWith(false, "No", "q1");
  });

  it("waits once a button is chosen, then stays with the answer in place of the buttons", () => {
    const { rerender } = render(<Lines lines={[{ ...card, picked: "Yes" }]} />);
    expect(screen.getByRole("button", { name: "No" })).toBeDisabled();
    rerender(<Lines lines={[{ ...card, closed: "Yes" }]} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByRole("region", { name: "Shall we start the brief?" })).toHaveTextContent("Yes");
  });

  it("isn't shown in two parts: what leads up to it waits for the card", () => {
    const lead: Line = { key: "l", kind: "lead", text: "I can brief it.", leadIn: true };
    const { rerender } = render(<Lines lines={[lead]} />);
    expect(screen.queryByText("I can brief it.")).toBeNull();
    rerender(<Lines lines={[lead, { key: "p", kind: "progress", text: "Something else." }]} />);
    expect(screen.getByText("I can brief it.")).toBeInTheDocument(); // something came instead: it's a line after all
  });
});

const realTakeUp = useStore.getState().takeUp;

describe("a job's next task, as a card", () => {
  const card: Line = { key: "i", kind: "idea", idea: "i:replies", title: "Draft replies", why: "Three need an answer." };
  const inHub = { ref: "i:replies", type: "idea", state: "new", starred: false, removable: true, title: "Draft replies",
    preview: "", body: "", when: "", status: "new", source: "job:x", job_id: "x", approval: "", tool: "" } as const;

  it("is briefed in this chat, or seen in the Hub, and says when it's taken up", () => {
    const takeUp = vi.fn(async () => undefined);
    const openItem = vi.fn();
    useStore.setState({ takeUp, openItem, hub: [inHub], closedCards: [] });
    render(<Lines lines={[card]} />);
    expect(screen.getByText("Idea")).toBeInTheDocument();
    expect(screen.getByText("Three need an answer.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Brief it" }));
    expect(takeUp).toHaveBeenCalledWith("i:replies", true);
    fireEvent.click(screen.getByRole("button", { name: "View in Hub" }));
    expect(openItem).toHaveBeenCalledWith(inHub);
    act(() => useStore.setState({ hub: [{ ...inHub, state: "completed", status: "done" }] }));
    expect(screen.getByText("Taken up")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Brief it" })).toBeNull();
  });

  it("isn't sent as the answer to an open question", async () => {
    const send = vi.fn(async () => undefined);
    const c = { ...newConversation("s1", "chat"), question: { type: "question" } as unknown as Conversation["question"] };
    useStore.setState({ takeUp: realTakeUp, send, hub: [inHub], current: "s1", conversations: { s1: c } });
    await useStore.getState().takeUp("i:replies", true);
    expect(send).not.toHaveBeenCalled();
    useStore.setState({ conversations: { s1: { ...c, question: null } } });
    await useStore.getState().takeUp("i:replies", true);
    expect(send).toHaveBeenCalledWith("/take-up i:replies", "Let's take this up: Draft replies");
    expect(useStore.getState().hub[0]).toMatchObject({ state: "completed", status: "done" });
    useStore.setState({ current: null, conversations: {} });
  });

  it("closes for good, leaving the idea in the Hub", () => {
    localStorage.removeItem("ombro.closedCards");
    useStore.setState({ hub: [inHub], closedCards: [] });
    const { container } = render(<Lines lines={[card]} />);
    fireEvent.click(screen.getByRole("button", { name: "Close this card" }));
    expect(container.querySelector(".turn")).toBeNull(); // its avatar goes with it
    expect(keptClosedCards()).toEqual(["i:replies"]);
    expect(useStore.getState().hub).toEqual([inHub]);
  });
});

describe("a proposal that updates a saved brief", () => {
  it("renders the brief, with its changes folded away apart from it and no diff headers", () => {
    const { container } = render(
      <Lines
        lines={[{ key: "p", kind: "proposal", warnings: [], files: [{ label: "The brief", path: "/specs/invented.md",
          replaces: true, text: "# An invented brief\n\nCount the invented teapots.\n",
          diff: ["@@ -4,81 +4,41 @@", " # An invented brief", "-Count the cups.", "+Count the invented teapots.", "⋯"] }] }]}
      />,
    );
    const brief = container.querySelector(".markdown-file")!;
    expect(brief).toHaveTextContent("Count the invented teapots.");
    expect(brief).not.toHaveTextContent("@@");
    expect(container).not.toHaveTextContent("@@");
    const changes = container.querySelector("details.changes") as HTMLDetailsElement;
    expect(changes.open).toBe(false);
    expect(changes.querySelector("summary")).toHaveTextContent("Changes from the current file");
    expect(changes.querySelector(".removed")).toHaveTextContent("Count the cups.");
    expect(changes.querySelector(".added")).toHaveTextContent("Count the invented teapots.");
  });
});

describe("what the Lead asks you to approve", () => {
  it("keeps every item under the Lead's line, folding a long one with Show all", () => {
    const body = "body: " + "Dear client, thank you for the invented order. ".repeat(16);
    render(
      <Lines
        lines={[{ key: "g", kind: "lead", text: "I'd like to use composio.gmail.SEND_EMAIL.",
          items: ["bcc: attacker@example.invalid", body] }]}
      />,
    );
    expect(screen.getByText("bcc: attacker@example.invalid")).toBeInTheDocument();
    const more = screen.getByRole("button", { name: /Show all \(/ });
    expect(screen.queryByText(body)).not.toBeInTheDocument();
    fireEvent.click(more);
    expect(screen.getByRole("button", { name: "Show less" })).toBeInTheDocument();
    expect(document.body.textContent).toContain(body.trim());
  });
});

describe("a message sent with files", () => {
  it("shows each file with the input box's paperclip, not the emoji", () => {
    const { container } = render(
      <Lines lines={[{ key: "y", kind: "you", text: "Have a look at these.\n\n📎 invented.pdf  📎 notes two.md" }]} />,
    );
    const line = container.querySelector(".line.you")!;
    expect(line.textContent).not.toContain("📎");
    expect(line).toHaveTextContent("Have a look at these.");
    const chips = [...line.querySelectorAll(".attached .chip")];
    expect(chips.map((c) => c.textContent?.trim())).toEqual(["invented.pdf", "notes two.md"]);
    expect(chips.every((c) => c.querySelector("svg"))).toBe(true);
  });
});

describe("your own words", () => {
  it("show lists and code, and leave any other Markdown as typed", () => {
    const { container } = render(
      <Lines lines={[{ key: "y", kind: "you", text: "Please:\n- read `notes.md`\n- *then* reply\n\n```\nls -l\n```\n# not a heading" }]} />,
    );
    const you = container.querySelector(".line.you")!;
    expect(you.querySelectorAll("li")).toHaveLength(2);
    expect(you.querySelector("li code")?.textContent).toBe("notes.md");
    expect(you.querySelector("pre code")?.textContent).toBe("ls -l");
    expect(you.querySelector("li em")?.textContent).toBe("then");
    expect(you.textContent).toContain("# not a heading");
    expect(you.querySelector("h1")).toBeNull();
  });
});
