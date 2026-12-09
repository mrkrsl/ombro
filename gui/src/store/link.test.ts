// When serve can't be reached (restarting after an update, switched off, moved): a calm notice that
// changes as time passes, never the browser's "Load failed" on the page, and everything loads again
// once it's back.
import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type FakeSocket = {
  onopen: (() => void) | null;
  onclose: unknown;
  onmessage: unknown;
  readyState: number;
  close: () => void;
  send: (s: string) => void;
  /** Close it as serve going away would. */
  drop: () => void;
  /** What the app wrote to it, and a message from serve. */
  sent: string[];
  say: (m: unknown) => void;
};

const fake = vi.hoisted(() => ({
  up: false, // whether serve answers: a new socket opens, or closes at once
  sockets: [] as FakeSocket[],
  get: (async () => ({})) as (path: string) => Promise<unknown>,
  post: (async () => ({})) as (path: string, body?: unknown) => Promise<unknown>,
  remote: false,
}));

vi.mock("../api/serve", async (real) => {
  const actual = await real<typeof import("../api/serve")>();
  return {
    ...actual,
    handshake: async () => ({ port: 1, token: "t", remote: fake.remote }),
    client: () => ({ get: (p: string) => fake.get(p), post: (p: string, b?: unknown) => fake.post(p, b) }),
    events: (_hs: unknown, on: (m: unknown) => void, onClose: (why: string) => void) => {
      const sent: string[] = [];
      const ws: FakeSocket = {
        onopen: null,
        onclose: null,
        onmessage: null,
        readyState: 0,
        close: () => undefined,
        send: (t: string) => void sent.push(t),
        drop: () => onClose("closed (1006)"),
        sent,
        say: (m: unknown) => on(m),
      };
      fake.sockets.push(ws);
      setTimeout(() => {
        if (fake.up) {
          ws.readyState = 1;
          ws.onopen?.();
        } else onClose("closed (1006)");
      }, 0);
      return ws as unknown as WebSocket;
    },
  };
});

import { Unreachable } from "../api/serve";
import { DOWN_MS, linkAfter, retryAfter, SLOW_MS, useStore } from "./store";
import { newConversation } from "./conversation";

const lostToast = () => useStore.getState().toasts.find((t) => t.id === "lost");
const notice = () => useStore.getState().toasts.find((t) => t.id === "notice");

beforeEach(() => {
  vi.useFakeTimers();
  fake.up = true;
  fake.remote = false;
  fake.get = async (path) => (path === "/setup" ? { needed: null } : path === "/chats" ? [] : path === "/hello" ? { heartbeat: true } : null);
  fake.post = async () => ({});
});
afterEach(() => vi.useRealTimers());

describe("how long it has been lost", () => {
  it("reconnects quietly, then says it may be restarting, then that it's down", () => {
    expect(linkAfter(0)).toBe("reconnecting");
    expect(linkAfter(SLOW_MS)).toBe("slow");
    expect(linkAfter(DOWN_MS)).toBe("down");
    expect(retryAfter(0)).toBe(1000);
    expect(retryAfter(DOWN_MS)).toBe(10_000);
  });
});

