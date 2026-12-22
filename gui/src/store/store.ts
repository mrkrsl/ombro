// The one client-side store: fed by serve's socket and HTTP replies. Screens read it
// and call its actions; nothing else talks to serve.

import { create } from "zustand";
import { ApiError, client, events, handshake, inTauri, unreachable, type Attachment, type Client, type ServerMessage } from "../api/serve";
import type {
  ApprovalRow,
  HubItem,
  HubPage,
  Brief,
  ChatRow,
  CircleView,
  CommandView,
  CountsMessage,
  InputReply,
  JobNow,
  JobRow,
  ModelList,
  Preferences,
  Report,
  ScheduleRow,
  SchedulerState,
  SessionView,
  SpecRow,
  Summary,
} from "../api/types";
import { hubTitle, keepClosedCard, keepHubPrefs, keptClosedCards, keptHubPrefs, type HubFilter, type HubPrefs } from "./hub";
import { bringForward, isMac, notify, openFile, openLink, revealFile } from "../platform";
import { readCopy, saveCopy, saveFolder } from "../copies";
import { behind, PROTOCOL, startConnection, tooOld, whereNow, type Where } from "../where";
import { SHORTCUTS, shortcutText } from "../shortcuts";
import { keepSizes, keptSizes, type Sizes } from "../components/Splitter";
import { addLocal, apply, pick, splitReport, newConversation, opening, type Conversation } from "./conversation";

const MAX_ATTACH_BYTES = 150 * 1024 * 1024; // the most serve takes for one file: attachments.MAX_BYTES

/** A toast, in the window's corner. Timed (`ms`), dismissable, both, or neither: a persistent one
 *  (such as "Reconnecting…") stays until whatever showed it takes it away. One per id: showing an
 *  id again replaces it. */
export type Toast = {
  id: string;
  text: string;
  tone: "info" | "error";
  dismissable: boolean;
  ms?: number;
  /** A button on it, such as "Install and restart". */
  action?: { label: string; run: () => void };
  /** A second button, after it. */
  also?: { label: string; run: () => void };
  /** Something under way (reconnecting): a turning ring in place of the dot. */
  busy?: boolean;
};
/** How long a notice stays. A problem stays until it's dismissed, or the next thing you do. */
export const NOTICE_MS = 6000;
/** How long "Restarting…" shows before the app restarts, so the switch doesn't look like a crash. */
export const RESTART_PAUSE_MS = 900;

/** The link to serve: fine; just lost (it is probably restarting, as after an update); lost a while;
 * or lost long enough that it may not come back by itself (switched off, moved, stopped). Pages
 * keep what they show throughout, and load again once it's back. */
export type Link = "ok" | "reconnecting" | "slow" | "down";
export const SLOW_MS = 15_000;
export const DOWN_MS = 60_000;

/** How the link is, this long after it was lost. */
export function linkAfter(ms: number): Link {
  return ms < SLOW_MS ? "reconnecting" : ms < DOWN_MS ? "slow" : "down";
}

/** How long to wait before trying again, this long after it was lost: often at first, then less. */
export function retryAfter(ms: number): number {
  return ms < SLOW_MS ? 1000 : ms < DOWN_MS ? 3000 : 10_000;
}

/** What the window says about the link, with the buttons it offers once it's down. */
export function linkNotice(link: Link, remote: boolean, server: string): { text: string; busy: boolean } {
  const it = remote ? "the server" : "Ombro";
  if (link === "reconnecting") return { text: `Reconnecting to ${it}…`, busy: true };
  if (link === "slow") return { text: `Still reconnecting to ${it}. It may be updating or restarting.`, busy: true };
  if (remote) {
    return { text: `Can't reach ${server || "the server"}. It may be switched off, moved, or no longer running Ombro.`, busy: false };
  }
  return { text: "Ombro's engine has stopped and hasn't come back by itself.", busy: false };
}

/** Something you did that didn't happen because serve couldn't be reached. */
export function notDone(remote: boolean): string {
  return `${remote ? "The server" : "Ombro"} can't be reached just now, so that didn't go through. Try again once it's back.`;
}

/** How long a finished job's lines stay in the side panel's background work (they stay in its record). */
export const FEED_CLEAR_MS = 60_000;

// at: when the line came in (ms), shown in front of it in the side panel.
export type FeedLine = { key: number; jobId: string; name: string; line: string; status: string; at: number };

export type Screen = "home" | "chat" | "hub" | "scheduled" | "settings" | "report" | "brief" | "approval" | "alert";
/** A screen, or a part of the Hub by name: the menu bar, shortcuts and commands open those. */
export type Place = Screen | "jobs" | "approvals" | "alerts" | "ideas";
/** An item's own page, with the Hub's menu beside it. */
export const HUB_ITEM_SCREENS: Screen[] = ["report", "brief", "approval", "alert"];
export type Theme = "light" | "dark";
export type ThemeChoice = "auto" | "light" | "dark"; // auto: as the system
export type SettingsPage = "you" | "circle" | "crews" | "folders" | "tools" | "browser" | "skills" | "watching" | "memory" | "chat-apps" | "setup";
const SETTINGS_PAGES: SettingsPage[] = ["you", "circle", "crews", "folders", "tools", "browser", "skills", "watching", "memory", "chat-apps", "setup"];
/** Pages that were split or renamed, for a server that still names them. */
const OLD_PAGES: Record<string, SettingsPage> = { general: "setup" };

/** The screen a command names ("settings/crews"), with the Settings page it opens at, if any. */
export function screenFor(name: string): { screen: Place; page?: SettingsPage } {
  if (name.startsWith("settings")) {
    const named = name.split("/")[1] ?? "";
    const page = (OLD_PAGES[named] ?? named) as SettingsPage;
    return { screen: "settings", page: SETTINGS_PAGES.includes(page) ? page : undefined };
  }
  return { screen: name as Place };
}

type State = {
  status: "starting" | "choose" | "connected" | "lost" | "failed";
  /** How the link to serve is, while it's lost: see Link. */
  link: Link;
  /** Goes up each time the link comes back: pages that load their own views load them again. */
  reloads: number;
  /** A message that didn't reach serve, for the message box to take back. */
  returned: string;
  /** The first load (summary, chats, preferences, set-up) is in: until then the starting panel shows. */
  loaded: boolean;
  where: Where | null; // where Ombro runs (app only)
  problem: string;
  api: Client | null;
  summary: Summary | null;
  models: ModelList | null; // the model connections, to name models as the Crews page does
  chats: ChatRow[];
  commands: CommandView[];
  counts: CountsMessage | null;
  /** Your circle: folders, people and what's new; fetched again whenever serve says it changed. */
  circle: CircleView | null;
  /** Why Your circle couldn't load (a server without it says so), or "". */
  circleProblem: string;
  /** The version of Ombro serving this app, from /hello ("" when it didn't say). */
  serverVersion: string;
  setupNeeded: string | null;
  screen: Screen;
  screenArgs: string;
  current: string | null; // the session on screen
  conversations: Record<string, Conversation>;
  titles: Record<string, string>; // session id: the chat's title
  sidebar: boolean;
  theme: Theme;
  themeChoice: ThemeChoice;
  settingsPage: SettingsPage;
  toasts: Toast[]; // in the corner, newest last: notices, problems, "Reconnecting…"
  // The page a job or chat waits on, or a site being signed in to, shown here: with Done and what
  // closing it means, when signing in.
  live: { key: string; text: string; done?: () => void; cancel?: () => void } | null;
  restarting: boolean; // switching where Ombro runs: the app is about to restart
  chatOn: string | null; // the saved chat on screen, by name
  inspector: boolean;
  /** The job whose handover the side panel shows, picked from its message in the chat; null: the
   * chat's latest job. A job the chat starts after the pick shows in its place. */
  panelJob: string | null;
  /** When panelJob was picked (ms). */
  panelPickedAt: number;
  /** The side panel stays out of the way on the new chat screen, even when it is open (`inspector`)
   * for chats; this is true while you've asked for it there. Leaving the screen sets it back. */
  homePanel: boolean;
  /** The sidebar's width and the side panel's share of the rest, as dragged (kept on this computer). */
  sizes: Sizes;
  prefs: Preferences | null;
  feed: FeedLine[]; // every job's progress since the window opened, newest last
  jobs: JobRow[];
  approvals: ApprovalRow[];
  hub: HubItem[]; // everything the Hub lists, newest first
  hubFilter: HubFilter;
  hubPrefs: HubPrefs;
  schedules: ScheduleRow[];
  scheduler: SchedulerState | null; // whether the scheduler service is there to run them
  specs: SpecRow[];
  report: Report | null; // on the report page
  brief: Brief | null; // on the job details page: the brief a job ran from
  record: string | null; // and below it, the job's details: Ombro's record from its handover ("" if none yet)
  detailsFrom: Screen; // the screen the job details page goes back to
  attached: Attachment[]; // files waiting to go with the next message or answer
  attaching: number; // uploads under way
  opener: string | null; // after New from a chat you'd used: Ombro's line that it was saved, in place of the home screen
  welcome: boolean; // a fresh install: set-up's first question waits under the home screen
  running: string[]; // the jobs running now, by id: a chat that started one shows the ring in the sidebar
  jobNow: Record<string, JobNow>; // what each running job's step is doing right now, by job id
  remote: boolean; // serve is on another machine: its files come here as copies ("Save to this computer")
  copies: Record<string, string>; // a server file: where its copy is kept, under ~/Downloads/Ombro
};

