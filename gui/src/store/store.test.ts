// A new chat is listed from its first message, and clicking it again goes back to the live session.
import { describe, expect, it, vi } from "vitest";
import type { Client } from "../api/serve";
import type { ServerMessage } from "../api/types";
import { addLocal, newConversation } from "./conversation";
import { useStore } from "./store";

describe("a new chat whose Lead is still answering", () => {
  it("joins the list when serve says it is saved, and clicking it goes back to the same session", async () => {
    const row = { name: "invented-garden-survey-20261119-1300", title: "Invented garden survey" };
    const get = vi.fn(async (path: string) => (path === "/chats" ? [row] : { chat: row.name, title: row.title }));
    const post = vi.fn(async () => ({ session: { id: "other" } }));
    useStore.setState({
      api: { get, post } as unknown as Client,
      conversations: { s1: { ...newConversation("s1"), state: "working" } },
      current: "s1",
      chats: [],
      chatOn: null,
      screen: "chat",
    });

    useStore.getState().receive({ type: "chat_saved", session: "s1", seq: 3, chat: row.name } as ServerMessage);
    expect(useStore.getState().chatOn).toBe(row.name);
    await vi.waitFor(() => expect(useStore.getState().chats).toEqual([row]));

    useStore.setState({ current: null, screen: "hub" }); // looked at something else meanwhile
    await useStore.getState().openChat(row.name);
    expect(useStore.getState().current).toBe("s1"); // the live session, not a second one on the same file
    expect(post).not.toHaveBeenCalled();
  });
});

describe("answering a question from its card", () => {
  const question = { type: "question", session: "s1", seq: 1, id: "q1", prompt: "", field: { name: "go", label: "Go ahead?",
    kind: "yesno", default: true, options: [], required: false, pattern: null, invalid: "", help: "", multiline: false, other: "", mode: "" } };
  function open(post: () => Promise<unknown>) {
    useStore.setState({ api: { post, get: vi.fn(async () => ({})) } as unknown as Client, conversations: { s1: newConversation("s1") },
      current: "s1", welcome: false, attached: [] });
    useStore.getState().receive(question as ServerMessage);
  }
  const lines = () => useStore.getState().conversations.s1.lines;

  it("shows the answer on the card, with no message of yours; typed, your words stay yours", async () => {
    const post = vi.fn(async () => ({}));
    open(post);
    await useStore.getState().answer(true, "Yes", "q1");
    expect(post).toHaveBeenCalledWith("/sessions/s1/answer", { id: "q1", value: true });
    expect(lines()).toMatchObject([{ kind: "question", picked: "Yes" }]);
    open(post);
    await useStore.getState().answer("yes");
    expect(lines()).toMatchObject([{ kind: "question" }, { kind: "you", text: "yes" }]);
  });

  it("gives the buttons back when the answer doesn't get there, and ignores another question's card", async () => {
    const post = vi.fn(async () => { throw new Error("Invented failure"); });
    open(post);
    await useStore.getState().answer(true, "Yes", "an older question");
    expect(post).not.toHaveBeenCalled();
    await useStore.getState().answer(true, "Yes", "q1");
    expect((lines()[0] as { picked?: string }).picked).toBeUndefined();
  });
});

describe("reopening a long saved chat", () => {
  it("shows it all at once when serve has sent the whole of it, with what you sent meanwhile", async () => {
    const post = vi.fn(async () => ({ session: { id: "r1", kind: "chat" } }));
    useStore.setState({ api: { post, get: vi.fn(async () => ({})) } as unknown as Client, conversations: {}, chats: [], current: null });
    await useStore.getState().openChat("invented-long-chat");
    const say = (m: object, seq: number) => useStore.getState().receive({ session: "r1", seq, ...m } as unknown as ServerMessage);
    const c = () => useStore.getState().conversations.r1;
    const seen = new Set<unknown>();
    const stop = useStore.subscribe(() => seen.add(c()));
    say({ type: "session", state: "working", kind: "chat" }, 1);
    say({ type: "event", event: { type: "cleared" } }, 2);
    for (let i = 0; i < 50; i++) say({ type: "event", event: { type: "past", who: i % 2 ? "lead" : "you", text: `Turn ${i}` } }, 3 + i);
    expect(c()).toMatchObject({ lines: [], seq: 0, state: "working" }); // sent again from the start if the link is lost
    // Lost and sent again from the start: nothing twice.
    say({ type: "event", event: { type: "past", who: "you", text: "Turn 0" } }, 3);
    useStore.setState((s) => ({ conversations: { r1: addLocal(s.conversations.r1, "you", "And another thing") } }));
    say({ type: "session", state: "idle", kind: "chat" }, 53);
    stop();
    expect(c()).toMatchObject({ seq: 53, state: "idle" });
    expect(c().lines).toHaveLength(51);
    expect(c().lines.slice(-2)).toMatchObject([{ kind: "lead", text: "Turn 49", past: true }, { text: "And another thing" }]);
    expect(seen.size).toBeLessThanOrEqual(3); // working, your message, the whole chat: not one per line
    // From then on, live as ever.
    say({ type: "event", event: { type: "lead", text: "A new reply" } }, 54);
    expect(c().lines.at(-1)).toMatchObject({ kind: "lead", text: "A new reply" });
  });
});
