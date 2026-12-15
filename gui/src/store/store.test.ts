// A new chat is listed from its first message, and clicking it again goes back to the live session.
import { describe, expect, it, vi } from "vitest";
import type { Client } from "../api/serve";
import type { ServerMessage } from "../api/types";
import { newConversation } from "./conversation";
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
