// The conversation keeps its latest line in view as the input box grows or shrinks.
import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { newConversation, type Conversation as C } from "../store/conversation";
import { useStore } from "../store/store";
import { Conversation } from "./Conversation";

let resized: (() => void) | null = null;

class FakeResizeObserver {
  constructor(cb: () => void) {
    resized = cb;
  }
  observe() {}
  disconnect() {}
}

function sized(el: HTMLElement, box: { scrollHeight: number; clientHeight: number }) {
  Object.defineProperty(el, "scrollHeight", { configurable: true, get: () => box.scrollHeight });
  Object.defineProperty(el, "clientHeight", { configurable: true, get: () => box.clientHeight });
}

afterEach(() => {
  vi.unstubAllGlobals();
  resized = null;
});

describe("the conversation", () => {
  it("stays at its end when the input box grows, unless you scrolled back", () => {
    vi.stubGlobal("ResizeObserver", FakeResizeObserver);
    const { container } = render(<Conversation conversation={newConversation("s")} />);
    const page = container.querySelector(".page") as HTMLElement;
    const box = { scrollHeight: 1000, clientHeight: 600 };
    sized(page, box);
    page.scrollTop = 400; // at the end
    page.dispatchEvent(new Event("scroll"));

    box.clientHeight = 480; // a long message: the input grew, the conversation's box shrank
    resized!();
    expect(page.scrollTop).toBe(1000); // the browser clamps this to the new end: 520

    page.scrollTop = 100; // scrolled back to read
    page.dispatchEvent(new Event("scroll"));
    box.clientHeight = 600; // the input shrank after sending
    resized!();
    expect(page.scrollTop).toBe(100);
  });

  it("scrolls to a question's card, though it takes the place of the line that led up to it", () => {
    const lead = { key: "s1", kind: "lead" as const, text: "I can brief it.", leadIn: true };
    const card = { key: "s2", kind: "question" as const, id: "q1", title: "Shall we start?", text: lead.text, items: [],
      plain: false, answers: [{ label: "Yes", value: true }] };
    const { container, rerender } = render(<Conversation conversation={newConversation("s", "chat", [lead])} />);
    const page = container.querySelector(".page") as HTMLElement;
    sized(page, { scrollHeight: 1000, clientHeight: 600 });
    rerender(<Conversation conversation={newConversation("s", "chat", [card])} />);
    expect(page.scrollTop).toBe(1000);
  });

  it("stays at its end when a job's handover loads in its place, unless you scrolled back", async () => {
    for (const [from, to] of [[400, 1120], [100, 100]]) {
      let answer = (_: unknown) => {};
      const get = () => new Promise((r) => (answer = r));
      useStore.setState({ api: { get, post: async () => ({}) } as never });
      const line = { key: "r", kind: "livereport" as const, jobId: "j1" };
      const { container, findByRole, unmount } = render(<Conversation conversation={newConversation("s", "chat", [line])} />);
      const page = container.querySelector(".page") as HTMLElement;
      const box = { scrollHeight: 1000, clientHeight: 600 };
      sized(page, box);
      page.scrollTop = from;
      page.dispatchEvent(new Event("scroll"));
      box.scrollHeight = 1120; // the card is taller than "Opening the handover…"
      answer({ job_id: "j1", name: "Emails", report: "## Summary\nSorted." });
      await findByRole("button", { name: "See the handover for Emails" });
      expect(page.scrollTop).toBe(to);
      unmount();
    }
  });

  // A page whose height the test sets, scrolled (by you) to `top`.
  function reading(c: C, top: number) {
    const { container, rerender } = render(<Conversation conversation={c} />);
    const page = container.querySelector(".page") as HTMLElement;
    const box = { scrollHeight: 1000, clientHeight: 600 };
    sized(page, box);
    const scroll = (to: number) => {
      page.scrollTop = to;
      page.dispatchEvent(new Event("scroll"));
    };
    scroll(400); // at the end
    if (top !== 400) scroll(top);
    const show = (next: C, height: number) => {
      box.scrollHeight = height;
      rerender(<Conversation conversation={next} />);
      return page.scrollTop;
    };
    return { show, scroll };
  }
  const now = { type: "live" as const, phase: "writing", started: 0, tokens: 0, estimated: false, text: "", thinking: "", tool: "", tool_args: "" };
  const lead = (key: string, text: string) => ({ key, kind: "lead" as const, text, streamed: true });
  const step = (key: string) => ({ key, kind: "progress" as const, text: "Writing a file" });
  const chat = (lines: C["lines"], text = ""): C => ({ ...newConversation("s", "chat", lines), state: "working", now: { ...now, text } });

  it("never moves once you've scrolled back: not as a reply streams, is finished, or at each step", () => {
    const { show } = reading(chat([], "Fresh"), 370); // only a little way back
    expect(show(chat([], "Fresh bread"), 1100)).toBe(370);
    expect(show(chat([lead("s1", "Fresh bread.")]), 1100)).toBe(370);
    expect(show(chat([lead("s1", "Fresh bread."), step("s2")]), 1140)).toBe(370);
    expect(show(chat([lead("s1", "Fresh bread."), step("s2")], "Next"), 1200)).toBe(370);
    expect(show(chat([lead("s1", "Fresh bread."), step("s2"), step("s3")]), 1240)).toBe(370);
  });

  it("follows again when the bigger box closes and leaves you at the end", () => {
    const { container, rerender } = render(<Conversation conversation={chat([lead("a", "One.")])} />);
    const page = container.querySelector(".page") as HTMLElement;
    const box = { scrollHeight: 1400, clientHeight: 600 };
    sized(page, box);
    page.scrollTop = 800; // the end, with the bigger box's room
    page.dispatchEvent(new Event("scroll"));
    page.scrollTop = 600; // read back a little
    page.dispatchEvent(new Event("scroll"));
    box.scrollHeight = 1000; // the box closes: its room goes, and the browser brings you to the new end
    page.scrollTop = 400;
    page.dispatchEvent(new Event("scroll"));
    box.scrollHeight = 1100;
    rerender(<Conversation conversation={chat([lead("a", "One."), lead("b", "Two.")])} />);
    expect(page.scrollTop).toBe(1100);
  });

  it("never gets shorter than where you're looking, and lets go of the room when you send a message", () => {
    const { container, rerender } = render(<Conversation conversation={chat([lead("a", "One.")])} />);
    const page = container.querySelector(".page") as HTMLElement;
    const talk = container.querySelector(".talk") as HTMLElement;
    const box = { scrollHeight: 1000, clientHeight: 600 };
    sized(page, box);
    const scroll = (top: number) => {
      page.scrollTop = top;
      page.dispatchEvent(new Event("scroll"));
    };
    scroll(400); // the end
    expect(talk.style.minHeight).toBe("1000px");
    scroll(250); // read back: only as much as you can see is held
    expect(talk.style.minHeight).toBe("850px");
    scroll(420); // bounced past the end: no longer than it was
    expect(talk.style.minHeight).toBe("1000px");
    const mine = { key: "local-1", kind: "you" as const, text: "Go." };
    box.scrollHeight = 900;
    rerender(<Conversation conversation={chat([lead("a", "One."), mine])} />);
    expect(talk.style.minHeight).not.toBe("1000px");
  });

  it("keeps the line you're reading in place when one above it changes height", () => {
    const { container, rerender } = render(<Conversation conversation={chat([lead("a", "One."), lead("b", "Two.")])} />);
    const page = container.querySelector(".page") as HTMLElement;
    sized(page, { scrollHeight: 2000, clientHeight: 600 });
    let at = 300;
    const [above, reading] = Array.from(container.querySelector(".lines")!.children) as HTMLElement[];
    Object.defineProperty(above, "offsetHeight", { configurable: true, get: () => at });
    Object.defineProperty(reading, "offsetTop", { configurable: true, get: () => at });
    Object.defineProperty(reading, "offsetHeight", { configurable: true, get: () => 900 });
    page.scrollTop = 1000;
    page.dispatchEvent(new Event("scroll"));
    page.scrollTop = 500;
    page.dispatchEvent(new Event("scroll"));
    at = 340; // the line above grew by 40
    rerender(<Conversation conversation={chat([lead("a", "One, and more."), lead("b", "Two.")])} />);
    expect(page.scrollTop).toBe(540);
  });

  it("takes in your scrolling even before the browser reports it", () => {
    const { container, rerender } = render(<Conversation conversation={chat([])} />);
    const page = container.querySelector(".page") as HTMLElement;
    sized(page, { scrollHeight: 1000, clientHeight: 600 });
    page.scrollTop = 400;
    page.dispatchEvent(new Event("scroll"));
    page.scrollTop = 200; // no event yet
    rerender(<Conversation conversation={chat([step("s1")])} />);
    expect(page.scrollTop).toBe(200);
  });

  it("follows a reply down as it streams, and again once you're back at the end or send a message", () => {
    const { show, scroll } = reading(chat([], "Fresh"), 400);
    expect(show(chat([], "Fresh bread"), 1100)).toBe(1100);
    scroll(100);
    expect(show(chat([step("s1")]), 1140)).toBe(100);
    scroll(510); // stopped a line short of the end, to read: not moved the rest of the way
    expect(show(chat([step("s1")]), 1140)).toBe(510);
    scroll(536); // at the end, near enough
    expect(show(chat([step("s1"), step("s2")]), 1180)).toBe(1180);
    scroll(100);
    expect(show(chat([step("s1"), step("s2"), { key: "local-1", kind: "you", text: "Thanks" }]), 1240)).toBe(1240);
  });
});
