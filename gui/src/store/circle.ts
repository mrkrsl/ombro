// Your circle's words: when an update was sent, as the page says it.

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
