// The Hub's rules, apart from its looks: what each filter holds, its four sections, how an item is
// named and dated, and the choices kept on this computer (the folded menu, what's hidden).

import type { HubItem } from "../api/types";
import { toolAction } from "./approvals";

export type HubFilter = "all" | "approvals" | "jobs" | "alerts" | "ideas" | "starred";
export const HUB_FILTERS: HubFilter[] = ["all", "approvals", "jobs", "alerts", "ideas", "starred"];

/** Kept on this computer: `narrow` the menu folded to its icons; `running` and `completed` whether
 * those sections show; `summary` whether a handover opens with its summary unfolded. */
export type HubPrefs = { narrow: boolean; running: boolean; completed: boolean; summary: boolean };

const KEY = "ombro.hub";
const DEFAULTS: HubPrefs = { narrow: false, running: true, completed: true, summary: true };

export function keptHubPrefs(): HubPrefs {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Record<string, unknown>;
    const pick = (k: keyof HubPrefs) => (typeof v[k] === "boolean" ? (v[k] as boolean) : DEFAULTS[k]);
    return { narrow: pick("narrow"), running: pick("running"), completed: pick("completed"), summary: pick("summary") };
  } catch {
    return DEFAULTS;
  }
}

export function keepHubPrefs(prefs: HubPrefs): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch {
    // no storage: they last until the window closes
  }
}

const TYPE_OF: Partial<Record<HubFilter, HubItem["type"]>> = { approvals: "approval", jobs: "job", alerts: "alert", ideas: "idea" };

/** The items of one type ("approvals", "jobs", "alerts", "ideas"), or all of them. */
export function ofFilter(items: HubItem[], filter: HubFilter): HubItem[] {
  const type = TYPE_OF[filter];
  return type ? items.filter((i) => i.type === type) : items;
}

export function hubItem(items: HubItem[], ref: string): HubItem | undefined {
  return items.find((i) => i.ref === ref);
}

const CLOSED_KEY = "ombro.closedCards";
const CLOSED_KEPT = 200;

/** The chat's idea cards closed on this computer, by the idea's ref: a chat shown again leaves them out. */
export function keptClosedCards(): string[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(CLOSED_KEY) ?? "[]");
    return Array.isArray(v) ? v.filter((r) => typeof r === "string") : [];
  } catch {
    return [];
  }
}

export function keepClosedCard(refs: string[], ref: string): string[] {
  const next = [...refs.filter((r) => r !== ref), ref].slice(-CLOSED_KEPT);
  try {
    localStorage.setItem(CLOSED_KEY, JSON.stringify(next));
  } catch {
    // no storage: it stays closed until the window closes
  }
  return next;
}

export type Section = { id: "running" | "new" | "starred" | "completed"; title: string; items: HubItem[] };

/** The list's sections in order. New, Starred and Completed are always there, empty or not, unless the
 * filter holds nothing at all; Running only while something runs. A starred item is in Starred as well
 * as where it belongs; the Starred filter shows that section alone. */
export function hubSections(items: HubItem[], filter: HubFilter, show: Pick<HubPrefs, "running" | "completed">): Section[] {
  const here = ofFilter(items, filter);
  if (here.length === 0 && filter !== "all") return [];
  const starred: Section = { id: "starred", title: "Starred", items: here.filter((i) => i.starred) };
  if (filter === "starred") return starred.items.length > 0 ? [starred] : [];
  const running = here.filter((i) => i.state === "running");
  return [
    ...(show.running && running.length > 0 ? [{ id: "running", title: "Running", items: running } as const] : []),
    { id: "new", title: "New", items: here.filter((i) => i.state === "new") },
    starred,
    ...(show.completed ? [{ id: "completed", title: "Completed", items: here.filter((i) => i.state === "completed") } as const] : []),
  ];
}

/** A count after a name, in brackets: nothing at all for none. */
export function counted(name: string, n: number): string {
  return n > 0 ? `${name} (${n})` : name;
}

/** What an item is called: an approval by what it will do, in words. */
export function hubTitle(i: HubItem): string {
  return i.type === "approval" && i.tool ? toolAction(i.tool) : i.title;
}

/** "14 Dec 2026 - 12:16" */
export function hubDate(iso: string | null | undefined): string {
  const d = new Date(iso ?? "");
  if (Number.isNaN(d.getTime())) return "";
  const day = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  return `${day} - ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
}
