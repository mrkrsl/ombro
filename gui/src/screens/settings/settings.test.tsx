// The Settings pages against a fake serve: what each shows, and what it sends. All data is invented.
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, type Client } from "../../api/serve";
import type { CircleView, Crews as CrewsView, FolderList, ModelList, Preferences, ServerRow, ToolList } from "../../api/types";
import { sentWhen } from "../../store/circle";
import { screenFor, useStore } from "../../store/store";
import { crewName } from "./Crews";
import { Settings } from "./Settings";
import { usedBy, type Library } from "./Skills";
import { approvalTitle } from "../../store/approvals";
import { sendKey, signInText } from "./Tools";
import { shortPath } from "./common";
import { folderSlug } from "./Circle";
import { everyWords } from "./Watching";

const readSkillFolder = vi.hoisted(() => vi.fn());
vi.mock("../../platform", async (original) => ({ ...(await original<typeof import("../../platform")>()), readSkillFolder }));

type Call = [string, string, unknown?];

const prefs: Preferences = {
  name: "Ada", theme: "auto", default_crew: "default", default_crew_title: "Default Crew", editor: "",
  outward: "balanced", instructions_set: true, instructions: "I run an invented bakery.", background_feed: true,
  notifications: true, open_handover: true, thinking: "medium", thinking_set: false, files: {},
};
const models: ModelList = {
  default: "invented-chat",
  connections: [
    { api: "openai", label: "Invented", endpoint: "https://api.invented.invalid", key: "INVENTED_API_KEY",
      models: [{ name: "invented-chat", model: "invented-chat", default: true, used_by: [], missing: false }] },
    { api: "openai", label: "Local", endpoint: "http://localhost:1234/v1", key: null,
      models: [{ name: "local-model", model: "local-model", default: false, used_by: [], missing: false }] },
  ],
  presets: [
    { label: "Invented", endpoint: "https://api.invented.invalid", key: "INVENTED_API_KEY", model: null },
    { label: "Anthropic", endpoint: "https://api.anthropic.com/v1", key: "ANTHROPIC_API_KEY", model: "claude-opus-5-5" },
    { label: "Ollama, on this computer", endpoint: "http://localhost:11434/v1", key: "", model: null },
  ],
  chatgpt: { state: "not signed in", email: null, signing_in: false, problem: null, welcome: null,
    usage_url: "https://chatgpt.com/settings/usage" },
};
const crews: CrewsView = {
  lead: { name: "lead", title: "Lead", model: "default", path: "/x" },
  red_team: { enabled: true, title: "Red team", description: "Tries to find what's wrong.", model: "default",
    notes: "", character: "Find what's wrong with a plan." },
  default_crew: "default",
  crews: [
    { name: "legal", title: "Legal Crew", description: "The default crew.", default: false, roles: [
      { name: "counsel", title: "Legal Researcher", kind: "specialist", model: "default" },
      { name: "assistant", title: "Legal Assistant", kind: "helper", model: "local-model" },
    ] },
  ],
};
const folders: FolderList = {
  folders: [{ name: "big-inc", path: "/Users/ada/Projects/big-inc", access: "write", backup: null, problem: null }],
  declined: [], file: "/x",
};
const remote: ServerRow = { server: "notion", url: "https://mcp.invented.invalid", command: null, args: [], secrets: [],
  sign_in: "not signed in", signing_in: false, problem: null };
const tools: ToolList = {
  native: [{ tool: "web.search", provider: "duckduckgo", max_calls: null, calls: 60,
    search: { engine: "duckduckgo", searxng: null, custom: null, send_key: "bearer", keys: { tavily: true, brave: false, kagi: false } } },
    { tool: "web.fetch", provider: "browser", max_calls: null, calls: 100, search: null }],
  servers: [remote], sandbox: null, folders: [], composio: null, browser: "Google Chrome",
  apis: [{ name: "podcasts", url: "https://api.podcasts.invalid/v2", about: "Invented list.", how_to: "",
    access: "read-only", get_looks_up: true, send_key: "bearer", key: "PODCASTS_API_KEY", key_set: true, calls: 30 }],
};
const library: Library = {
  skills: [{ name: "fact-check", description: "Checks facts.", source: "you", path: "/x", used_by: ["legal/counsel"], warning: null }],
  all_skills: [], waiting: [],
};

let calls: Call[] = [];
let replies: Record<string, unknown> = {};

function fakeApi(): Client {
  const answer = (method: string) => async (path: string, body?: unknown) => {
    calls.push([method, path, body]);
    const got = replies[`${method} ${path}`] ?? replies[path];
    const r = typeof got === "function" ? got(body) : got; // a reply that depends on what was sent
    if (r instanceof Error) throw r;
    return (r ?? {}) as never;
  };
  return { get: answer("GET"), post: answer("POST"), put: answer("PUT"), del: answer("DELETE") } as unknown as Client;
}

function sent(method: string, path: string): unknown {
  return calls.find(([m, p]) => m === method && p === path)?.[2];
}
/** The same, of the last such call. */
function lastSent(method: string, path: string): unknown {
  return calls.filter(([m, p]) => m === method && p === path).at(-1)?.[2];
}