type Actions = {
  start: () => Promise<void>;
  loadCircle: () => Promise<void>;
  attach: () => Promise<void>;
  connectNow: () => Promise<void>;
  refresh: () => Promise<void>;
  receive: (m: ServerMessage) => void;
  goHome: () => void;
  resumeSetup: () => void;
  show: (screen: Place, args?: string) => void;
  send: (text: string, as?: string) => Promise<void>; // `as`: what your line shows instead, for a button
  /** Answer the open question. `card`: from a button on this question's card, which shows the answer itself. */
  answer: (value: string | boolean, shown?: string, card?: string) => Promise<void>;
  interrupt: () => Promise<void>;
  /** Stop a crew member the Lead asked mid-chat; the chat carries on. */
  stopConsult: (id: string) => Promise<void>;
  doneEditing: () => Promise<void>;
  openChat: (name: string) => Promise<void>;
  /** Delete a chat from the list: the server moves it to the chats folder's Archive/, unchanged. */
  deleteChat: (name: string) => Promise<void>;
  /** Star a chat, which keeps it at the top of the list, or take its star off. */
  starChat: (name: string, starred: boolean) => Promise<void>;
  setMode: (mode: "Chat" | "Brief") => Promise<void>;
  toggleSidebar: () => void;
  toggleInspector: () => void;
  /** Open the side panel on a job's handover. */
  openHandover: (jobId: string) => void;
  /** Resize the sidebar or the side panel; `keep` saves the sizes (when a drag ends). */
  setSizes: (sizes: Partial<Sizes>, keep?: boolean) => void;
  setTheme: (theme: Theme, save?: boolean) => void;
  setThemeChoice: (choice: ThemeChoice) => void;
  showSettings: (page: SettingsPage) => void;
  newMember: (crew: string) => Promise<void>;
  setPref: (key: "background_feed" | "notifications" | "open_handover", value: boolean) => Promise<void>;
  load: (screen?: Screen) => Promise<void>;
  /** A job's handover as a page of its own, from the Hub. */
  readHandover: (jobId: string) => Promise<void>;
  readBrief: (jobId: string) => Promise<void>;
  /** Files dropped on the window or chosen with the paperclip: kept by Ombro, shown as chips, sent with the next message. */
  attachFiles: (files: File[]) => Promise<void>;
  unattach: (path: string) => void;
  /** Discuss this brief: a new chat, where the Lead has the brief a job ran from. */
  discussBrief: (jobId: string) => Promise<void>;
  decide: (approve: boolean, refs: string[]) => Promise<string[]>;
  /** One of a Hub item's actions: star, unstar, remove, seen, done, not_this_kind, snooze (until "1h", "tomorrow"…).
   * False when it didn't go through (the notice says why). */
  hubAct: (ref: string, action: string, until?: string) => Promise<boolean>;
  takeUp: (ref: string, here?: boolean) => Promise<void>; // `here`: in the chat on screen
  closedCards: string[];
  closeCard: (ref: string) => void;
  /** Open an item of the Hub on its own page. A running job has none yet. */
  openItem: (item: HubItem) => void;
  /** Take an item off the Hub, with a notice to undo it. Nothing is deleted. */
  removeItem: (item: HubItem) => Promise<void>;
  /** Choices kept on this computer: the folded menu, the sections hidden, the summary folded. */
  setHubPrefs: (prefs: Partial<HubPrefs>) => void;
  stopJob: (jobId: string) => Promise<void>;
  call: <T>(fn: (api: Client) => Promise<T>) => Promise<T | undefined>;
  openPath: (path: string, how: "open" | "reveal") => Promise<void>;
  openFolder: (path: string) => Promise<void>;
  /** /open: a job's workspace folder (the latest job's when none is named), opened here or, from a
   * server, saved to this computer as its page in the Hub does does. */
  openJob: (query: string) => Promise<void>;
  /** The job a command names ("gopher", or its full id), or the latest job when none is named;
   * null (and a notice saying why) when there is none. */
  findJob: (query: string) => Promise<JobRow | null>;
  openHref: (href: string) => Promise<void>;
  toast: (t: Omit<Toast, "tone" | "dismissable"> & Partial<Toast>) => void;
  dismissToast: (id: string) => void;
  /** A failed call: serve's own words; or, when serve didn't answer at all, the reconnecting notice,
   * and for something you did (not `quiet`), that it didn't go through. */
  fail: (e: unknown, quiet?: boolean) => void;
  /** Lost for a while: try to reach serve now, not at the next retry. */
  tryNow: () => void;
  /** Lost for a while on a server: the connection screen, to check it or choose another. */
  connectionSettings: () => void;
  /** The text you sent has been put back in the message box. */
  takeReturned: () => void;
  /** The one notice (a failed send, "That job made no files."): replaces the last; "" clears it. */
  say: (text: string, tone?: Toast["tone"]) => void;
};

/** The jobs started from the chat on screen: those its record names, and those that name it. */
export function chatJobIds(s: Pick<State, "chats" | "chatOn" | "jobs">): string[] {
  const chat = s.chats.find((c) => c.name === s.chatOn);
  const ids = new Set(chat?.jobs ?? []);
  // Only this chat's jobs: a new chat (no id yet) must not match the jobs started from no chat.
  if (chat?.id) for (const j of s.jobs) if (j.chat === chat.id) ids.add(j.job_id);
  return [...ids];
}

function chatHasJob(s: Pick<State, "chats" | "chatOn" | "jobs">, jobId: string): boolean {
  return chatJobIds(s).includes(jobId);
}

let socket: WebSocket | null = null;
const PING_EVERY = 30_000;
const PING_WAIT = 10_000;
/** The store's check that serve is there, for a failed call outside it (problemText). */
let noAnswerHook: () => void = () => undefined;
let started = false;
let feedKey = 0;
let jobsFetched = 0;
// When a job's ending last said approvals wait: the approvals notification then has nothing to add.
let approvalsTold = 0;
/** How long the approvals notification waits for a job's ending to say it instead, and how long that
 * ending covers new approvals for. */
export const APPROVALS_NOTIFY_MS = 3000;
const APPROVALS_COVERED_MS = 10_000;
const FEED_KEEP = 300;

function systemTheme(): Theme {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

// The theme you chose, kept in this window's own storage as well as in your preferences, so the
// app opens in it before the server has answered (not in the system's, then a jump).
const THEME_KEY = "ombro.theme";

export function keptThemeChoice(): ThemeChoice {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "light" || v === "dark" ? v : "auto";
  } catch {
    return "auto";
  }
}

export function themeFor(choice: ThemeChoice): Theme {
  return choice === "auto" ? systemTheme() : choice;
}

function keepThemeChoice(choice: ThemeChoice) {
  try {
    localStorage.setItem(THEME_KEY, choice);
  } catch {
    // no storage: the preference from the server still applies once it answers
  }
}