describe("the link to serve", () => {
  it("is lost, says so calmly as time passes, and on coming back loads everything again", async () => {
    await act(async () => {
      await useStore.getState().attach();
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(useStore.getState().loaded).toBe(true);
    expect(useStore.getState().status).toBe("connected");
    const reloads = useStore.getState().reloads;

    // serve goes (an update): the socket closes, and new ones close too.
    fake.up = false;
    act(() => fake.sockets.at(-1)!.drop());
    expect(useStore.getState().link).toBe("reconnecting");
    expect(lostToast()).toMatchObject({ text: "Reconnecting to Ombro…", busy: true, tone: "info" });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(SLOW_MS + 1000);
    });
    expect(useStore.getState().link).toBe("slow");
    expect(lostToast()?.text).toMatch(/may be updating or restarting/);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(DOWN_MS);
    });
    expect(useStore.getState().link).toBe("down");
    expect(lostToast()?.busy).toBeFalsy();
    expect(lostToast()?.action?.label).toBe("Try now");
    expect(lostToast()?.tone).toBe("info"); // never red

    // It comes back: the next try opens, the notice goes, and pages load again.
    fake.up = true;
    for (let i = 0; i < 40 && useStore.getState().status !== "connected"; i++) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(500);
      });
    }
    expect(useStore.getState().status).toBe("connected");
    expect(useStore.getState().link).toBe("ok");
    expect(lostToast()).toBeUndefined();
    expect(useStore.getState().toasts.find((t) => t.id === "back")?.text).toBe("Reconnected to Ombro.");
    expect(useStore.getState().reloads).toBe(reloads + 1);
  });

  it("checks a server again when it's back, and stops if it was changed to one this app can't use", async () => {
    useStore.setState({ remote: true, toasts: [] });
    fake.up = false;
    act(() => fake.sockets.at(-1)!.drop());
    expect(lostToast()?.text).toBe("Reconnecting to the server…");
    fake.get = async (path) => (path === "/hello" ? { version: "9.0.0", protocol: 99 } : null);
    fake.up = true;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1500);
    });
    expect(useStore.getState().status).toBe("failed");
    expect(useStore.getState().problem).not.toBe("");
    expect(lostToast()).toBeUndefined();
    useStore.setState({ status: "connected", remote: false });
  });
});

describe("a call that gets no answer", () => {
  it("shows no problem on the page for a load, and a calm notice for something you did", () => {
    useStore.setState({ toasts: [], remote: true });
    act(() => useStore.getState().fail(new Unreachable(), true));
    expect(notice()).toBeUndefined();
    act(() => useStore.getState().fail(new Unreachable()));
    expect(notice()?.tone).toBe("info");
    expect(notice()?.text).toMatch(/server can't be reached just now/);
    expect(notice()?.text).not.toMatch(/Load failed/);
  });

  it("puts a message that never got there back in the message box", async () => {
    vi.useRealTimers();
    fake.post = async () => {
      throw new Unreachable();
    };
    useStore.setState({
      api: { get: (p: string) => fake.get(p), post: (p: string, b?: unknown) => fake.post(p, b) } as never,
      conversations: { s1: newConversation("s1") },
      current: "s1",
      toasts: [],
      returned: "",
      remote: false,
    });
    await useStore.getState().send("Plan the garden");
    expect(useStore.getState().returned).toBe("Plan the garden");
    expect(useStore.getState().conversations.s1.lines.some((l) => l.kind === "you")).toBe(false);
    expect(notice()?.text).toMatch(/^Not sent/);
    expect(notice()?.tone).toBe("info");
  });
});


describe("the heartbeat", () => {
  const COUNTS = { type: "counts", active: 0, running: [], scheduled: 0, waiting: 0, unseen: 1, crews_ready: 1 };
  const last = () => fake.sockets[fake.sockets.length - 1];
  const pings = (ws: FakeSocket) => ws.sent.filter((t) => JSON.parse(t).type === "ping").length;

  async function connected() {
    await act(async () => {
      await useStore.getState().attach();
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(useStore.getState().status).toBe("connected");
    return last();
  }

  it("finds a socket that went quiet while the Mac slept, and connects again", async () => {
    const ws = await connected();
    const before = fake.sockets.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(pings(ws)).toBe(1);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000); // no word back
    });
    expect(useStore.getState().status).toBe("lost");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_100); // the first retry, and its socket opening
    });
    expect(fake.sockets.length).toBeGreaterThan(before);
    expect(useStore.getState().status).toBe("connected");
  });

  it("keeps a socket that answers, and takes the counts it answers with", async () => {
    const ws = await connected();
    const before = fake.sockets.length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
      ws.say(COUNTS);
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(fake.sockets.length).toBe(before);
    expect(useStore.getState().counts?.unseen).toBe(1);
    expect(useStore.getState().status).toBe("connected");
  });

  it("leaves an older server, which doesn't answer pings, to its socket alone", async () => {
    const said = fake.get;
    fake.get = async (path) => (path === "/hello" ? {} : said(path)); // says nothing of a heartbeat
    const ws = await connected();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(45_000);
    });
    expect(pings(ws)).toBe(0);
    expect(useStore.getState().status).toBe("connected");
  });
});