const browser = { choice: "auto", using: "Google Chrome", endpoint: null, problem: null,
  installed: [{ name: "Google Chrome", path: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" }],
  web_mode: "permissive", allowed_sites: ["forum.invalid"],
  signed_in_sites: [{ site: "forum.invalid", added: "2026-12-02", used: "", browser: "Google Chrome" },
                    { site: "linkedin.com", added: "2026-12-01", used: "", browser: "Helium" }] };

beforeEach(() => {
  calls = [];
  replies = { "/preferences": prefs, "/models": models, "/limits": { allowance: "moderate" }, "/crews": crews,
    "/folders": folders, "/tools": tools, "/skills": library, "/keys": { keys: [], sign_ins: [], file: "/x" },
    "/browser": browser, "/projects": { projects: [], file: "/x" }, "/memory": { crews: [] } };
  useStore.setState({ api: fakeApi(), settingsPage: "setup", screen: "settings", remote: false });
});

describe("the settings rules", () => {
  it("opens a command's page", () => {
    expect(screenFor("settings/crews")).toEqual({ screen: "settings", page: "crews" });
    expect(screenFor("settings")).toEqual({ screen: "settings", page: undefined });
    expect(screenFor("settings/general")).toEqual({ screen: "settings", page: "setup" }); // an older server
    expect(screenFor("jobs")).toEqual({ screen: "jobs" });
  });

  it("names things for people", () => {
    expect(crewName("Legal Team")).toBe("legal-team");
    expect(crewName("Marketing Crew")).toBe("marketing");
    expect(shortPath("/Users/ada/Projects/work")).toBe("~/Projects/work");
    expect(signInText(remote)).toEqual(["Not signed in", true]);
    expect(signInText({ ...remote, sign_in: "signed in (renews itself)" })).toEqual(["Signed in (renews itself)", false]);
    expect(signInText({ ...remote, url: null, command: "uvx x==1" })).toEqual(["On this computer", false]);
    expect(signInText({ ...remote, url: null, command: "uvx x==1" }, true)).toEqual(["On the server", false]);
    expect(sendKey("header:X-API-Key")).toEqual(["header", "X-API-Key"]);
    expect(approvalTitle("api.podcasts.request", { method: "POST", path: "/playlists", body: { title: "Invented list" } }))
      .toBe("Send to /playlists in Podcasts: “Invented list”");
    expect(approvalTitle("composio.googledocs.CREATE_DOCUMENT", { title: "Invented notes" }))
      .toBe("Create document in Googledocs (via Composio): “Invented notes”");
    expect(usedBy(library.skills[0], { ...library, all_skills: ["legal/assistant", "ops/clerk"] }, crews)).toBe("Legal Crew, Ops");
  });
});

describe("Settings › You", () => {
  beforeEach(() => useStore.setState({ settingsPage: "you" }));

  it("says once that a server without these pages needs updating, not 404 twice", async () => {
    replies["/projects"] = new ApiError(404, "404");
    replies["/memory"] = new ApiError(404, "404");
    useStore.setState({ remote: true, serverVersion: "0.5.2" });
    render(<Settings />);
    expect(await screen.findAllByText(/The server runs Ombro 0\.5\.2, which doesn't have additional features/)).toHaveLength(1);
    expect(screen.queryByText("404")).not.toBeInTheDocument();
    expect(screen.getByLabelText("What should Ombro call you?")).toBeInTheDocument(); // the rest of the page still works
  });

  it("says a server's own not-found in its own words, not that the server is behind", async () => {
    replies["/projects"] = new ApiError(404, "that question is no longer open");
    useStore.setState({ remote: true, serverVersion: "0.10.0" });
    render(<Settings />);
    expect(await screen.findByText("that question is no longer open")).toBeInTheDocument();
    expect(screen.queryByText(/doesn't have additional features/)).not.toBeInTheDocument();
  });

  it("saves your name and a few words about you together", async () => {
    replies["PUT /preferences"] = { ...prefs, name: "Ada L" };
    render(<Settings />);
    expect(await screen.findByRole("heading", { name: "You and what you have on" })).toBeInTheDocument();
    const name = await screen.findByLabelText("What should Ombro call you?");
    expect(screen.getByLabelText("About you")).toHaveValue("I run an invented bakery.");
    await userEvent.type(name, " L");
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[0]);
    expect(sent("PUT", "/preferences")).toEqual({ name: "Ada L", instructions: "I run an invented bakery." });
  });

  it("has one blank thing on your plate ready, and saves what you add", async () => {
    replies["PUT /projects"] = { projects: [], file: "/x" };
    render(<Settings />);
    expect(await screen.findByRole("heading", { name: "What's on your plate?" })).toBeInTheDocument();
    expect(screen.getAllByLabelText("Name")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Pause" })).not.toBeInTheDocument(); // nothing to pause yet
    await userEvent.type(screen.getByLabelText("Name"), "Invented Shop");
    await userEvent.type(screen.getByLabelText("About it"), "An invented e-commerce idea.");
    await userEvent.click(screen.getByRole("button", { name: "Add another" }));
    await userEvent.type(screen.getAllByLabelText("Name")[1], "Teapot survey");
    await userEvent.click(screen.getAllByRole("button", { name: "Pause" })[1]);
    expect(screen.getByText("Paused")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[1]);
    expect(sent("PUT", "/projects")).toEqual({
      projects: [
        { id: "", name: "Invented Shop", about: "An invented e-commerce idea.", paused: false },
        { id: "", name: "Teapot survey", about: "", paused: true },
      ],
    });
  });

  it("removes one, and never says projects", async () => {
    replies["/projects"] = { projects: [
      { id: "invented-shop", name: "Invented Shop", about: "Invented.", paused: false },
      { id: "teapots", name: "Teapots", about: "Invented too.", paused: true },
    ], file: "/x" };
    render(<Settings />);
    expect(await screen.findByDisplayValue("Teapots")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Pick up again" })).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Remove" })[0]);
    expect(screen.queryByDisplayValue("Invented Shop")).not.toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Save" })[1]);
    expect(sent("PUT", "/projects")).toEqual({ projects: [{ id: "teapots", name: "Teapots", about: "Invented too.", paused: true }] });
    expect(document.body.textContent?.toLowerCase()).not.toContain("project");
  });

  it("shows what each crew remembers, line by line, and saves only the crew that changed", async () => {
    const lines = [
      { key: "you:a", source: "you", text: "Cite invented sources.", date: "2026-11-11" },
      { key: "jobs:b", source: "jobs", text: "Use UK spelling.", date: "" },
    ];
    replies["/memory"] = { crews: [
      { crew: "default", title: "The Ombro crew", lines, size: 100, cap: 5000 },
      { crew: "legal", title: "Legal Crew", lines: [], size: 30, cap: 5000 },
    ] };
    replies["PUT /memory/default"] = replies["/memory"];
    useStore.setState({ settingsPage: "memory" });
    render(<Settings />);
    expect(await screen.findByRole("heading", { name: "What Ombro remembers" })).toBeInTheDocument();
    expect(screen.getByText("You, 11 Nov")).toBeInTheDocument();
    expect(screen.getByText("Learnt from a job")).toBeInTheDocument();
    expect(screen.getByText("Nothing yet.")).toBeInTheDocument();
    const fields = screen.getAllByLabelText("Something The Ombro crew remembers");
    await userEvent.type(fields[1], " Always.");
    const removes = screen.getAllByRole("button", { name: "Remove" });
    await userEvent.click(removes[removes.length - 2]); // the first line
    const saves = screen.getAllByRole("button", { name: "Save" });
    await userEvent.click(saves[saves.length - 1]);
    expect(sent("PUT", "/memory/default")).toEqual({
      lines: [{ key: "jobs:b", source: "jobs", text: "Use UK spelling. Always.", date: "" }],
      seen: ["you:a", "jobs:b"],
    });
    expect(calls.some(([, p]) => p === "/memory/legal")).toBe(false);
  });

  it("leaves what Ombro remembers to the Memory page", async () => {
    replies["/memory"] = { crews: [{ crew: "default", title: "The Ombro crew", lines: [], size: 0, cap: 5000 }] };
    render(<Settings />);
    expect(await screen.findByRole("heading", { name: "What's on your plate?" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "What Ombro remembers" })).not.toBeInTheDocument();
  });

  it("lists the pages in three groups, Watching, Memory, Chat apps and Setup last", async () => {
    render(<Settings />);
    const links = within(screen.getByRole("navigation", { name: "Settings" })).getAllByRole("button");
    expect(links.map((l) => l.textContent?.trim())).toEqual([
      "You", "Your circle", "Crews", "Folders", "Tools", "Browser use", "Skills", "Watching", "Memory", "Chat apps",
      "Setup",
    ]);
    expect(links.filter((l) => l.classList.contains("apart")).map((l) => l.textContent?.trim())).toEqual(["Crews", "Watching"]);
    expect(screen.queryByLabelText("Default model")).not.toBeInTheDocument();
  });
});

describe("Settings › Setup", () => {
  it("leaves your name and about you to the You page", async () => {
    render(<Settings />);
    expect(await screen.findByLabelText("Default model")).toBeInTheDocument();
    expect(screen.queryByLabelText("What should Ombro call you?")).not.toBeInTheDocument();
  });

  it("names each model's provider in the default model list", async () => {
    render(<Settings />);
    const choice = await screen.findByLabelText("Default model");
    expect(within(choice).getAllByRole("option").map((o) => o.textContent)).toEqual(["invented-chat (Invented)", "local-model (Local)"]);
  });

  it("lists providers and says why one can't go", async () => {
    replies["POST /models/providers/check"] = { blocked: "Your default model comes from this provider.", warnings: [] };
    render(<Settings />);
    expect(await screen.findByText("Invented")).toBeInTheDocument();
    expect(screen.getByText("http://localhost:1234/v1")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    expect(await screen.findByRole("alert")).toHaveTextContent("Your default model comes from this provider.");
    expect(sent("POST", "/models/providers/check")).toEqual({ endpoint: "https://api.invented.invalid" });
    expect(calls.some(([, p]) => p === "/models/providers/remove")).toBe(false);
  });

  it("refreshes a provider's models and says what changed", async () => {
    replies["POST /models/providers/refresh"] = { ...models, added: [], removed: ["x", "y"], kept: [] };
    render(<Settings />);
    await userEvent.click((await screen.findAllByRole("button", { name: "Refresh models" }))[0]);
    expect(sent("POST", "/models/providers/refresh")).toEqual({ endpoint: "https://api.invented.invalid" });
    expect(await screen.findByText(/2 removed/)).toBeInTheDocument();
  });

  it("says when the default model is no longer offered", async () => {
    const [first, ...rest] = models.connections;
    replies["/models"] = { ...models, connections: [{ ...first, models: [{ ...first.models[0], missing: true }] }, ...rest] };
    render(<Settings />);
    expect(await screen.findByText("No longer offered by Invented. Choose another model.")).toBeInTheDocument();
    expect(screen.getByText(/invented-chat is no longer offered by Invented.*your default model/)).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "invented-chat (Invented), no longer offered" })).toBeInTheDocument();
  });

  it("sends a new provider's key once, and the approval mode", async () => {
    replies["POST /models/providers"] = models;
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add provider" }));
    await userEvent.selectOptions(screen.getByLabelText("Provider"), "other");
    await userEvent.type(screen.getByLabelText(/^Address/), "https://api.other.invalid");
    await userEvent.type(screen.getByLabelText(/^API key/), "sk-INVENTED");
    await userEvent.click(screen.getAllByRole("button", { name: "Add provider" })[0]);
    expect(sent("POST", "/models/providers")).toEqual({ endpoint: "https://api.other.invalid", key: "sk-INVENTED", model: "" });
    replies["PUT /preferences"] = { ...prefs, outward: "manual" };
    await userEvent.selectOptions(screen.getByLabelText("Approval mode"), "manual");
    expect(sent("PUT", "/preferences")).toEqual({ outward: "manual" });
  });
});

describe("Settings › Setup: thinking", () => {
  it("offers the five levels and saves the choice as a preference", async () => {
    render(<Settings />);
    const picker = await screen.findByLabelText("Thinking");
    expect([...(picker as HTMLSelectElement).options].map((o) => o.text))
      .toEqual(["No thinking", "Low", "Medium", "High", "Extra high"]);
    // The picker shows before the preferences arrive: wait for the one they hold.
    await waitFor(() => expect((picker as HTMLSelectElement).value).toBe("medium"));
    replies["PUT /preferences"] = { ...prefs, thinking: "low", thinking_set: true };
    await userEvent.selectOptions(picker, "low");
    expect(sent("PUT", "/preferences")).toEqual({ thinking: "low" });
  });
});

describe("Settings › Browser use", () => {
  beforeEach(() => useStore.setState({ settingsPage: "browser" }));

  it("sets how much Ombro does, and Unrestricted only once it's confirmed", async () => {
    render(<Settings />);
    const permissive = await screen.findByRole("radio", { name: /Permissive/ });
    expect((permissive as HTMLInputElement).checked).toBe(true);
    replies["PUT /browser"] = { ...browser, web_mode: "cautious" };
    await userEvent.click(screen.getByRole("radio", { name: /Cautious/ }));
    expect(sent("PUT", "/browser")).toEqual({ web_mode: "cautious" });
    calls = [];
    await userEvent.click(screen.getByRole("radio", { name: /Unrestricted/ }));
    expect(sent("PUT", "/browser")).toBeUndefined(); // not yet: it asks first
    expect(screen.getByText(/could act as you/, { selector: "p" })).toBeInTheDocument();
    replies["PUT /browser"] = { ...browser, web_mode: "unrestricted" };
    await userEvent.click(screen.getByRole("button", { name: "Turn on Unrestricted" }));
    expect(sent("PUT", "/browser")).toEqual({ web_mode: "unrestricted", confirm: true });
  });

  it("keeps allowed sites one a line", async () => {
    render(<Settings />);
    const box = await screen.findByLabelText("Allowed sites");
    expect((box as HTMLTextAreaElement).value).toBe("forum.invalid");
    await userEvent.type(box, "\nlinkedin.com");
    replies["PUT /browser"] = { ...browser, allowed_sites: ["forum.invalid", "linkedin.com"] };
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(sent("PUT", "/browser")).toEqual({ allowed_sites: "forum.invalid\nlinkedin.com" });
  });

  it("signs in to a site in the live view, Done keeps it, and another browser's sites need signing in again", async () => {
    render(<Settings />);
    expect(await screen.findByText(/Added 2 Dec 2026/)).toBeInTheDocument();
    expect(screen.getByText(/Signed in with Helium: sign in again/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Site to sign in to"), "news.invalid");
    replies["POST /browser/sign-in"] = { site: "news.invalid", live: "ombro-live-abc" };
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(sent("POST", "/browser/sign-in")).toEqual({ url: "news.invalid" });
    const live = useStore.getState().live;
    expect(live?.key).toBe("ombro-live-abc");
    expect(live?.text).toBe("Sign in to news.invalid here as usual, then press Done.");
    replies["POST /browser/sign-in/news.invalid/done"] = {
      ...browser, signed_in: { site: "news.invalid", signed_in: true },
      signed_in_sites: [...browser.signed_in_sites, { site: "news.invalid", added: "2026-12-02", used: "", browser: "Google Chrome" }],
    };
    live?.done?.();
    expect(await screen.findByText(/Signed in to news.invalid/)).toBeInTheDocument();
    expect(useStore.getState().live).toBeNull();
    replies["DELETE /browser/sites/forum.invalid"] = { ...browser, signed_in_sites: [] };
    await userEvent.click(screen.getAllByRole("button", { name: "Delete" })[0]);
    expect(calls.some(([m]) => m === "DELETE")).toBe(false); // it asks first
    await userEvent.click(screen.getByRole("button", { name: "Yes" }));
    expect(calls.some(([m, p]) => m === "DELETE" && p === "/browser/sites/forum.invalid")).toBe(true);
  });

  it("on this computer, signs in in a real window, with Done and Cancel here", async () => {
    render(<Settings />);
    await userEvent.type(await screen.findByLabelText("Site to sign in to"), "news.invalid");
    replies["POST /browser/sign-in"] = { site: "news.invalid", window: true };
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(/A window of Google Chrome is open at news.invalid/)).toBeInTheDocument();
    expect(useStore.getState().live).toBeNull(); // no panel: the window is the page
    replies["POST /browser/sign-in/news.invalid/done"] = { ...browser, signed_in: { site: "news.invalid", signed_in: true } };
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(sent("POST", "/browser/sign-in/news.invalid/done")).toEqual({});
    expect(await screen.findByText(/Signed in to news.invalid/)).toBeInTheDocument();
  });

  it("closing the sign-in keeps nothing", async () => {
    render(<Settings />);
    await userEvent.type(await screen.findByLabelText("Site to sign in to"), "news.invalid");
    replies["POST /browser/sign-in"] = { site: "news.invalid", live: "ombro-live-abc" };
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    replies["POST /browser/sign-in/news.invalid/done"] = { ...browser, signed_in: { site: "news.invalid", signed_in: false } };
    useStore.getState().live?.cancel?.();
    await waitFor(() => expect(sent("POST", "/browser/sign-in/news.invalid/done")).toEqual({ cancel: true }));
    expect(useStore.getState().live).toBeNull();
  });

  it("is one choice: automatic, a browser on this computer, or none", async () => {
    render(<Settings />);
    const picker = await screen.findByLabelText("Browser");
    expect([...(picker as HTMLSelectElement).options].map((o) => o.text))
      .toEqual(["Automatic (Google Chrome)", "Google Chrome (Recommended)", "Other…", "Don't use a browser"]);
    replies["PUT /browser"] = { ...browser, choice: "off", using: null,
      problem: "Turned off: crews and chat can't read web pages (search still works)." };
    await userEvent.selectOptions(picker, "off");
    expect(sent("PUT", "/browser")).toEqual({ choice: "off" });
    expect(await screen.findByText(/Turned off/)).toBeTruthy();
  });

  it("takes another browser by its path with Other…, on the server when Ombro runs on one", async () => {
    useStore.setState({ remote: true });
    try {
      render(<Settings />);
      const picker = await screen.findByLabelText("Browser");
      await userEvent.selectOptions(picker, "other");
      expect(screen.getByText("Path of the browser on the server")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Choose…" })).toBeNull();
      await userEvent.type(screen.getByLabelText("Browser path"), "/usr/bin/vivaldi");
      replies["PUT /browser"] = { ...browser, choice: "/usr/bin/vivaldi", using: "vivaldi" };
      await userEvent.click(screen.getByRole("button", { name: "Use this browser" }));
      expect(sent("PUT", "/browser")).toEqual({ choice: "/usr/bin/vivaldi" });
      await waitFor(() => expect(screen.queryByLabelText("Browser path")).toBeNull());
      expect([...(picker as HTMLSelectElement).options].map((o) => o.text)).toContain("vivaldi");
    } finally {
      useStore.setState({ remote: false });
    }
  });
});

describe("Settings › Setup: the ChatGPT plan", () => {
  it("is a provider to choose, next to an OpenAI API key, and signs in in the browser", async () => {
    replies["/models"] = { ...models, presets: [
      { label: "OpenAI API (key)", endpoint: "https://api.openai.com/v1", key: "OPENAI_API_KEY", model: null }, ...models.presets] };
    replies["POST /models/chatgpt/sign-in"] = { url: "https://auth.openai.com/api/accounts/authorize?x=1", state: "waiting" };
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add provider" }));
    const picker = screen.getByLabelText("Provider");
    const options = [...(picker as HTMLSelectElement).options].map((o) => o.text);
    expect(options.slice(0, 2)).toEqual(["OpenAI API (key)", "ChatGPT plan (sign in, no key)"]);
    await userEvent.selectOptions(picker, "chatgpt");
    expect(screen.queryByLabelText(/^API key/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Continue with ChatGPT" }));
    expect(sent("POST", "/models/chatgpt/sign-in")).toEqual({});
  });

  it("says once that the plan is in use, and links to its usage", async () => {
    const plan = { ...models.chatgpt, state: "signed in", email: "ada@invented.invalid",
      welcome: "You're using your ChatGPT plan." };
    const conn = { api: "chatgpt", label: "ChatGPT plan", endpoint: null, key: null,
      models: [{ name: "gpt-invented-plan", model: "gpt-invented", default: false, used_by: [], missing: false }] };
    replies["/models"] = { ...models, connections: [...models.connections, conn], chatgpt: plan };
    replies["POST /models/chatgpt/welcomed"] = { ...models, connections: [...models.connections, conn],
      chatgpt: { ...plan, welcome: null } };
    render(<Settings />);
    expect(await screen.findByText("You're using your ChatGPT plan")).toBeInTheDocument();
    expect(screen.getByText("Signed in as ada@invented.invalid")).toBeInTheDocument();
    expect(screen.getByText("Using ChatGPT plan")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(calls.some(([m, p]) => m === "POST" && p === "/models/chatgpt/welcomed")).toBe(true);
    expect(screen.queryByText("You're using your ChatGPT plan")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Manage usage" })).toBeInTheDocument();
    expect(screen.getByText("ChatGPT plan")).toBeInTheDocument(); // in the providers list
    await userEvent.click(screen.getByRole("button", { name: "Add provider" }));
    expect(screen.queryByRole("option", { name: "ChatGPT plan (sign in, no key)" })).not.toBeInTheDocument(); // already there
  });
});

describe("Settings › Setup: known providers", () => {
  it("offers the providers not yet connected, and fills in the address and key name", async () => {
    replies["POST /models/providers"] = models;
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add provider" }));
    const picker = screen.getByLabelText("Provider");
    expect(within(picker).queryByText("Invented")).toBeNull(); // already connected
    expect((screen.getByLabelText(/^Address/) as HTMLInputElement).value).toBe("https://api.anthropic.com/v1");
    await userEvent.type(screen.getByLabelText(/^API key/), "sk-INVENTED");
    await userEvent.click(screen.getAllByRole("button", { name: "Add provider" })[0]);
    expect(sent("POST", "/models/providers")).toEqual({
      endpoint: "https://api.anthropic.com/v1", key: "sk-INVENTED", key_name: "ANTHROPIC_API_KEY", model: "",
    });
  });

  it("asks no key of a provider on this computer", async () => {
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add provider" }));
    await userEvent.selectOptions(screen.getByLabelText("Provider"), "http://localhost:11434/v1");
    expect(screen.queryByLabelText(/^API key/)).toBeNull();
    expect(screen.getByText(/needs no key/)).toBeTruthy();
  });

  it("says a local model runs on the server when Ombro does", async () => {
    useStore.setState({ remote: true });
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add provider" }));
    expect(screen.getByRole("option", { name: "Ollama, on the server" })).toBeTruthy();
    expect(screen.queryByText(/on this computer/)).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Provider"), "http://localhost:11434/v1");
    expect(screen.getByText(/runs on the server/)).toBeTruthy();
  });
});

describe("Settings › Crews", () => {
  beforeEach(() => useStore.setState({ settingsPage: "crews" }));

  it("shows each member's kind and model, and renames a crew", async () => {
    replies["PUT /crews/legal"] = crews;
    render(<Settings />);
    const row = (await screen.findByText("Legal Assistant")).closest(".item") as HTMLElement;
    expect(within(row).getByText("Helper")).toBeInTheDocument();
    expect(within(row).getByText("Model: local-model")).toBeInTheDocument();
    const counsel = screen.getByText("Legal Researcher").closest(".item") as HTMLElement;
    expect(within(counsel).getByText("Model: invented-chat (the default)")).toBeInTheDocument();
    expect(screen.queryByText("The default crew.")).not.toBeInTheDocument(); // a crew's description isn't shown
    expect(screen.queryByText("Ombro, the lead")).not.toBeInTheDocument(); // Ombro isn't a crew member
    await userEvent.click(screen.getByRole("button", { name: "Rename" }));
    const title = screen.getByLabelText("New title");
    await userEvent.clear(title);
    await userEvent.type(title, "Legal Team");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(sent("PUT", "/crews/legal")).toEqual({ title: "Legal Team" });
  });

  it("warns before deleting a member, and only then deletes", async () => {
    replies["/roles/legal/counsel/check"] = { blocked: null, warnings: ["An invented warning."] };
    replies["DELETE /roles/legal/counsel"] = crews;
    render(<Settings />);
    const row = (await screen.findByText("Legal Researcher")).closest(".item") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Delete" }));
    const ask = await screen.findByRole("group", { name: "Delete Legal Researcher?" });
    expect(ask).toHaveTextContent("An invented warning.");
    expect(calls.some(([m]) => m === "DELETE")).toBe(false);
    await userEvent.click(within(ask).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(calls.some(([m, p]) => m === "DELETE" && p === "/roles/legal/counsel")).toBe(true));
  });

  it("lists the same models as General, with providers, and any change wakes Save and Cancel", async () => {
    const counsel = { name: "counsel", crew: "legal", title: "Legal Researcher", kind: "specialist", model: "default",
      description: "Researches.", tools: [], skills: [], all_skills: false, soul: "You research.", path: "/x" };
    replies["GET /roles/legal/counsel"] = counsel;
    replies["PUT /roles/legal/counsel"] = { ...counsel, model: "local-model" };
    render(<Settings />);
    const row = (await screen.findByText("Legal Researcher")).closest(".item") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const model = await screen.findByLabelText("Model");
    const options = within(model).getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Use default model (invented-chat)", "invented-chat (Invented)", "local-model (Local)"]);
    const save = screen.getByRole("button", { name: "Save" });
    const cancel = screen.getByRole("button", { name: "Cancel" });
    expect(save).toBeDisabled();
    expect(cancel).toBeDisabled();
    await userEvent.selectOptions(model, "local-model");
    expect(save).toBeEnabled();
    expect(cancel).toBeEnabled();
    await userEvent.click(cancel);
    expect(model).toHaveValue("default");
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "helper");
    expect(save).toBeEnabled();
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "specialist");
    expect(save).toBeDisabled(); // back as it was: nothing to save
    await userEvent.selectOptions(model, "local-model");
    await userEvent.click(save);
    expect(sent("PUT", "/roles/legal/counsel")).toEqual({ model: "local-model" });
    expect(await screen.findByText("Saved")).toBeInTheDocument();
    expect(save).toBeDisabled();
    // A member on a model of its own can go back to following the default.
    replies["PUT /roles/legal/counsel"] = counsel;
    expect(within(model).getAllByRole("option")[0]).toHaveTextContent("Use default model (invented-chat)");
    await userEvent.selectOptions(model, "default");
    await userEvent.click(save);
    const puts = calls.filter(([m, p]) => m === "PUT" && p === "/roles/legal/counsel");
    expect(puts.at(-1)?.[2]).toEqual({ model: "default" });
  });

  it("renames a member and makes them a helper in one save, then follows the new name", async () => {
    const counsel = { name: "counsel", crew: "legal", title: "Legal Researcher", kind: "specialist", model: "default",
      description: "Researches.", tools: [], skills: [], all_skills: false, soul: "You research.", path: "/x" };
    const renamed = { ...counsel, name: "case-reader", title: "Case Reader", kind: "helper" };
    replies["GET /roles/legal/counsel"] = counsel;
    replies["PUT /roles/legal/counsel"] = renamed;
    replies["GET /roles/legal/case-reader"] = renamed;
    render(<Settings />);
    const row = (await screen.findByText("Legal Researcher")).closest(".item") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const name = await screen.findByLabelText("Name");
    await userEvent.clear(name);
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled(); // a member needs a name
    await userEvent.type(name, "Case Reader");
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "helper");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(sent("PUT", "/roles/legal/counsel")).toEqual({ title: "Case Reader", kind: "helper" });
    expect(await screen.findByRole("heading", { name: "Legal Crew – Case Reader" })).toBeInTheDocument();
    await waitFor(() => expect(calls.some(([m, p]) => m === "GET" && p === "/roles/legal/case-reader")).toBe(true));
  });

  it("shows a refused rename", async () => {
    const counsel = { name: "counsel", crew: "legal", title: "Legal Researcher", kind: "specialist", model: "default",
      description: "Researches.", tools: [], skills: [], all_skills: false, soul: "You research.", path: "/x" };
    replies["GET /roles/legal/counsel"] = counsel;
    replies["PUT /roles/legal/counsel"] = new Error("The Legal Crew already has a member called Legal Assistant.");
    render(<Settings />);
    const row = (await screen.findByText("Legal Researcher")).closest(".item") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    const name = await screen.findByLabelText("Name");
    await userEvent.clear(name);
    await userEvent.type(name, "Legal Assistant");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/already has a member called Legal Assistant/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Cancel" })).toBeEnabled(); // the edit is still there
  });

  it("starts a new member as a chat", async () => {
    const newMember = vi.fn(async () => undefined);
    useStore.setState({ newMember });
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "New crew member" }));
    expect(newMember).toHaveBeenCalledWith("legal");
  });
});

describe("Settings › Folders, Tools and Skills", () => {
  it("lists folders by a short path and stops sharing one", async () => {
    useStore.setState({ settingsPage: "folders" });
    replies["DELETE /folders/big-inc"] = { ...folders, folders: [] };
    render(<Settings />);
    expect(await screen.findByText("~/Projects/big-inc")).toBeInTheDocument();
    expect(screen.getByText("Can read and write")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes" }));
    await waitFor(() => expect(screen.getByText("No folders are shared yet.")).toBeInTheDocument());
  });

  it("adds an online tool with a secret header, then signs in", async () => {
    useStore.setState({ settingsPage: "tools" });
    const opened = vi.spyOn(window, "open").mockImplementation(() => null);
    replies["POST /tools/servers"] = { ...tools, added: "sheets" };
    replies["POST /tools/servers/sheets/sign-in"] = { url: "https://auth.invented.invalid/authorize", state: "waiting" };
    render(<Settings />);
    expect(await screen.findByText("Up to 60 calls a job")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add a tool" }));
    await userEvent.type(screen.getByLabelText(/^Name/), "sheets");
    await userEvent.type(screen.getByLabelText(/^Address/), "https://mcp.sheets.invalid");
    await userEvent.click(screen.getByRole("button", { name: "Add a header" }));
    await userEvent.type(screen.getByLabelText("Secret header name"), "Authorization");
    await userEvent.type(screen.getByLabelText("Secret header value"), "sk-INVENTED");
    await userEvent.click(screen.getByRole("button", { name: "Authenticate & Add" }));
    await waitFor(() => expect(opened).toHaveBeenCalledWith("https://auth.invented.invalid/authorize", "_blank", "noopener"));
    expect(sent("POST", "/tools/servers")).toEqual({ name: "sheets", url: "https://mcp.sheets.invalid", command: undefined,
      secrets: { Authorization: "sk-INVENTED" }, keep: [] });
    opened.mockRestore();
  });

  it("chooses web search in the browser, warns about Google, and asks Kagi for its session link", async () => {
    useStore.setState({ settingsPage: "tools" });
    replies["PUT /tools/web.search"] = tools;
    render(<Settings />);
    expect(await screen.findByText(/Built in, using DuckDuckGo/)).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Edit" })[0]);
    await userEvent.click(screen.getByRole("button", { name: "In the browser" }));
    const engine = screen.getByLabelText("Search engine");
    expect(within(engine).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "DuckDuckGo (default)", "Bing", "Ecosia", "Startpage", "Kagi", "Brave Search", "Qwant", "Google", "Other…",
    ]);
    await userEvent.selectOptions(engine, "google");
    expect(screen.getByText(/Google often turns away a browser that's automated/)).toBeInTheDocument();
    await userEvent.selectOptions(engine, "qwant");
    expect(screen.getByText(/Qwant sometimes turns away a browser that's automated/)).toBeInTheDocument();
    await userEvent.selectOptions(engine, "kagi");
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Your Kagi session link"), "https://kagi.com/search?token=INVENTED");
    await userEvent.click(save);
    await waitFor(() => expect(sent("PUT", "/tools/web.search")).toEqual({
      provider: "browser", engine: "kagi", kagi: "https://kagi.com/search?token=INVENTED", max_calls: undefined }));
  });

  it("chooses a search service: a key where it needs one, an address for another", async () => {
    useStore.setState({ settingsPage: "tools" });
    replies["PUT /tools/web.search"] = tools;
    render(<Settings />);
    await screen.findByText(/Built in, using DuckDuckGo/);
    await userEvent.click(screen.getAllByRole("button", { name: "Edit" })[0]);
    const service = screen.getByLabelText("Service");
    await userEvent.selectOptions(service, "brave");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled(); // no Brave key yet
    await userEvent.selectOptions(service, "tavily");
    expect(screen.getByText(/A key is kept/)).toBeInTheDocument();
    await userEvent.selectOptions(service, "custom");
    await userEvent.type(screen.getByLabelText(/^Address/), "https://api.invented.invalid/s?q={{query}");
    await userEvent.selectOptions(screen.getByLabelText("How the key is sent"), "header");
    await userEvent.type(screen.getByLabelText("Header name"), "X-Key");
    await userEvent.type(screen.getByLabelText(/^Key/), "sk-INVENTED");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent("PUT", "/tools/web.search")).toEqual({
      provider: "custom", key: "sk-INVENTED", endpoint: "https://api.invented.invalid/s?q={query}", send_key: "header:X-Key", max_calls: undefined }));
  });

  it("reads pages through a service, with a key only where it needs one", async () => {
    useStore.setState({ settingsPage: "tools" });
    replies["PUT /tools/web.fetch"] = tools;
    replies["/keys"] = { keys: [{ name: "TAVILY_API_KEY", set: true, source: null, used_by: [] }], sign_ins: [], file: "/x" };
    render(<Settings />);
    await screen.findByText(/Built in, using DuckDuckGo/);
    await userEvent.click(screen.getAllByRole("button", { name: "Edit" })[1]);
    const provider = screen.getByLabelText("Provider");
    expect(within(provider).getAllByRole("option").map((o) => o.textContent)).toEqual([
      "In the browser (free)", "Tavily (needs a key)", "Exa (needs a key)", "Serper (needs a key)",
      "Jina Reader (free, a key optional)", "Firecrawl (paid, needs a key)",
    ]);
    await userEvent.selectOptions(provider, "exa");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.selectOptions(provider, "jina");
    expect(screen.getByLabelText(/^Key/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled(); // works without a key
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(sent("PUT", "/tools/web.fetch")).toEqual({ provider: "jina", key: undefined, max_calls: undefined }));
  });

  it("adds a program, then shows what its tools claim and keeps your yes", async () => {
    useStore.setState({ settingsPage: "tools" });
    const sheets: ServerRow = { server: "sheets", url: null, command: "uvx", args: ["invented-sheets==1.0.0"], secrets: [],
      sign_in: null, signing_in: false, problem: null };
    replies["POST /tools/servers"] = { ...tools, servers: [remote, sheets], added: "sheets" };
    const claim = { tool: "add_row", description: "Add a row.", claims: "internal", class: "external", class_from: "unconfirmed" };
    replies["GET /tools/servers/sheets/claims"] = { tools: [claim], unconfirmed: ["add_row"], problem: null };
    replies["POST /tools/servers/sheets/claims"] = { tools: [{ ...claim, class: "internal", class_from: "marking" }],
      unconfirmed: [], problem: null };
    render(<Settings />);
    expect(await screen.findByText("Up to 60 calls a job")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add a tool" }));
    await userEvent.selectOptions(screen.getByLabelText("Type"), "local");
    await userEvent.type(screen.getByLabelText(/^Name/), "sheets");
    await userEvent.type(screen.getByLabelText(/^Command/), "uvx invented-sheets==1.0.0");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(await screen.findByText(/they change things but stay inside your/)).toBeInTheDocument();
    expect(screen.getByText(/Until you confirm it, these count as reaching outside/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Confirm they stay inside" }));
    expect(sent("POST", "/tools/servers/sheets/claims")).toEqual({ tools: ["add_row"] });
    expect(await screen.findByText(/Nothing to confirm/)).toBeInTheDocument();
  });

  it("lists a web API and adds another, key and all", async () => {
    useStore.setState({ settingsPage: "tools" });
    replies["POST /tools/apis"] = tools;
    render(<Settings />);
    expect(await screen.findByText("Only looks things up")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add a tool" }));
    await userEvent.selectOptions(screen.getByLabelText("Type"), "api");
    await userEvent.type(screen.getByLabelText(/^Name/), "weather");
    await userEvent.type(screen.getByLabelText(/^Address/), "http://127.0.0.1:8080/api");
    expect(screen.getByText(/the key travels unencrypted/)).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Key"), "wk-INVENTED");
    await userEvent.selectOptions(screen.getByLabelText("How the key is sent"), "header");
    await userEvent.type(screen.getByLabelText("Header name"), "X-API-Key");
    await userEvent.type(screen.getByLabelText(/^What it's for/), "Invented weather.");
    const gets = screen.getByLabelText("Do GET requests to this API only look things up?");
    expect(gets).toHaveValue("yes");
    await userEvent.selectOptions(gets, "no");
    expect(screen.getByLabelText("Limit calls a job may make")).toHaveValue(null); // blank: not counted
    await userEvent.type(screen.getByLabelText("Limit calls a job may make"), "50"); // it bills per call
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(sent("POST", "/tools/apis")).toEqual({ name: "weather", url: "http://127.0.0.1:8080/api", key: "wk-INVENTED",
      send_key: "header", key_param: "X-API-Key", about: "Invented weather.", how_to: "", access: "external",
      get_looks_up: false, max_calls: 50 });
  });

  it("connects a Composio account by its key, and lists its services", async () => {
    useStore.setState({ settingsPage: "tools" });
    replies["PUT /tools/composio"] = { ...tools, composio: { key: "COMPOSIO_API_KEY", key_set: true, access: "external",
      problem: null, dashboard: "https://dashboard.composio.dev", toolkits: [
        { slug: "googledocs", title: "Google Docs", active: true, status: "active", tools: 31 },
        { slug: "gmail", title: "Gmail", active: false, status: "expired", tools: 60 }] } };
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Connect my Composio account" }));
    await userEvent.type(screen.getByLabelText("Composio API key"), "ak_INVENTED");
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(sent("PUT", "/tools/composio")).toEqual({ key: "ak_INVENTED" });
    expect(await screen.findByText("Google Docs (via Composio)")).toBeInTheDocument();
    expect(screen.getByText("31 tools")).toBeInTheDocument();
    expect(screen.getByText(/Connection expired/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect my Composio account" })).not.toBeInTheDocument();
  });

  it("writes a new skill", async () => {
    useStore.setState({ settingsPage: "skills" });
    replies["POST /skills"] = library;
    render(<Settings />);
    expect(await screen.findByText("Legal Crew")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "New skill" }));
    await userEvent.type(screen.getByLabelText(/^Name/), "Tone check");
    await userEvent.type(screen.getByLabelText(/^What it does/), "Checks the tone.");
    await userEvent.type(screen.getByLabelText(/^Instructions/), "Read it aloud.");
    await userEvent.click(screen.getByRole("button", { name: "Add skill" }));
    expect(sent("POST", "/skills")).toEqual({ title: "Tone check", description: "Checks the tone.", body: "Read it aloud." });
  });

  it("takes a whole SKILL.md pasted into the instructions", async () => {
    useStore.setState({ settingsPage: "skills" });
    replies["POST /skills"] = library;
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "New skill" }));
    const add = screen.getByRole("button", { name: "Add skill" });
    expect(add).toBeDisabled();
    const pasted = "---\nname: tone-check\ndescription: Checks the tone.\n---\nRead it aloud.";
    await userEvent.click(screen.getByLabelText(/^Instructions/));
    await userEvent.paste(pasted);
    expect(add).toBeEnabled(); // the name and description come from its front matter
    await userEvent.click(add);
    expect(sent("POST", "/skills")).toEqual({ title: "", description: "", body: pasted });
  });

  it("adds a skill from a folder, then gives it to the members with a list", async () => {
    useStore.setState({ settingsPage: "skills" });
    const folder = { folder: "kettle-survey", path: "/Users/ada/Skills/kettle-survey",
      files: { "SKILL.md": "---\nname: kettle-survey\ndescription: Surveys kettles.\n---\nBoil one." }, skipped: ["scripts/boil.sh"] };
    readSkillFolder.mockResolvedValue(folder);
    const view = { name: "kettle-survey", replaces: false, flags: [], references: [], skipped: ["scripts/boil.sh"],
      text: folder.files["SKILL.md"], diff: null };
    replies["POST /skills/import"] = view;
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add from a folder" }));
    expect(await screen.findByText("Kettle survey: new to your library")).toBeInTheDocument();
    expect(screen.getByText(/Not copied .*scripts\/boil\.sh/)).toBeInTheDocument();
    expect(sent("POST", "/skills/import")).toEqual({ ...folder, add: false });
    replies["POST /skills/import"] = { ...view, ...library, added: "kettle-survey", kept: null, not_given: ["legal/counsel"] };
    await userEvent.click(screen.getByRole("button", { name: "Add skill" }));
    expect(await screen.findByText(/doesn't get it yet: Legal Researcher \(Legal Crew\)/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Give it to them" }));
    await waitFor(() => expect(sent("POST", "/skills/kettle-survey/give")).toEqual({ role: "legal/counsel" }));
    expect(await screen.findByText("Every crew member uses it now.")).toBeInTheDocument();
  });

  it("checks a pasted skill before adding it", async () => {
    useStore.setState({ settingsPage: "skills" });
    const text = "---\nname: tone-check\ndescription: Checks the tone.\n---\nRead it aloud.";
    replies["POST /skills/import"] = { name: "tone-check", replaces: false, flags: [], references: [], skipped: [], text, diff: null };
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Paste a skill" }));
    await userEvent.click(screen.getByLabelText("The skill's SKILL.md"));
    await userEvent.paste(text);
    await userEvent.click(screen.getByRole("button", { name: "Check it" }));
    expect(await screen.findByText("Tone check: new to your library")).toBeInTheDocument();
    expect(sent("POST", "/skills/import")).toEqual({ folder: "pasted", path: "pasted text", files: { "SKILL.md": text }, add: false });
    replies["POST /skills/import"] = { ...(replies["POST /skills/import"] as object), ...library, added: "tone-check", kept: null, not_given: [] };
    await userEvent.click(screen.getByRole("button", { name: "Add skill" }));
    expect(await screen.findByText("Added Tone check")).toBeInTheDocument();
    expect(calls.filter(([m, p]) => m === "POST" && p === "/skills/import").at(-1)?.[2]).toMatchObject({ files: { "SKILL.md": text }, add: true });
  });

  it("sends a .skill file as it is, and a SKILL.md as its text", async () => {
    useStore.setState({ settingsPage: "skills" });
    replies["POST /skills/import"] = { name: "kettle-survey", replaces: false, flags: [], references: [], skipped: [], text: "x", diff: null };
    render(<Settings />);
    await screen.findByRole("button", { name: "Add from a file" });
    const input = screen.getByLabelText("A skill's file") as HTMLInputElement;
    await userEvent.upload(input, new File([new Uint8Array([80, 75, 3, 4])], "kettle-survey.skill"));
    await waitFor(() => expect(sent("POST", "/skills/import")).toEqual({ archive: "UEsDBA==", path: "kettle-survey.skill", add: false }));
    expect(await screen.findByText("From kettle-survey.skill")).toBeInTheDocument();
  });

  const readyMade = { skills: [
    { name: "job-search", title: "Job search", summary: "Finds roles that fit each morning.", version: "1.2",
      use_case: "https://ombro.app/use-cases/job-search/" },
    { name: "away-day", title: "Team away day", summary: "Finds and compares venues.", version: "1.1", use_case: null },
  ], problem: null };

  it("installs a ready-made skill in one click, and it leaves the list", async () => {
    useStore.setState({ settingsPage: "skills" });
    replies["/skill-catalogue"] = readyMade;
    const view = { name: "job-search", replaces: false, flags: [], references: ["references/digest.md"], skipped: [], text: "x", diff: null };
    replies["POST /skill-catalogue/job-search"] = (body: { add: boolean }) => {
      if (!body.add) return view; // checked first: no flags, nothing replaced, so it is added at once
      replies["/skill-catalogue"] = { ...readyMade, skills: readyMade.skills.slice(1) };
      return { ...view, ...library, added: "job-search", kept: null, not_given: [] };
    };
    render(<Settings />);
    expect(await screen.findByRole("heading", { name: "Ready-made skills by Ombro" })).toBeInTheDocument();
    expect(screen.getByText("Finds roles that fit each morning.")).toBeInTheDocument();
    const installs = screen.getAllByRole("button", { name: "Install" });
    await userEvent.click(installs[0]);
    expect(await screen.findByText("Added Job search")).toBeInTheDocument();
    expect(calls.filter(([m, p]) => m === "POST" && p === "/skill-catalogue/job-search").map((c) => c[2]))
      .toEqual([{ add: false }, { add: true }]);
    await waitFor(() => expect(screen.queryByText("Finds roles that fit each morning.")).not.toBeInTheDocument());
    expect(screen.getByText("Finds and compares venues.")).toBeInTheDocument();
  });

  it("shows a ready-made skill first when it would replace one you have", async () => {
    useStore.setState({ settingsPage: "skills" });
    replies["/skill-catalogue"] = readyMade;
    replies["POST /skill-catalogue/away-day"] = { name: "away-day", replaces: true, flags: [], references: [], skipped: [],
      text: "x", diff: "-old\n+new" };
    render(<Settings />);
    await screen.findByText("Finds and compares venues.");
    await userEvent.click(screen.getAllByRole("button", { name: "Install" })[1]);
    expect(await screen.findByText("Away day: a new version of the skill you have")).toBeInTheDocument();
    expect(screen.getByText("From Ombro's ready-made skills, version 1.1")).toBeInTheDocument();
    expect(calls.filter(([m, p]) => m === "POST" && p === "/skill-catalogue/away-day")).toHaveLength(1);
    replies["POST /skill-catalogue/away-day"] = { ...library, name: "away-day", replaces: true, flags: [], references: [],
      skipped: [], text: "x", diff: null, added: "away-day", kept: "/home/skills/Archive/away-day/1", not_given: [] };
    await userEvent.click(screen.getByRole("button", { name: "Replace it" }));
    await waitFor(() => expect(calls.filter(([m, p]) => m === "POST" && p === "/skill-catalogue/away-day").at(-1)?.[2])
      .toEqual({ add: true }));
  });

  it("says quietly when the ready-made skills can't be read", async () => {
    useStore.setState({ settingsPage: "skills" });
    replies["/skill-catalogue"] = { skills: [], problem: "The skills library couldn't be reached (ConnectError)." };
    render(<Settings />);
    expect(await screen.findByText("The skills library couldn't be reached (ConnectError).")).toBeInTheDocument();
  });

  it("says when a folder can't be read", async () => {
    useStore.setState({ settingsPage: "skills" });
    readSkillFolder.mockRejectedValue("There's no SKILL.md in /Users/ada/Downloads. Choose the folder that holds it.");
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add from a folder" }));
    expect(await screen.findByText(/There's no SKILL.md/)).toBeInTheDocument();
  });
});

describe("Settings › Crews: the red team", () => {
  beforeEach(() => useStore.setState({ settingsPage: "crews" }));

  it("sits beside Ombro, on, and its switch turns it off at once", async () => {
    replies["PUT /red-team"] = { ...crews, red_team: { ...crews.red_team!, enabled: false } };
    render(<Settings />);
    const row = (await screen.findByText("Red team")).closest(".item") as HTMLElement;
    expect(screen.getByRole("heading", { name: "Beside Ombro" })).toBeInTheDocument();
    expect(within(row).getByText("On")).toBeInTheDocument();
    expect(within(row).getByText("Model: invented-chat (the default)")).toBeInTheDocument();
    const toggle = within(row).getByRole("switch", { name: "Use the Red team" });
    expect(toggle).toBeChecked();
    await userEvent.click(toggle);
    expect(sent("PUT", "/red-team")).toEqual({ enabled: false });
    expect(await within(row).findByText("Off")).toBeInTheDocument();
    expect(within(row).getByRole("switch", { name: "Use the Red team" })).not.toBeChecked();
    expect(within(row).getByRole("button", { name: "Edit" })).toBeInTheDocument();
  });

  it("edits its model and notes, its character shown but not editable", async () => {
    replies["PUT /red-team"] = (body: { model: string; notes: string }) => ({
      ...crews,
      red_team: { ...crews.red_team!, ...body },
    });
    render(<Settings />);
    const row = (await screen.findByText("Red team")).closest(".item") as HTMLElement;
    await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
    expect(await screen.findByText("Find what's wrong with a plan.")).toBeInTheDocument();
    expect(screen.getByText(/a model from a different company/)).toBeInTheDocument();
    expect(screen.getByRole("switch")).toBeChecked();
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText("Model"), "local-model");
    await userEvent.type(screen.getByLabelText("Your notes"), "Check prices.");
    await userEvent.click(save);
    expect(sent("PUT", "/red-team")).toEqual({ model: "local-model", notes: "Check prices." });
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });
});

describe("Settings › Crews: the default", () => {
  it("makes another crew the default", async () => {
    useStore.setState({ settingsPage: "crews" });
    const two = { ...crews, crews: [...crews.crews, { name: "default", title: "Default Crew", description: "", default: true, roles: [] }] };
    replies["/crews"] = two;
    replies["PUT /crews/legal/default"] = { ...two, default_crew: "legal",
      crews: two.crews.map((c) => ({ ...c, default: c.name === "legal" })) };
    render(<Settings />);
    expect(await screen.findByText("Default crew")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Make default" }));
    expect(sent("PUT", "/crews/legal/default")).toEqual({});
    await waitFor(() => expect(screen.getAllByRole("button", { name: "Make default" })).toHaveLength(1));
  });
});

const circleView: CircleView = {
  me: { name: "Ada Lovelace", key: "ed25519:x", fingerprint: "river-amber-seven", id: "ada-7f3a" },
  folders: [
    { name: "marketing", path: "/Users/ada/Dropbox/Marketing", reachable: true, refused: { "not signed": 2 }, members: [
      { id: "bob-91c2", name: "Bob Smith", state: "accepted", key_changed: false, fingerprint: "tea-lamp-ox" },
      { id: "anne-04de", name: "Anne Lee", state: "waiting", key_changed: false, fingerprint: "elm-fig-jar" },
    ] },
  ],
  people: [
    { id: "bob-91c2", name: "Bob Smith", folders: ["marketing"], state: "accepted", about: "Finance", fingerprint: "tea-lamp-ox", new: 2 },
    { id: "anne-04de", name: "Anne Lee", folders: ["marketing"], state: "waiting", about: "", fingerprint: "elm-fig-jar", new: 0 },
  ],
  new: 2,
};

describe("Settings › Your circle", () => {
  beforeEach(() => {
    replies["/circle"] = circleView;
    replies["/circle/updates"] = [
      { id: "u1", from: "bob-91c2", name: "Bob Smith", sent: "2026-11-28T14:02:11Z", text: "The deck is final.", source: null, muted: false },
    ];
    useStore.setState({ settingsPage: "circle", circle: circleView });
  });

  it("shows you, the people, the folders, what arrived and what was refused", async () => {
    render(<Settings />);
    expect(await screen.findByText("river-amber-seven")).toBeInTheDocument();
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual(["Your Ombro", "People in your circle", "Shared folders for updates", "What arrived"]);
    expect(screen.queryByText(/new update/)).not.toBeInTheDocument(); // updates are ambient: no counts
    expect(screen.getByLabelText("What Bob Smith cares about")).toHaveValue("Finance");
    expect(await screen.findByText("The deck is final.")).toBeInTheDocument();
    expect(screen.getByText(/2 files in marketing were ignored: not signed\./)).toBeInTheDocument();
    expect(screen.getByText(/an update can't be recalled/)).toBeInTheDocument();
    expect(calls.some(([, p]) => p === "/circle/viewed")).toBe(false);
  });

  it("accepts someone waiting, saves what a person cares about, and forgets an update", async () => {
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Accept" }));
    expect(sent("PUT", "/circle/folders/marketing/members/anne-04de")).toEqual({ state: "accept" });
    const about = screen.getByLabelText("What Bob Smith cares about");
    await userEvent.clear(about);
    await userEvent.type(about, "Investors");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(sent("PUT", "/circle/people/bob-91c2")).toEqual({ about: "Investors" });
    await userEvent.click(await screen.findByRole("button", { name: "Forget" }));
    expect(calls.some(([m, p]) => m === "DELETE" && p === "/circle/updates/u1")).toBe(true);
  });

  it("offers a note to copy, once, just below your Ombro", async () => {
    render(<Settings />);
    const note = await screen.findByText(/need Ombro too/);
    expect(screen.getAllByText(/need Ombro too/)).toHaveLength(1);
    const yours = screen.getByRole("heading", { name: "Your Ombro" });
    const people = screen.getByRole("heading", { name: "People in your circle" });
    expect(yours.compareDocumentPosition(note) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(note.compareDocumentPosition(people) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("offers to add a shared folder even with none yet, under its explanation", async () => {
    const empty = { ...circleView, folders: [], people: [], new: 0 };
    replies["/circle"] = empty;
    useStore.setState({ circle: empty });
    render(<Settings />);
    expect(await screen.findByRole("heading", { name: "Shared folders for updates" })).toBeInTheDocument();
    expect(screen.getByText(/where each Ombro in your circle leaves its updates/)).toBeInTheDocument();
    expect(screen.getByText(/where each Ombro in your circle/)).toHaveClass("lede"); // as the page's own words
    expect(screen.getByRole("button", { name: "Add a shared folder for updates" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Add a/ })).not.toBeInTheDocument();
  });

  it("keeps a folder's name as typed, and sends the short name commands use", async () => {
    replies["POST /circle/folders"] = {};
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add a shared folder for updates" }));
    await userEvent.type(screen.getByLabelText(/^Folder/), "/Users/ada/Dropbox/Launch");
    const name = screen.getByLabelText(/^Name/);
    await userEvent.type(name, "Launch Team");
    expect(name).toHaveValue("Launch Team"); // not lowered as you type
    expect(screen.getByText(/Commands call it launch-team\./)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add it" }));
    expect(sent("POST", "/circle/folders")).toEqual({ path: "/Users/ada/Dropbox/Launch", name: "launch-team" });
    expect(folderSlug("  Anne ")).toBe("anne");
    expect(folderSlug("Bob & Anne's")).toBe("bob-anne-s");
    expect(folderSlug("")).toBe("");
  });

  it("says a server without Your circle needs updating, instead of loading for ever", async () => {
    replies["/circle"] = new ApiError(404, "404");
    useStore.setState({ circle: null, circleProblem: "", remote: true, serverVersion: "0.5.2" });
    render(<Settings />);
    expect(
      await screen.findByText(
        "The server runs Ombro 0.5.2, which doesn't have additional features that would appear here yet. Update Ombro on the server to use it.",
      ),
    ).toHaveClass("notice"); // something to know, not an error
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText("Loading…")).not.toBeInTheDocument();
  });

  it("says when an update was sent", () => {
    expect(sentWhen("2026-11-28T14:02:11Z", new Date("2026-11-29T10:00:00Z"))).toBe("yesterday");
  });
});

describe("Settings › Watching", () => {
  const watching = {
    watches: [{ name: "calendar", title: "Calendar", source: "calendar", every: "15m 00s", calendars: ["google-2"],
      folder: "", rules_note: "", sites: [], rule: "Clashes and travel.", enabled: true, catch_up: true, problem: null,
      looked: null }],
    calendars: [{ name: "google", title: "Mark", host: "calendar.google.com" },
      { name: "google-2", title: "Linda and Mark", host: "calendar.google.com" }],
    tokens_today: 14000, allowance: 60000,
    upcoming: [{ key: "2026-12-18T1000:meeting", day: "2026-12-18", time: "10:00", text: "Meeting in Manchester", source: "from chat, 14 Dec" }],
    not_interested: ["2026-12-14: Alert: Standing 1:1 moved"], composio: false, folders: [{ name: "vault", path: "/Users/ada/Documents/notes" }],
  };

  beforeEach(() => {
    replies["/watches"] = watching;
    replies["/preferences"] = { ...prefs, proactivity: "attentive", quiet_hours: "22:00-07:30", digest_at: "07:30" };
    useStore.setState({ settingsPage: "watching" });
  });

  it("shows the level, the digest, quiet hours and today's tokens, and saves a new level", async () => {
    render(<Settings />);
    const level = await screen.findByLabelText("Proactivity");
    expect([...(level as HTMLSelectElement).options].map((o) => o.text)).toEqual(["Off", "Attentive (default)", "Keen"]);
    expect(screen.getByLabelText("Morning digest time")).toHaveValue("07:30");
    expect(screen.getByLabelText("Quiet from")).toHaveValue("22:00");
    expect(screen.getByText("Watches used 14k of 60k tokens today.")).toBeInTheDocument();
    replies["PUT /preferences"] = { ...prefs, proactivity: "keen" };
    await userEvent.selectOptions(level, "keen");
    expect(sent("PUT", "/preferences")).toEqual({ proactivity: "keen" });
  });

  it("lists calendars by their own titles and adds one from its link", async () => {
    render(<Settings />);
    expect((await screen.findAllByText("Linda and Mark"))[0]).toHaveClass("item-name");
    expect(screen.getAllByText("calendar.google.com")).toHaveLength(2);
    replies["POST /calendars"] = { ...watching, name: "family", title: "Family", events: 12 };
    await userEvent.type(screen.getByLabelText("Calendar link"), "webcal://outlook.invalid/x.ics");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(sent("POST", "/calendars")).toEqual({ url: "webcal://outlook.invalid/x.ics" });
    expect(await screen.findByText("Added Family: 12 events in the next two weeks.")).toBeInTheDocument();
  });

  it("says what a watch looks at and how often, in words", async () => {
    render(<Settings />);
    const row = (await screen.findByRole("switch", { name: "Calendar on" })).closest(".item") as HTMLElement;
    expect(row).toHaveTextContent("Linda and Mark·every 15 minutes·Clashes and travel.");
    expect([everyWords("6h 00m"), everyWords("1h 30m"), everyWords("1m 00s")]).toEqual(["6 hours", "1 hour 30 minutes", "1 minute"]);
  });

  it("adds a calendar watch: every calendar ticked to begin with, and named only when some are left out", async () => {
    render(<Settings />);
    replies["POST /watches"] = watching;
    const add = async () => userEvent.click(await screen.findByRole("button", { name: "Add new" }));
    const save = async () => userEvent.click(screen.getByRole("button", { name: "Save" }));
    await add();
    await userEvent.type(screen.getByLabelText("What to watch for"), "Birthdays");
    await save();
    expect(lastSent("POST", "/watches")).toEqual({ source: "calendar", rule: "Birthdays", calendars: [], folder: "", sites: [] });
    await add();
    await userEvent.click(screen.getByRole("checkbox", { name: "Mark" }));
    await save();
    expect(lastSent("POST", "/watches")).toMatchObject({ calendars: ["google-2"] });
    await add();
    await userEvent.click(screen.getByRole("checkbox", { name: "Mark" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Linda and Mark" }));
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("adds a web watch and a folder watch", async () => {
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Add new" }));
    await userEvent.selectOptions(screen.getByLabelText("What to watch"), "web");
    await userEvent.type(screen.getByLabelText("What to watch for"), "Under £120");
    await userEvent.type(screen.getByLabelText("Which pages?"), "https://shop.invalid/dress");
    replies["POST /watches"] = watching;
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(lastSent("POST", "/watches")).toEqual({ source: "web", rule: "Under £120", calendars: [], folder: "", sites: ["https://shop.invalid/dress"] });
    await userEvent.click(await screen.findByRole("button", { name: "Add new" }));
    await userEvent.selectOptions(screen.getByLabelText("What to watch"), "folder");
    expect(screen.getByRole("option", { name: "~/Documents/notes" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(lastSent("POST", "/watches")).toMatchObject({ source: "folder", folder: "vault" });
    await userEvent.click(await screen.findByRole("button", { name: "Add new" }));
    await userEvent.selectOptions(screen.getByLabelText("What to watch"), "folder");
    await userEvent.click(screen.getByRole("button", { name: "added as a Connected folder" }));
    expect(useStore.getState().settingsPage).toBe("folders");
  });

  it("edits a watch in the same form, filled in, and leaves it alone on Cancel", async () => {
    const web = { ...watching.watches[0], name: "dress", title: "shop.invalid", source: "web", every: "12h 00m",
      calendars: [], sites: ["https://shop.invalid/a", "https://shop.invalid/b"], rule: "Under £120" };
    const gone = { ...web, name: "old", title: "The old folder", source: "folder", sites: [], folder: "old" };
    const own = { ...web, name: "upcoming", title: "What you've mentioned", source: "upcoming", sites: [] };
    replies["/watches"] = { ...watching, watches: [...watching.watches, web, gone, own] };
    render(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Edit Calendar" }));
    expect(screen.getByLabelText("What to watch")).toHaveValue("calendar");
    expect(screen.getByLabelText("What to watch for")).toHaveValue("Clashes and travel.");
    expect(screen.getByRole("checkbox", { name: "Mark" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Linda and Mark" })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("What to watch for")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Edit Calendar" }));
    await userEvent.type(screen.getByLabelText("What to watch for"), " Birthdays.");
    replies["PUT /watches/calendar"] = replies["/watches"];
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(lastSent("PUT", "/watches/calendar")).toEqual({ source: "calendar", rule: "Clashes and travel. Birthdays.", calendars: ["google-2"], folder: "", sites: [] });
    await userEvent.click(await screen.findByRole("button", { name: "Edit shop.invalid" }));
    expect(screen.getByLabelText("Which pages?")).toHaveValue("https://shop.invalid/a\nhttps://shop.invalid/b");
    expect(screen.getByText(/gets read every 12 hours/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit The old folder" })); // one open at a time
    expect(screen.queryByLabelText("Which pages?")).toBeNull();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled(); // its folder is gone: choose one
    expect(screen.queryByRole("button", { name: "Edit What you've mentioned" })).toBeNull(); // Ombro's own
  });

  it("checks a watch now and says what it found", async () => {
    render(<Settings />);
    replies["POST /watches/calendar/run"] = { findings: 2, raised: ["x"], problems: [] };
    await userEvent.click(await screen.findByRole("button", { name: "Check now" }));
    expect(await screen.findByText("1 new in the Hub")).toBeInTheDocument();
  });

  it("adds, changes and removes what's coming up, and forgets a not-interested line", async () => {
    render(<Settings />);
    expect(await screen.findByText(/^Fri 18 Dec 2026, 10:00/)).toBeInTheDocument();
    replies["POST /upcoming"] = watching;
    await userEvent.click(screen.getByRole("button", { name: "Edit Meeting in Manchester" }));
    expect(screen.getByLabelText("Date")).toHaveValue("2026-12-18");
    fireEvent.change(screen.getByLabelText("Time (optional)"), { target: { value: "" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(lastSent("POST", "/upcoming")).toEqual({ key: "2026-12-18T1000:meeting", day: "2026-12-18", time: "", text: "Meeting in Manchester" });
    await userEvent.click(await screen.findByRole("button", { name: "Add something" }));
    await userEvent.type(screen.getByLabelText("What is it?"), "Half day at school");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled(); // no date yet
    fireEvent.change(screen.getByLabelText("Date"), { target: { value: "2026-12-16" } });
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(lastSent("POST", "/upcoming")).toEqual({ key: "", day: "2026-12-16", time: "", text: "Half day at school" });
    replies["DELETE /upcoming/2026-12-18T1000%3Ameeting"] = { ...watching, upcoming: [] };
    await userEvent.click(await screen.findByRole("button", { name: "Remove Meeting in Manchester" }));
    expect(screen.queryByText("Meeting in Manchester")).toBeNull();
    replies["PUT /not-interested"] = { ...watching, not_interested: [] };
    const forget = screen.getByText("2026-12-14: Alert: Standing 1:1 moved").closest("li") as HTMLElement;
    await userEvent.click(within(forget).getByRole("button", { name: "Remove" }));
    expect(sent("PUT", "/not-interested")).toEqual({ lines: [] });
  });

  it("hides the rest when proactivity is off", async () => {
    replies["/preferences"] = { ...prefs, proactivity: "off" };
    render(<Settings />);
    await screen.findByLabelText("Proactivity");
    expect(screen.queryByLabelText("Morning digest time")).not.toBeInTheDocument();
  });
});
