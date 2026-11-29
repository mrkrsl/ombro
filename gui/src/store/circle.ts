// Your circle's words, shared by the page, Home and the sidebar.

import type { CircleView } from "../api/types";

/** "today", "yesterday" or "on 26 Nov", from the time it was sent. */
export function sentWhen(sent: string, now = new Date()): string {
  const d = new Date(sent);
  if (Number.isNaN(d.getTime())) return "";
  const day = (x: Date) => x.toDateString();
  if (day(d) === day(now)) return "today";
  const y = new Date(now);
  y.setDate(now.getDate() - 1);
  if (day(d) === day(y)) return "yesterday";
  return `on ${d.getDate()} ${d.toLocaleString("en-GB", { month: "short" })}`;
}

/** "2 updates from Bob", "3 updates from Bob and Anne", or "" when nothing is new. */
export function quietLine(circle: CircleView | null): string {
  if (!circle || !circle.new) return "";
  const from = circle.people.filter((p) => p.new > 0).map((p) => p.name.split(" ")[0]);
  const who = from.length <= 1 ? from[0] ?? "your circle" : `${from.slice(0, -1).join(", ")} and ${from[from.length - 1]}`;
  return `${circle.new} ${circle.new === 1 ? "update" : "updates"} from ${who}`;
}