export const useStore = create<State & Actions>((set, get) => {
  /** Open a new session on serve, follow it on the socket, and put it on screen. */
  async function openSession(body: Record<string, unknown>, lines: Conversation["lines"] = [], stay = false): Promise<string> {
    const api = get().api!;
    const { session } = await api.post<{ session: SessionView }>("/sessions", body);
    const c = newConversation(session.id, session.kind, lines);
    if (body.chat) reopening.set(session.id, c);
    set((s) => ({
      conversations: { ...s.conversations, [session.id]: c },
      current: session.id,
      // A new session shows no saved chat until it has one (openChat names it): the side panel
      // must not go on showing the chat, or the job, that was on screen before.
      chatOn: null,
      screen: stay ? s.screen : "chat",
    }));
    socket?.send(JSON.stringify({ type: "subscribe", sessions: { [session.id]: 0 } }));
    return session.id;
  }

  /** Saved chats being reopened: serve sends what was said a line at a time, then says it's idle. It's
   * gathered here and shown all at once, already at its end, rather than drawn again for every line. */
  const reopening = new Map<string, Conversation>();

  /** A message for a chat being reopened: what the window shows for it now. */
  function reopened(c: Conversation, m: ServerMessage): Conversation {
    const whole = apply(reopening.get(c.id)!, m);
    if (m.type !== "session" || m.state === "working") {
      reopening.set(c.id, whole);
      // Its sequence number stays at the start: if the link is lost, serve sends it all again.
      return whole.state === c.state ? c : { ...c, state: whole.state };
    }
    reopening.delete(c.id);
    return { ...whole, local: c.local, lines: [...whole.lines, ...c.lines] }; // and anything you've sent since
  }

  async function afterIdle(id: string) {
    const api = get().api;
    if (!api) return;
    const [view, chats] = await Promise.all([
      api.get<SessionView>(`/sessions/${id}`).catch(() => null),
      api.get<ChatRow[]>("/chats").catch(() => get().chats),
    ]);
    if (view?.chat) chatNames[id] = view.chat;
    set((s) => ({
      chats,
      titles: view?.title ? { ...s.titles, [id]: view.title } : s.titles,
      // Only the session on screen says which chat is on screen; one working in the background doesn't.
      chatOn: s.current === id && view?.chat ? view.chat : s.chatOn,
    }));
  }

  // The socket is the one judge of whether serve is there. When it closes, the link is lost: tried
  // again often, then less often, until it's back; meanwhile one notice says so (see Link).
  let lostAt = 0;
  let retry: ReturnType<typeof setTimeout> | null = null;
  let checking = false;
  let blipAt = 0;
  let settling = false;

  // The heartbeat (9 Dec 2026). A socket can go quiet without closing: the Mac sleeps, the server
  // drops its end, and nothing here hears of it, since the app never writes to it (on a server, the
  // shell's relay keeps the local end open too). The counts then stop, so the Hub's dot and the menu
  // bar say nothing while the Hub, loaded afresh, shows jobs waiting. So: a ping every 30 seconds
  // and whenever the window comes back, answered with the counts; no word within 10 seconds and the
  // link is lost (reconnect, and everything loads again). Only with a serve that says it answers.
  let heartbeat = false;
  let pingedAt = 0;
  let pinger: ReturnType<typeof setInterval> | null = null;
  let listening = false;
  /** Whether serve answers a ping: its /hello says so (the app's own serve and a server alike). */
  const answersPings = (hello: { heartbeat?: boolean }) => {
    heartbeat = !!hello.heartbeat;
  };

  function ping() {
    const ws = socket;
    if (!heartbeat || !ws || ws.readyState !== WebSocket.OPEN || lostAt || pingedAt) return;
    pingedAt = Date.now();
    try {
      ws.send(JSON.stringify({ type: "ping" }));
    } catch {
      pingedAt = 0;
      return lose();
    }
    setTimeout(() => {
      if (socket === ws && pingedAt) {
        pingedAt = 0;
        lose();
      }
    }, PING_WAIT);
  }

  function connect(hs: { port: number; token: string }) {
    connection = hs;
    pingedAt = 0;
    const ws = events(
      hs,
      (m) => {
        if (socket === ws) pingedAt = 0; // any word is an answer
        get().receive(m);
      },
      () => {
        if (socket === ws) lose();
      },
    );
    socket = ws;
    ws.onopen = () => {
      if (socket !== ws) return;
      void regained();
    };
    if (pinger) clearInterval(pinger);
    pinger = setInterval(ping, PING_EVERY);
    if (!listening) {
      listening = true;
      if (typeof document !== "undefined") {
        document.addEventListener("visibilitychange", () => {
          if (document.visibilityState === "visible") ping();
        });
        window.addEventListener("focus", ping);
      }
    }
  }

  function lose() {
    const ws = socket;
    socket = null;
    if (ws) {
      ws.onclose = ws.onopen = ws.onmessage = null;
      if (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN) ws.close();
    }
    if (get().status === "failed") return; // told why already, on the page: no more tries
    if (!lostAt) {
      lostAt = Date.now();
      set({ status: "lost" });
    }
    tellLink();
    if (retry) clearTimeout(retry);
    retry = setTimeout(() => {
      retry = null;
      if (connection) connect(connection);
    }, retryAfter(Date.now() - lostAt));
  }

  /** The notice for the link as it is now: not timed and, until it's down, not dismissable, since it
   * clears itself. Down, it says what to check, and offers to try now. */
  function tellLink() {
    const link = linkAfter(Date.now() - lostAt);
    if (link !== get().link) set({ link });
    const { remote, where } = get();
    const { text, busy } = linkNotice(link, remote, where?.host ?? where?.address ?? "");
    if (link !== "down") {
      get().toast({ id: "lost", text, busy });
      return;
    }
    const tryNow = { label: "Try now", run: () => get().tryNow() };
    const second =
      remote && where
        ? { label: "Connection settings", run: () => get().connectionSettings() }
        : !remote && inTauri
          ? { label: "Restart Ombro", run: () => void get().connectNow() }
          : undefined;
    get().toast({ id: "lost", text, action: tryNow, ...(second ? { also: second } : {}) });
  }

  /** The socket is open again. After a loss, on a server: check it's still one this app can work
   * with (it may have been updated, or rebuilt, while away); then everything on screen loads again. */
  async function regained() {
    const wasLost = lostAt > 0;
    const api = get().api;
    if (wasLost && get().remote && api) {
      try {
        const hello = await api.get<{ version?: string; protocol?: number; heartbeat?: boolean }>("/hello");
        if (hello.protocol !== PROTOCOL) return stop(tooOld(hello.version));
        answersPings(hello); // it may have been updated while away
        set({ serverVersion: hello.version ?? "" });
      } catch (e) {
        if (e instanceof ApiError && e.status === 403) {
          return stop("The server has forgotten its connection with this computer. Connect again to pair it.");
        }
        if (unreachable(e)) return lose();
      }
    }
    lostAt = 0;
    if (retry) clearTimeout(retry);
    retry = null;
    set({ status: "connected", link: "ok" });
    get().dismissToast("lost");
    const sessions = Object.fromEntries(Object.values(get().conversations).map((c) => [c.id, c.seq]));
    if (Object.keys(sessions).length) socket?.send(JSON.stringify({ type: "subscribe", sessions }));
    if (!get().loaded) {
      if (wasLost) void settle(); // lost while starting: finish starting
      return;
    }
    if (!wasLost) return;
    get().toast({ id: "back", text: get().remote ? "Reconnected to the server." : "Reconnected to Ombro.", ms: 3000 });
    reloadAll();
  }

  /** Everything on screen, loaded again: what failed while serve was away fills itself in. */
  function reloadAll() {
    set((s) => ({ reloads: s.reloads + 1 }));
    void get().refresh();
    const { screen, screenArgs } = get();
    if (screen === "report" && screenArgs) void get().readHandover(screenArgs);
    else if (screen === "brief" && screenArgs) void get().readBrief(screenArgs);
    else void get().load();
  }

  /** The link can't be used as it is (the server changed, or forgot this computer): say so, and stop. */
  function stop(problem: string) {
    lostAt = 0;
    if (retry) clearTimeout(retry);
    retry = null;
    const ws = socket;
    socket = null;
    if (ws) {
      ws.onclose = ws.onopen = ws.onmessage = null;
      ws.close();
    }
    get().dismissToast("lost");
    set({ status: "failed", problem, link: "ok" });
  }

  /** A call got no answer while the socket still looks open: it may not have noticed yet. Ask serve
   * directly; no answer means it's gone, and an answer that it was a blip (what failed loads again). */
  function noAnswer() {
    if (lostAt || checking || !connection) return;
    const api = get().api;
    if (!api) return;
    checking = true;
    api
      .get("/hello")
      .then(
        () => {
          if (Date.now() - blipAt < 5000) return;
          blipAt = Date.now();
          reloadAll();
        },
        (e) => {
          if (unreachable(e)) lose();
        },
      )
      .finally(() => {
        checking = false;
      });
  }
  noAnswerHook = noAnswer;

  /** The first load (summary, chats, preferences, set-up): after connecting, or once the link comes
   * back if it was lost while starting. */
  async function settle() {
    const api = get().api;
    if (!api || settling) return;
    settling = true;
    try {
      await get().refresh();
      const setup = await api.get<{ needed: string | null }>("/setup").catch(() => ({ needed: null }));
      set({ setupNeeded: setup.needed });
      if (setup.needed && !Object.values(get().conversations).some((c) => c.kind === "setup")) {
        // First run: set-up is a conversation, as in the terminal. Its first question (what to
        // call you) is asked under the home screen, which shows the team set-up has made.
        set({ welcome: true });
        await openSession({ flow: "setup" }, [], true);
      }
      set({ loaded: true });
    } catch (e) {
      if (unreachable(e)) lose(); // the starting panel stays, and this runs again once it's back
      else set({ status: "failed", problem: String(e instanceof Error ? e.message : e) });
    } finally {
      settling = false;
    }
  }

  return {
    status: "starting",
    link: "ok",
    reloads: 0,
    returned: "",
    loaded: false,
    where: null,
    problem: "",
    api: null,
    summary: null,
    models: null,
    chats: [],
    commands: [],
    counts: null,
    circle: null,
    circleProblem: "",
    serverVersion: "",
    setupNeeded: null,
    screen: "home",
    screenArgs: "",
    current: null,
    conversations: {},
    titles: {},
    sidebar: true,
    theme: themeFor(keptThemeChoice()),
    themeChoice: keptThemeChoice(),
    settingsPage: "you",
    toasts: [],
    live: null,
    restarting: false,
    chatOn: null,
    inspector: false,
    panelJob: null,
    panelPickedAt: 0,
    homePanel: false,
    sizes: keptSizes(),
    prefs: null,
    feed: [],
    jobs: [],
    approvals: [],
    hub: [],
    hubFilter: "all",
    hubPrefs: keptHubPrefs(),
    schedules: [],
    scheduler: null,
    specs: [],
    report: null,
    brief: null,
    record: null,
    detailsFrom: "hub",
    attached: [],
    attaching: 0,
    opener: null,
    welcome: false,
    running: [],
    jobNow: {},
    remote: false,
    copies: {},

    async start() {
      if (started) return; // React runs effects twice in development
      started = true;
      try {
        const where = await whereNow();
        set({ where });
        if (where && !where.started) {
          set({ status: "choose" }); // a fresh install: where should Ombro run?
          return;
        }
      } catch (e) {
        set({ status: "failed", problem: String(e instanceof Error ? e.message : e) });
        return;
      }
      await get().attach();
    },

    async connectNow() {
      // After choosing (or pairing): start it now, or restart the app to switch to it. A restart
      // says so first, or the window would vanish as if it had crashed.
      if (get().where?.started) {
        set({ restarting: true });
        await new Promise((r) => setTimeout(r, RESTART_PAUSE_MS));
      }
      set({ status: "starting", problem: "" });
      try {
        await startConnection();
        set({ where: await whereNow() });
        await get().attach();
      } catch (e) {
        set({ status: "failed", problem: String(e instanceof Error ? e.message : e), restarting: false });
      }
    },

    async attach() {
      try {
        const hs = await handshake();
        const api = client(hs);
        let hello: { version?: string; protocol?: number; notes?: string[]; heartbeat?: boolean } = {};
        if (hs.remote) {
          // A server: check it's one this app can work with, and that it still knows this computer.
          try {
            hello = await api.get<{ version?: string; protocol?: number; notes?: string[] }>("/hello");
          } catch (e) {
            if (unreachable(e)) {
              // Not there yet (restarting after an update, say): the starting panel waits and tries
              // again, saying more as time passes, and starting carries on once it answers.
              set({ api, remote: true });
              connection = hs;
              lose();
              return;
            }
            const status = (e as { status?: number }).status;
            throw new Error(
              status === 403
                ? "The server has forgotten its connection with this computer. Connect again to pair it."
                : "The server didn't answer. Check that Ombro is running there.",
            );
          }
          if (hello.protocol !== PROTOCOL) throw new Error(tooOld(hello.version));
        } else {
          hello = await api.get<{ version?: string; notes?: string[] }>("/hello").catch(() => ({}));
        }
        answersPings(hello);
        set({ api, remote: Boolean(hs.remote), serverVersion: hello.version ?? "" });
        // What Ombro did to bring this home up to date as it started (models moved to a provider's own API).
        for (const [i, text] of (hello.notes ?? []).entries()) {
          if (shownNotes.has(text)) continue; // once, not again on each reconnect
          shownNotes.add(text);
          get().toast({ id: `start-note-${i}`, text, dismissable: true });
        }
        connect(hs);
        await settle();
      } catch (e) {
        set({ status: "failed", problem: String(e instanceof Error ? e.message : e) });
      }
    },

    async refresh() {
      const api = get().api;
      if (!api) return;
      // What doesn't load keeps what it was: serve away for a moment mustn't empty the chat list.
      const was = get();
      const [summary, chats, commands, prefs, jobs, models, hub] = await Promise.all([
        api.get<Summary>("/summary").catch(() => was.summary),
        api.get<ChatRow[]>("/chats").catch(() => was.chats),
        api.get<CommandView[]>("/commands").catch(() => was.commands),
        api.get<Preferences>("/preferences").catch(() => was.prefs),
        api.get<JobRow[]>("/jobs").catch(() => null),
        api.get<ModelList>("/models").catch(() => was.models),
        api.get<HubPage | null>("/hub").then((r) => r?.items ?? was.hub, () => was.hub),
      ]);
      set({ summary, chats, commands, prefs, models, hub });
      void get().loadCircle();
      if (Array.isArray(jobs)) set({ running: jobs.filter((j) => j.active).map((j) => j.job_id) });
      if (prefs) {
        const choice: ThemeChoice = prefs.theme === "light" || prefs.theme === "dark" ? prefs.theme : "auto";
        set({ themeChoice: choice, theme: themeFor(choice) });
        keepThemeChoice(choice);
      }
    },

    async loadCircle() {
      const api = get().api;
      if (!api) return;
      try {
        set({ circle: await api.get<CircleView>("/circle"), circleProblem: "" });
      } catch (e) {
        if (unreachable(e)) noAnswer(); // keeps what it showed; loads again once serve is back
        else set({ circleProblem: problemText(e) });
      }
    },

    receive(m) {
      if (m.type === "circle_changed") {
        void get().loadCircle();
        return;
      }
      if (m.type === "counts") {
        const before = get().counts;
        // The jobs running now come with the counts, so a chat's ring shows from the moment its job
        // starts (not at its first step).
        const running = Array.isArray(m.running) ? m.running : get().running;
        set({ counts: m, running });
        const known = new Set(get().chats.flatMap((c) => c.jobs));
        const api = get().api;
        if (api && running.some((id) => !known.has(id))) {
          // A job the sidebar doesn't know the chat of: the chat's record names it by now.
          void api.get<ChatRow[]>("/chats").then((chats) => set({ chats }), () => undefined);
        }
        if (
          before &&
          (before.waiting !== m.waiting ||
            before.active !== m.active ||
            before.scheduled !== m.scheduled ||
            before.unseen !== m.unseen ||
            (before.alerts ?? 0) !== (m.alerts ?? 0) ||
            (before.ideas ?? 0) !== (m.ideas ?? 0))
        ) {
          void get().load();
        }
        if (before && m.waiting > before.waiting && get().prefs?.notifications !== false) {
          // More waits for approval. A job that ends with approvals says so in its own notification,
          // which may come just before or after the counts: only one of the two is shown.
          const more = m.waiting - before.waiting;
          setTimeout(() => {
            if (Date.now() - approvalsTold < APPROVALS_COVERED_MS) return;
            const all = get().counts?.waiting ?? m.waiting;
            if (all === 0) return; // dealt with already
            const head = more === 1 ? "An approval is requested" : `${more} approvals are requested`;
            void notify("Ombro", all > more ? `${head}: ${all} wait for you in the Hub.` : `${head} in the Hub.`);
          }, APPROVALS_NOTIFY_MS);
        }
        return;
      }
      if (m.type === "notice") {
        // Something in the Hub can't wait (sent once, by the server): a banner, as the person allows.
        if (m.banner && get().prefs?.notifications !== false) void notify(m.title, m.body);
        return;
      }
      if (m.type === "job_live") {
        set((s) => {
          const jobNow = { ...s.jobNow };
          if (m.live) jobNow[m.job_id] = m.live;
          else delete jobNow[m.job_id];
          return { jobNow };
        });
        return;
      }
      if (m.type === "job") {
        const line: FeedLine = {
          key: ++feedKey, jobId: m.job_id, name: m.name, line: m.line, status: m.status, at: Date.now(),
        };
        set((s) => ({
          feed: [...s.feed, line].slice(-FEED_KEEP),
          running:
            m.status === "running"
              ? s.running.includes(m.job_id) ? s.running : [...s.running, m.job_id]
              : s.running.filter((id) => id !== m.job_id),
        }));
        // The inspector's job usage keeps up with the job's steps, a few seconds behind at most.
        const api = get().api;
        if (api && (get().screen === "chat" || get().inspector) && Date.now() - jobsFetched > 4000) {
          jobsFetched = Date.now();
          void api.get<JobRow[]>("/jobs").then((jobs) => set({ jobs: jobs.slice().reverse() }), () => undefined);
        }
        if (m.event.type === "job_progress" && m.event.action === "needs_you") {
          // A job needs you in the browser (a CAPTCHA, a step that's yours): Ombro's own words say what
          // and where, and the job waits for you.
          if (get().prefs?.notifications !== false) void notify(m.name, m.event.note);
          showNeedsYou(get(), `needs-${m.job_id}`, `${m.name}: ${m.event.note}`, m.event.browser, m.event.pid, m.event.live);
        }
        if (m.event.type === "job_progress" && (m.event.action === "user_done" || m.event.action === "user_away")) {
          doneNeedsYou(get(), `needs-${m.job_id}`);
        }
        if (m.event.type === "job_ended") {
          const e = m.event;
          // A job of the chat on screen is delivered: the side panel opens on its handover, unless
          // you'd rather open it yourself (Settings › Setup).
          if (get().prefs?.open_handover !== false && get().screen === "chat" && chatHasJob(get(), m.job_id)) {
            set({ inspector: true, panelJob: m.job_id, panelPickedAt: Date.now() });
          }
          // A minute on, the panel lets go of the finished job: its lines up to the ending, unless
          // it is going again by then (carried on under the same id).
          setTimeout(() => {
            if (get().running.includes(m.job_id)) return;
            set((s) => ({ feed: s.feed.filter((f) => f.jobId !== m.job_id || f.key > line.key) }));
          }, FEED_CLEAR_MS);
          // A scheduled run that found nothing new ends quietly: no notification.
          if (get().prefs?.notifications !== false && !e.quiet) {
            const waiting = e.waiting ? ` ${e.waiting} waiting for your approval.` : "";
            if (e.waiting) approvalsTold = Date.now();
            void notify(e.name, `${e.text}${waiting}`);
          }
          void get().load();
          void get().refresh();
        }
        return;
      }
      if (!("session" in m) || !m.session) return;
      const id = m.session;
      if (m.type === "chat_saved") {
        // The chat is on disk from its first message: it joins the list of chats at once, so
        // clicking away while the Lead answers, or asks a question, never loses it.
        chatNames[id] = m.chat;
        if (get().current === id) set({ chatOn: m.chat });
        void afterIdle(id);
        return;
      }
      const c = get().conversations[id];
      if (!c) return;
      const next = reopening.has(id) ? reopened(c, m) : apply(c, m);
      if (next === c) return;
      set((s) => ({ conversations: { ...s.conversations, [id]: next } }));
      // Set-up changes what the home screen and footer show (the home, then the model): keep up.
      if (m.type === "question" && (get().welcome || c.kind === "setup")) void get().refresh();
      if (m.type === "event" && m.event.type === "needs_you") {
        // Ombro, in this chat, needs you in the browser: it says so in the chat, and this offers the way there.
        if (m.event.done) doneNeedsYou(get(), `needs-${id}`, m.event.live);
        else showNeedsYou(get(), `needs-${id}`, m.event.text, m.event.browser, m.event.pid, m.event.live);
      }
      if (m.type === "event" && m.event.type === "open_page") {
        // Ombro suggests a page (Schedule it): go there, with the brief picked.
        const { screen, page } = screenFor(m.event.screen);
        if (page) set({ settingsPage: page });
        get().show(screen, m.event.args);
      }
      // Ombro changed its own settings: the window takes them up (the theme, notifications) at once.
      if (m.type === "event" && m.event.type === "settings_changed") {
        void get().refresh();
        void get().load();
      }
      // A session waiting on you (an interview's question) has been saved by then: the chat list
      // and the side panel learn of it, so you can click away and come back to it.
      if (m.type === "session" && m.state === "waiting" && !chatOf(id)) void afterIdle(id);
      if (m.type === "session" && (m.state === "idle" || m.state === "ended")) {
        void afterIdle(id);
        if (c.kind === "setup") {
          // Set-up has finished (or stopped): see whether Ombro is ready now.
          void get().api?.get<{ needed: string | null }>("/setup").then((r) => set({ setupNeeded: r.needed }));
          void get().refresh();
        }
      }
    },

    goHome() {
      // New, from a chat you'd typed in: as in the terminal, the Lead says it's saved and asks
      // what's next, on an empty page. From anywhere else: the home screen.
      const { current, conversations, titles } = get();
      if (get().welcome) {
        get().say("");
        set({ screen: "home", report: null }); // the welcome still waits for its answer
        return;
      }
      const used = !!current && !!conversations[current]?.lines.some((l) => l.kind === "you");
      const title = current ? titles[current] : "";
      const opener = used
        ? `${title ? `I've saved the last chat, '${title}'.` : "I've saved the last chat."} This is a new chat. How would you like me to help?`
        : null;
      get().say("");
      set({ screen: "home", current: null, chatOn: null, report: null, opener });
      void get().refresh();
    },

    resumeSetup() {
      // Set-up runs on while you look at a page: the sidebar brings you back to it.
      const c = Object.values(get().conversations).find((x) => x.kind === "setup" && x.state !== "ended");
      if (c) set({ current: c.id, screen: get().welcome ? "home" : "chat", chatOn: null });
    },

    show(place, args = "") {
      // Jobs, Approvals, Alerts and Ideas are parts of the Hub.
      const part = place === "jobs" || place === "approvals" || place === "alerts" || place === "ideas" ? place : null;
      const screen: Screen = part ? "hub" : (place as Screen);
      if (part) set({ hubFilter: part });
      // A notice belongs to the page it came from (such as "That job made no files." in the Hub).
      if (screen !== get().screen) get().say("");
      set(screen === get().screen ? { screenArgs: args } : { screen, screenArgs: args });
      if (screen === "report" && args) void get().readHandover(args);
      else if (screen === "brief" && args) void get().readBrief(args);
      else void get().load(screen);
    },

    async load(screen = get().screen) {
      const api = get().api;
      if (!api) return;
      try {
        if (screen === "hub" || screen === "home" || HUB_ITEM_SCREENS.includes(screen)) {
          // Looking at the Hub doesn't see what's in it: a finished job stays new until its handover
          // is opened (here, or in the chat's right panel).
          set({ hub: (await api.get<HubPage | null>("/hub"))?.items ?? [] });
        }
        if (screen === "scheduled") {
          const [schedules, specs, scheduler] = await Promise.all([
            api.get<ScheduleRow[]>("/schedules"),
            api.get<SpecRow[]>("/specs"),
            api.get<SchedulerState>("/scheduler"),
          ]);
          set({ schedules, specs, scheduler });
        }
        if (screen === "chat" || get().inspector) {
          // The inspector shows the chat's job and the approvals waiting for it.
          const [jobs, approvals, schedules] = await Promise.all([
            api.get<JobRow[]>("/jobs"),
            api.get<ApprovalRow[]>("/approvals"),
            api.get<ScheduleRow[]>("/schedules"),
          ]);
          set({ jobs: jobs.slice().reverse(), approvals, schedules });
        }
      } catch (e) {
        get().fail(e, true);
      }
    },

    async readHandover(jobId) {
      const api = get().api;
      if (!api) return;
      if (get().report?.job_id !== jobId) set({ report: null });
      try {
        const report = await api.get<Report>(`/jobs/${encodeURIComponent(jobId)}/report`);
        set({ report, screen: "report", screenArgs: jobId });
        await api.post(`/jobs/${encodeURIComponent(jobId)}/seen`).catch(() => undefined);
        await get().load("hub");
      } catch (e) {
        get().fail(e, true);
      }
    },

    async attachFiles(files) {
      const api = get().api;
      if (!api) return;
      for (const f of files) {
        if (f.size > MAX_ATTACH_BYTES) {
          get().say(`${f.name} is over 150 MB, too large to attach.`, "error");
          continue;
        }
        set((s) => ({ attaching: s.attaching + 1 }));
        try {
          const a = await api.attach(f.name, f);
          set((s) => ({ attached: [...s.attached, a] }));
        } catch (e) {
          if (unreachable(e)) get().fail(e);
          else get().say(`${f.name} wasn't attached: ${e instanceof Error ? e.message : String(e)}`, "error");
        } finally {
          set((s) => ({ attaching: s.attaching - 1 }));
        }
      }
    },

    unattach(path) {
      set((s) => ({ attached: s.attached.filter((a) => a.path !== path) }));
    },

    async discussBrief(jobId) {
      try {
        await openSession({ discuss: jobId });
      } catch (e) {
        get().fail(e);
      }
    },

    async readBrief(jobId) {
      const api = get().api;
      if (!api) return;
      if (get().brief?.job_id !== jobId) set({ brief: null, record: null });
      const from = get().screen;
      if (from !== "brief") set({ detailsFrom: from === "chat" || from === "report" ? from : "hub" });
      try {
        const [brief, report] = await Promise.all([
          api.get<Brief>(`/jobs/${encodeURIComponent(jobId)}/brief`),
          api.get<Report>(`/jobs/${encodeURIComponent(jobId)}/report`).catch(() => null),
        ]);
        set({ brief, record: report?.report ? splitReport(report.report).record : "", screen: "brief", screenArgs: jobId });
      } catch (e) {
        get().fail(e, true);
      }
    },

    async decide(approve, refs) {
      const api = get().api;
      if (!api || !refs.length) return [];
      try {
        const r = await api.post<{ results: { ref: string; status: string; error?: string }[] }>(
          approve ? "/approvals/approve" : "/approvals/decline",
          { refs },
        );
        await get().load();
        return r.results.filter((x) => x.error).map((x) => `${x.ref}: ${x.error}`);
      } catch (e) {
        if (unreachable(e)) {
          get().fail(e);
          return [];
        }
        return [e instanceof Error ? e.message : String(e)];
      }
    },

    async hubAct(ref, action, until) {
      const page = await get().call((api) =>
        api.post<HubPage>(`/hub/${encodeURIComponent(ref)}/${action}`, until ? { until } : {}),
      );
      if (!page?.items) return false;
      set({ hub: page.items });
      return true;
    },

    closedCards: keptClosedCards(),

    closeCard(ref) {
      set((s) => ({ closedCards: keepClosedCard(s.closedCards, ref) }));
    },

    async takeUp(ref, here = false) {
      // From the Hub, in a chat of its own: what comes next (a brief, a schedule, a watch) is asked there.
      const item = get().hub.find((i) => i.ref === ref);
      if (!here) set({ current: null, chatOn: null, opener: null });
      else if (get().conversations[get().current ?? ""]?.question) {
        get().say("Answer Ombro's question first, then take this up."); // or it would be taken as the answer
        return;
      }
      const command = `/take-up ${ref}`;
      const asked = item?.action === "settings" ? "I'd like to change a setting." : `Let's take this up: ${item?.title}`;
      await get().send(command, item && asked);
      if (get().returned === command) return; // it never got there
      // Taken up, and its card says so at once; the server's own list follows.
      set((s) => ({ hub: s.hub.map((i) => (i.ref === ref ? { ...i, state: "completed", status: "done" } : i)) }));
    },

    openItem(item) {
      if (item.state === "running") return;
      if (item.type === "job") void get().readHandover(item.job_id);
      else if (item.type === "approval") get().show("approval", item.ref);
      else {
        get().show("alert", item.ref);
        if (item.state === "new") void get().hubAct(item.ref, "seen");
      }
    },

    async removeItem(item) {
      await get().hubAct(item.ref, "remove");
      if (get().hub.some((i) => i.ref === item.ref)) return; // it couldn't be: the notice says why
      if (get().screen !== "hub") get().show("hub");
      const undo = async () => {
        get().dismissToast("removed");
        await get().hubAct(item.ref, "restore");
        if (item.starred) await get().hubAct(item.ref, "star");
      };
      get().toast({
        id: "removed",
        text: `Removed “${hubTitle(item)}” from the Hub. ${item.type === "job" ? "Its handover and files are kept." : ""}`.trim(),
        dismissable: true,
        ms: NOTICE_MS,
        action: { label: "Undo", run: () => void undo() },
      });
    },

    setHubPrefs(prefs) {
      const next = { ...get().hubPrefs, ...prefs };
      keepHubPrefs(next);
      set({ hubPrefs: next });
    },

    async stopJob(jobId) {
      await get().call((api) => api.post(`/jobs/${encodeURIComponent(jobId)}/stop`));
      await get().load();
    },

    async call(fn) {
      const api = get().api;
      if (!api) return undefined;
      try {
        get().say("");
        return await fn(api);
      } catch (e) {
        get().fail(e);
        return undefined;
      }
    },

    async send(text, as) {
      const files = get().attached;
      // Files alone are a message too: it says what was attached.
      const trimmed = text.trim() || (files.length ? `I've attached ${files.map((a) => a.name).join(", ")}.` : "");
      if (!trimmed) return;
      const { api, current, conversations, summary } = get();
      if (!api) return;
      get().say("");
      // Commands for the window or one of its pages need no conversation.
      const word = trimmed.split(/\s+/)[0].toLowerCase();
      const cmd = trimmed.startsWith("/") ? get().commands.find((c) => c.name === word) : undefined;
      const args = trimmed.slice(word.length).trim();
      if (cmd && (cmd.where === "app" || (cmd.where === "screen" && (!args || ["report", "open", "jobs"].includes(cmd.screen))))) {
        if (cmd.where === "app") appCommand(cmd.name);
        else openScreen(cmd.screen, args);
        return;
      }
      let sentTo: string | null = null;
      try {
        let id = current;
        if (!id || !conversations[id] || conversations[id].state === "ended") {
          // From the home screen: the greeting carries into the new chat.
          const first = get().opener ?? opening(summary?.name ?? "", get().chats.length === 0);
          id = await openSession({}, [{ key: "local-0", kind: "lead", text: first }]);
        }
        set({ screen: "chat" }); // typed on a page: the conversation comes back
        const c = get().conversations[id];
        if (c.question) {
          // A command mid-question: /chat leaves a brief; the others wait until it's answered.
          if (cmd && cmd.name !== "/chat") {
            get().say(`Answer the question first, or press Esc to stop, then ${cmd.name}.`);
            return;
          }
          await get().answer(trimmed);
          return;
        }
        const shown = as ?? (files.length ? `${trimmed}\n\n${files.map((a) => `📎 ${a.name}`).join("  ")}` : trimmed);
        set((s) => ({ conversations: { ...s.conversations, [id!]: addLocal(s.conversations[id!], "you", shown) } }));
        const body = files.length ? { text: trimmed, attachments: files.map((a) => a.path) } : { text: trimmed };
        if (files.length && !cmd) set({ attached: [] });
        sentTo = id;
        const reply = await api.post<InputReply>(`/sessions/${id}/input`, body);
        if (reply.route) {
          const r = reply.route;
          if (r.where === "app") return appCommand(r.command);
          openScreen(r.screen, r.args);
        }
      } catch (e) {
        if (unreachable(e)) {
          // It never got there: off the chat, and back in the message box to send again.
          if (sentTo) {
            const to = sentTo;
            set((s) => {
              const c = s.conversations[to];
              const last = c?.lines[c.lines.length - 1];
              if (!c || last?.kind !== "you") return {};
              return { conversations: { ...s.conversations, [to]: { ...c, lines: c.lines.slice(0, -1) } } };
            });
          }
          set({ returned: text, attached: files.length && !get().attached.length ? files : get().attached });
          get().fail(e, true);
          get().say(`Not sent: ${get().remote ? "the server" : "Ombro"} can't be reached just now. Your message is back in the box.`);
          return;
        }
        get().fail(e);
      }

      function openScreen(name: string, args: string) {
        // /open is no page: it opens a job's folder, and you stay where you are.
        if (name === "open") return void get().openJob(args);
        // /handover alone: the latest job's, as in the terminal.
        if (name === "report" && !args.trim()) {
          void get()
            .findJob("")
            .then((job) => job && get().readHandover(job.job_id));
          return;
        }
        const { screen, page } = screenFor(name);
        if (page) set({ settingsPage: page });
        get().show(screen, args);
      }

      function appCommand(command: string) {
        if (command === "/theme") get().setTheme(get().theme === "dark" ? "light" : "dark");
        else if (command === "/help") {
          const lines = get()
            .commands.map((c) => `${c.name}  ${c.help}`)
            .join("\n");
          const keys = SHORTCUTS.map((k) => `${shortcutText(k.key, k.shift, isMac).padEnd(14)}${k.label}`).join("\n");
          const text = "Commands:\n\n```\n" + lines + "\n```\n\nShortcuts:\n\n```\n" + keys + "\n```";
          const id = get().current;
          if (id && get().conversations[id]) {
            set((s) => ({ conversations: { ...s.conversations, [id]: addLocal(s.conversations[id], "lead", text) } }));
          } else {
            // From the home screen: a new chat, opening with the list.
            void openSession({}, [{ key: "local-0", kind: "lead", text }]).catch((e: unknown) =>
              get().fail(e),
            );
          }
        }
      }
    },

    async answer(value, shown, card) {
      const { api, current, conversations } = get();
      if (!api || !current) return;
      const q = conversations[current]?.question;
      if (!q || (card && q.id !== card)) return;
      get().say(""); // a note from the last turn, e.g. "Answer the question first…", has done its job
      const label = shown ?? (q.field.kind === "secret" ? "•".repeat(String(value).length) : String(value || "(Enter)"));
      if (get().welcome) {
        // The welcome is answered: the home screen gives way to set-up's conversation, which
        // starts at the top with the Lead's reply.
        set((s) => ({
          welcome: false,
          screen: "chat",
          conversations: { ...s.conversations, [current]: { ...s.conversations[current], lines: [] } },
        }));
      } else if (card) {
        set((s) => ({ conversations: { ...s.conversations, [current]: pick(s.conversations[current], card, label) } }));
      } else if (!(q.field.kind === "secret" && !value)) {
        set((s) => ({ conversations: { ...s.conversations, [current]: addLocal(s.conversations[current], "you", label) } }));
      }
      const files = typeof value === "string" && q.field.kind !== "secret" ? get().attached : [];
      try {
        await api.post(
          `/sessions/${current}/answer`,
          files.length ? { id: q.id, value, attachments: files.map((a) => a.path) } : { id: q.id, value },
        );
        if (files.length) set({ attached: [] });
      } catch (e) {
        // It didn't get there: the card's buttons come back.
        if (card) set((s) => ({ conversations: { ...s.conversations, [current]: pick(s.conversations[current], card, undefined) } }));
        get().fail(e);
      }
    },

    async doneEditing() {
      // The drafts are saved (or left as they were): the interview reads them back.
      const { api, current, conversations } = get();
      const editing = current ? conversations[current]?.editing : null;
      if (!api || !current || !editing) return;
      try {
        if (get().remote) {
          // The drafts were edited as copies here: send each back before the interview reads it.
          const copies = get().copies;
          for (const path of editing.paths) {
            if (!copies[path]) continue; // never opened, so left as it was
            if (!inTauri) throw new Error("Editing by hand needs the Ombro app; choose Done without changes.");
            await api.putBytes(path, await readCopy(copies[path]));
          }
        }
      } catch (e) {
        if (unreachable(e)) get().fail(e);
        else get().say(`Your changes didn't reach the server: ${e instanceof Error ? e.message : String(e)}`, "error");
        return;
      }
      set((s) => ({ conversations: { ...s.conversations, [current]: addLocal(s.conversations[current], "you", "Done editing") } }));
      try {
        await api.post(`/sessions/${current}/answer`, { id: editing.id, value: null });
      } catch (e) {
        get().fail(e);
      }
    },

    async openPath(path, how) {
      // Here: the file itself. From a server: a copy kept in ~/Downloads/Ombro, opened or shown.
      const { api, remote } = get();
      try {
        // A kind that runs code is shown in Finder instead of opened: say why.
        const go = async (p: string) => {
          if (how === "reveal") return revealFile(p);
          const why = await openFile(p);
          if (why) get().say(why);
        };
        if (!remote) {
          await go(path);
          return;
        }
        if (!api) return;
        const copy = await saveCopy(api, path);
        set((s) => ({ copies: { ...s.copies, [path]: copy.saveAs } }));
        if (copy.local) await go(copy.local);
      } catch (e) {
        get().fail(e);
        throw e;
      }
    },

    async openFolder(path) {
      const { api, remote } = get();
      try {
        if (!remote) {
          const why = await openFile(path);
          if (why) get().say(why);
          return;
        }
        if (!api) return;
        const saved = await saveFolder(api, path);
        if (saved.count === 0) get().say("That job made no files.");
        else if (saved.local) {
          const why = await openFile(saved.local);
          if (why) get().say(why);
        }
      } catch (e) {
        get().fail(e);
      }
    },

    async findJob(query) {
      const api = get().api;
      if (!api) return null;
      const want = query.trim().split(/\s+/)[0] ?? "";
      try {
        if (!want) {
          // Newest last, as serve lists them.
          const rows = await api.get<JobRow[]>("/jobs");
          const latest = rows.at(-1) ?? null;
          if (!latest) get().say("No jobs yet. Brief a task with /brief.");
          return latest;
        }
        // serve finds it as the terminal does: the full id, its start, or any part of it.
        return await api.get<JobRow>(`/jobs/${encodeURIComponent(want)}`);
      } catch (e) {
        get().say(
          e instanceof ApiError && e.status === 404 ? `There's no job matching “${want}”.` : e instanceof Error ? e.message : String(e),
          "error",
        );
        return null;
      }
    },

    async openJob(query) {
      const job = await get().findJob(query);
      if (job) await get().openFolder(`${job.path}/workspace`); // as its page in the Hub does
    },

    async openHref(href) {
      if (href.startsWith("file:") && get().remote) {
        await get().openPath(decodeURIComponent(new URL(href).pathname), "open").catch(() => undefined);
        return;
      }
      try {
        const why = await openLink(href);
        if (why) get().say(why);
      } catch (e) {
        // Such as a file outside Ombro's folders and the shared folders, which the app won't open.
        get().fail(e);
      }
    },

    async interrupt() {
      const { api, current } = get();
      if (api && current) await api.post(`/sessions/${current}/interrupt`).catch(() => undefined);
    },

    async stopConsult(id) {
      const { api, current } = get();
      if (api && current) await api.post(`/sessions/${current}/consults/${encodeURIComponent(id)}/stop`).catch(() => undefined);
    },

    async openChat(name) {
      const existing = Object.values(get().conversations).find((c) => c.state !== "ended" && chatOf(c.id) === name);
      if (existing) {
        set({ current: existing.id, screen: "chat", chatOn: name });
        return;
      }
      try {
        const id = await openSession({ chat: name });
        chatNames[id] = name;
        set({ chatOn: name });
        const row = get().chats.find((c) => c.name === name);
        if (row) set((s) => ({ titles: { ...s.titles, [id]: row.title } }));
      } catch (e) {
        get().fail(e);
      }
    },

    async deleteChat(name) {
      const { api, chatOn, screen } = get();
      if (!api) return;
      const open = Object.values(get().conversations).filter((c) => chatOf(c.id) === name).map((c) => c.id);
      const wasOn = chatOn === name || (screen === "chat" && open.includes(get().current ?? ""));
      // Off the list at once; the server's list replaces it when it answers.
      set((s) => ({ chats: s.chats.filter((c) => c.name !== name) }));
      try {
        const r = await api.post<{ moved_to: string; chats: ChatRow[] }>(`/chats/${encodeURIComponent(name)}/archive`);
        for (const id of open) delete chatNames[id];
        set({ chats: r.chats });
        if (wasOn) {
          get().say("");
          set({ screen: "home", current: null, chatOn: null, report: null, opener: null });
        }
      } catch (e) {
        void api.get<ChatRow[]>("/chats").then((chats) => set({ chats }), () => undefined);
        get().fail(e);
      }
    },

    async starChat(name, starred) {
      const { api } = get();
      if (!api) return;
      // At once, starred ones first; the server's list replaces it when it answers.
      set((s) => {
        const chats = s.chats.map((c) => (c.name === name ? { ...c, pinned: starred } : c));
        return { chats: [...chats.filter((c) => c.pinned), ...chats.filter((c) => !c.pinned)] };
      });
      try {
        const r = await api.put<{ chats: ChatRow[] }>(`/chats/${encodeURIComponent(name)}/pin`, { pinned: starred });
        set({ chats: r.chats });
      } catch (e) {
        void api.get<ChatRow[]>("/chats").then((chats) => set({ chats }), () => undefined);
        get().fail(e);
      }
    },

    async setMode(mode) {
      const { current, conversations } = get();
      const c = current ? conversations[current] : null;
      if (c && c.mode === mode) return;
      if (mode === "Brief") {
        if (c?.question || c?.state === "working") return;
        await get().send("/brief");
      } else if (c?.question) {
        await get().answer("/chat"); // leaves the brief, with nothing written
      }
    },

    toggleSidebar() {
      set((s) => ({ sidebar: !s.sidebar }));
    },

    setSizes(sizes, keep = false) {
      set((s) => ({ sizes: { ...s.sizes, ...sizes } }));
      if (keep) keepSizes(get().sizes);
    },

    openHandover(jobId) {
      set({ inspector: true, panelJob: jobId, panelPickedAt: Date.now() });
      void get().load();
    },

    toggleInspector() {
      const { screen, inspector, homePanel } = get();
      if (screen === "home") {
        // On the new chat screen the panel shows only once asked for there; hiding it there hides it.
        set(inspector && homePanel ? { inspector: false, homePanel: false } : { inspector: true, homePanel: true });
      } else set({ inspector: !inspector });
      if (get().inspector) void get().load();
    },

    async setPref(key, value) {
      const prefs = await get().call((api) => api.put<Preferences>("/preferences", { [key]: value }));
      if (prefs) set({ prefs });
    },

    setTheme(theme, save = true) {
      set({ theme, themeChoice: save ? theme : get().themeChoice });
      if (save) {
        keepThemeChoice(theme);
        void get().api?.put("/preferences", { theme });
      }
    },

    setThemeChoice(choice) {
      set({ themeChoice: choice, theme: themeFor(choice) });
      keepThemeChoice(choice);
      void get().api?.put("/preferences", { theme: choice });
    },

    showSettings(page) {
      set({ settingsPage: page, screen: "settings", screenArgs: "" });
    },

    async newMember(crew) {
      // A new crew member is an interview with the Lead, so it runs in a chat.
      try {
        await openSession({ flow: "role.add", crew });
      } catch (e) {
        get().fail(e);
      }
    },

    toast(t) {
      const next: Toast = { tone: "info", dismissable: false, ...t };
      clearTimeout(toastTimers.get(next.id));
      toastTimers.delete(next.id);
      if (next.ms) toastTimers.set(next.id, setTimeout(() => get().dismissToast(next.id), next.ms));
      set((s) => ({ toasts: [...s.toasts.filter((x) => x.id !== next.id), next] }));
    },

    dismissToast(id) {
      clearTimeout(toastTimers.get(id));
      toastTimers.delete(id);
      if (get().toasts.some((x) => x.id === id)) set((s) => ({ toasts: s.toasts.filter((x) => x.id !== id) }));
    },

    say(text, tone = "info") {
      if (!text) get().dismissToast("notice");
      else get().toast({ id: "notice", text, tone, dismissable: true, ms: tone === "error" ? undefined : NOTICE_MS });
    },

    fail(e, quiet = false) {
      if (!unreachable(e)) {
        get().say(problemText(e), "error");
        return;
      }
      noAnswer();
      if (!quiet) get().say(notDone(get().remote));
    },

    tryNow() {
      if (!lostAt || !connection) return;
      if (retry) clearTimeout(retry);
      retry = null;
      get().toast({ id: "lost", text: `Trying to reach ${get().remote ? "the server" : "Ombro"}…`, busy: true });
      connect(connection);
    },

    connectionSettings() {
      // The connection screen, with why; if the server comes back meanwhile, the app does too.
      set({ status: "failed", problem: "The server can't be reached. Check it's switched on and running Ombro, or connect to another." });
      get().dismissToast("lost");
    },

    takeReturned() {
      set({ returned: "" });
    },
  };
});

const toastTimers = new Map<string, ReturnType<typeof setTimeout>>();
let connection: { port: number; token: string } | null = null;

/** Where serve is (for the live view's own socket). */
export function currentConnection(): { port: number; token: string } | null {
  return connection;
}

/** Ombro needs you in the browser: a toast that stays until the wait is over, with a button that
 * brings the browser forward where the app can (a Mac, the browser on this computer). Ombro never
 * brings it forward by itself. */
function showNeedsYou(s: State & Actions, id: string, text: string, browser?: string, pid?: number, live?: string) {
  const can = isMac && !s.remote && Boolean(pid);
  const action = live
    ? { label: "Open the page", run: () => useStore.setState({ live: { key: live, text } }) }
    : can
      ? { label: `Switch to ${browser || "the browser"}`, run: () => void bringForward(pid ?? 0) }
      : null;
  s.toast({ id, text, dismissable: true, ...(action ? { action } : {}) });
}

/** The wait is over: its toast goes, and the live view if it shows that page. */
function doneNeedsYou(s: State & Actions, id: string, live?: string) {
  s.dismissToast(id);
  if (s.live && (!live || s.live.key === live)) useStore.setState({ live: null });
}
const shownNotes = new Set<string>();

// Which saved chat each session shows, so picking it again in the sidebar returns to it.
const chatNames: Record<string, string> = {};
function chatOf(id: string): string | undefined {
  return chatNames[id];
}

/** A failed call in words: serve's own, or, when a server older than this app hasn't the page at all
 * (404), that it needs updating, with the version it runs. */
export function problemText(e: unknown): string {
  if (unreachable(e)) {
    noAnswerHook();
    return notDone(useStore.getState().remote);
  }
  // Only a page the server doesn't have at all (its bare "404") means it's behind. A "not found" that
  // comes with the server's own words (a question that has closed, a chat it no longer has open)
  // is said in those words.
  if (e instanceof ApiError && e.status === 404 && e.message === "404" && useStore.getState().remote)
    return behind(useStore.getState().serverVersion);
  return e instanceof Error ? e.message : String(e);
}
