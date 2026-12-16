// Settings › Watching: what Ombro keeps an eye on. How proactive it is (Off, Attentive, Keen), the
// morning digest and quiet hours, how alerts reach you; the calendars it can read; the watches; what
// it has heard is coming (upcoming.md); and what you've said you're not interested in.

import { useState } from "react";
import type { Preferences, UpcomingRow, WatchList, WatchRow } from "../../api/types";
import { ConfirmButton } from "../../components/ConfirmButton";
import { openLink } from "../../platform";
import { useStore } from "../../store/store";
import { Field, Info, Item, Problem, Saved, shortPath, useAction, useView } from "./common";

export const LEVELS: [string, string, string][] = [
  ["off", "Off", "Ombro doesn't look ahead or keep an eye on anything by itself."],
  ["attentive", "Attentive (default)", "Tells you when something needs you, and looks things up for what's coming. Looks two days ahead."],
  ["keen", "Keen", "Looks a week ahead, does more homework, and tells you more."],
];

const KINDS: [string, string][] = [
  ["calendar", "Something in a calendar"],
  ["web", "Something on the web"],
  ["folder", "In a notes folder"],
];

const RULE_EXAMPLES: Record<string, string> = {
  calendar: "e.g. Clashes, prep I need to do, travel I should book. Ignore my standing 1:1s.",
  web: "e.g. The green dress in size 12, under £120",
  folder: "e.g. Deadlines for clients, anything overdue",
};

const COMPOSIO = "composio:googlecalendar";

const CALENDAR_GUIDE = "https://ombro.app/docs/watching/calendars/";

function thousands(n: number): string {
  return n >= 1000 ? `${Math.round(n / 1000)}k` : String(n);
}

/** A calendar as you know it: by its own title, not the name its link is kept under. */
function calendarTitle(name: string, calendars: WatchList["calendars"]): string {
  if (name === COMPOSIO) return "Google Calendar (Composio)";
  return calendars.find((c) => c.name === name)?.title ?? name;
}

/** What a watch looks at, in a few words. */
export function watchSource(w: WatchRow, calendars: WatchList["calendars"]): string {
  if (w.source === "folder") return `The ${w.folder ?? ""} folder`;
  if (w.source === "web") return (w.sites ?? []).map((s) => s.replace(/^https?:\/\/(www\.)?/, "").split("/")[0]).join(", ");
  if (w.source === "upcoming") return "What you've mentioned";
  return w.calendars.map((c) => calendarTitle(c, calendars)).join(", ") || "All calendars";
}

/** "15m 00s" → "15 minutes", "6h 00m" → "6 hours", "1h 30m" → "1 hour 30 minutes" */
export function everyWords(every: string): string {
  const units: Record<string, string> = { h: "hour", m: "minute", s: "second" };
  const parts = [...every.matchAll(/(\d+)([hms])/g)].filter((m) => Number(m[1]) > 0);
  return parts.map((m) => `${Number(m[1])} ${units[m[2]]}${Number(m[1]) === 1 ? "" : "s"}`).join(" ") || every;
}

export function Watching() {
  const view = useView<WatchList>("/watches");
  const prefs = useView<Preferences>("/preferences");
  const { run, problem } = useAction();
  const showSettings = useStore((s) => s.showSettings);
  const [saved, setSaved] = useState<Record<string, number>>({});
  const mark = (k: string) => setSaved((s) => ({ ...s, [k]: Date.now() }));
  if (!view.data || !prefs.data) return <Problem text={view.problem || prefs.problem} />;
  const w = view.data;
  const p = prefs.data;
  const level = p.proactivity ?? "attentive";

  async function setPref(key: string, value: string | boolean) {
    const next = await run((api) => api.put<Preferences>("/preferences", { [key]: value }));
    if (next) {
      prefs.set(next);
      mark(key);
    }
  }

  const [quietFrom, quietTo] = (p.quiet_hours || "").split("-");
  return (
    <>
      <h1 className="page-title">What Ombro keeps an eye on</h1>
      <p className="lede">
        Ombro can look ahead for you: at your calendar, your notes and pages you care about. It tells you only what
        matters, and goes and finds things out when that helps. Anything that would change or send something still
        follows your approval mode.
      </p>

      <section className="settings-section">
        <h2>Proactivity</h2>
        <div className="field">
          <span className="form-row tight">
            <select aria-label="Proactivity" value={level} onChange={(e) => void setPref("proactivity", e.target.value)}>
              {LEVELS.map(([v, label]) => (
                <option key={v} value={v}>
                  {label}
                </option>
              ))}
            </select>
            <Saved when={saved.proactivity ?? 0} />
          </span>
          <span className="field-hint">{LEVELS.find(([v]) => v === level)?.[2]}</span>
        </div>
        {level !== "off" && (
          <>
            <Field label="Morning digest" hint="One short note of your day, in the Hub. Leave it empty for none.">
              <span className="form-row tight">
                <input
                  aria-label="Morning digest time"
                  type="time"
                  value={p.digest_at ?? ""}
                  onChange={(e) => void setPref("digest_at", e.target.value)}
                />
                <Saved when={saved.digest_at ?? 0} />
              </span>
            </Field>
            <Field label="Quiet hours" hint="Alerts wait until they end, unless they'd be too late by then.">
              <span className="form-row tight">
                <input
                  aria-label="Quiet from"
                  type="time"
                  value={quietFrom ?? ""}
                  onChange={(e) => void setPref("quiet_hours", e.target.value && quietTo ? `${e.target.value}-${quietTo}` : "")}
                />
                <span className="muted">to</span>
                <input
                  aria-label="Quiet until"
                  type="time"
                  value={quietTo ?? ""}
                  onChange={(e) => void setPref("quiet_hours", quietFrom && e.target.value ? `${quietFrom}-${e.target.value}` : "")}
                />
                <Saved when={saved.quiet_hours ?? 0} />
              </span>
            </Field>
            <div className="field">
              <label className="switch">
                <span>Notifications on this computer</span>
                <input
                  type="checkbox"
                  role="switch"
                  checked={p.notifications}
                  onChange={(e) => void setPref("notifications", e.target.checked)}
                />
              </label>
              <span className="field-hint">
                Alerts that can't wait, jobs that finish and approvals.{" "}
                <button className="link-button" onClick={() => showSettings("chat-apps")}>
                  Chat apps
                </button>{" "}
                can tell you on your phone too.
              </span>
            </div>
            <p className="field-hint">
              Watches used {thousands(w.tokens_today)} of {thousands(w.allowance)} tokens today.
            </p>
          </>
        )}
      </section>

      <Calendars view={w} onChange={view.set} />
      <Watches view={w} onChange={view.set} />
      <Upcoming view={w} onChange={view.set} />
      <NotInterested view={w} onChange={view.set} />
      <Problem text={problem} />
    </>
  );
}

function Calendars({ view, onChange }: { view: WatchList; onChange: (v: WatchList) => void }) {
  const { run, problem } = useAction();
  const showSettings = useStore((s) => s.showSettings);
  const [link, setLink] = useState("");
  const [added, setAdded] = useState("");
  return (
    <section className="settings-section">
      <h2>
        Calendars{" "}
        <Info label="About calendar links">
          <p>
            Your calendar's secret link (iCal or ICS) lets Ombro read it without signing in. It's kept with your
            keys and never shown again.
          </p>
          <p>
            <a href={CALENDAR_GUIDE} onClick={(e) => { e.preventDefault(); void openLink(CALENDAR_GUIDE); }}>
              How to find your calendar's link
            </a>
          </p>
        </Info>
      </h2>
      {view.calendars.length === 0 && <p className="field-hint">No calendar yet.</p>}
      <div className="rows">
        {view.calendars.map((c) => (
          <Item
            key={c.name}
            name={c.title}
            details={[c.host]}
            actions={
              <ConfirmButton
                label="Remove"
                className="text-button strong"
                ask="Forget this calendar's link?"
                onConfirm={async () => {
                  const v = await run((api) => api.del<WatchList>(`/calendars/${encodeURIComponent(c.name)}`));
                  if (v) onChange(v);
                }}
              />
            }
          />
        ))}
      </div>
      <Field label="Add a calendar" hint="Paste its secret ICS link (https:// or webcal://). Ombro reads it once to check.">
        <span className="form-row">
          <input
            className="text-input"
            aria-label="Calendar link"
            placeholder="https://calendar.google.com/calendar/ical/…/basic.ics"
            value={link}
            onChange={(e) => setLink(e.target.value)}
          />
          <button
            className="primary small"
            disabled={!link.trim()}
            onClick={async () => {
              const v = await run((api) => api.post<WatchList & { title: string; events: number }>("/calendars", { url: link.trim() }));
              if (v) {
                onChange(v);
                setLink("");
                setAdded(`Added ${v.title}: ${v.events} event${v.events === 1 ? "" : "s"} in the next two weeks.`);
              }
            }}
          >
            Add
          </button>
        </span>
      </Field>
      {added && <p className="field-hint">{added}</p>}
      <p className="field-hint">
        {view.composio ? (
          "Google Calendar connected in Composio can be watched too: choose it when you add a calendar watch."
        ) : (
          <>
            Or connect Google Calendar through Composio in{" "}
            <button className="link-button" onClick={() => showSettings("tools")}>
              Tools
            </button>
            .
          </>
        )}
      </p>
      <Problem text={problem} />
    </section>
  );
}

function Watches({ view, onChange }: { view: WatchList; onChange: (v: WatchList) => void }) {
  const { run, problem } = useAction();
  const [open, setOpen] = useState<string | null>(null); // the watch being edited, by name; "" a new one
  const done = (v: WatchList) => {
    onChange(v);
    setOpen(null);
  };
  const [checked, setChecked] = useState<Record<string, string>>({});
  return (
    <section className="settings-section">
      <h2>What Ombro watches</h2>
      <p className="lede">
        Define things that you want Ombro to regularly watch for here. These could be changes on websites, something
        specific in one of your calendars, or tasks coming due in a folder of notes.
      </p>
      <div className="rows">
        {view.watches.map((w) => (
          <div key={w.name} className="row-block">
            {open === w.name ? (
              <WatchForm view={view} row={w} onCancel={() => setOpen(null)} onSaved={done} />
            ) : (
              <Item
                name={w.title}
                title={w.rule}
                details={[
                  watchSource(w, view.calendars) === w.title ? "" : watchSource(w, view.calendars), // said once
                  `every ${everyWords(w.every)}`,
                  w.problem ? <span className="problem-inline">Problem: {w.problem}</span> : w.rule,
                  checked[w.name],
                ]}
                actions={
                  <>
                    <label className="switch compact" title={w.enabled ? "On" : "Off"}>
                      <input
                        type="checkbox"
                        role="switch"
                        aria-label={`${w.title} on`}
                        checked={w.enabled}
                        onChange={async (e) => {
                          const v = await run((api) =>
                            api.post<WatchList>(`/watches/${encodeURIComponent(w.name)}/${e.target.checked ? "enable" : "disable"}`),
                          );
                          if (v) onChange(v);
                        }}
                      />
                    </label>
                    <button
                      className="text-button strong"
                      onClick={async () => {
                        setChecked((c) => ({ ...c, [w.name]: "Looking…" }));
                        const r = await run((api) =>
                          api.post<{ findings: number; raised: string[]; problems: string[] }>(
                            `/watches/${encodeURIComponent(w.name)}/run`,
                          ),
                        );
                        setChecked((c) => ({
                          ...c,
                          [w.name]: r
                            ? r.problems[0] ??
                              (r.raised.length
                                ? `${r.raised.length} new in the Hub`
                                : r.findings
                                  ? "Nothing worth telling you"
                                  : "Nothing new")
                            : "",
                        }));
                      }}
                    >
                      Check now
                    </button>
                    {KINDS.some(([k]) => k === w.source) && (
                      <button
                        className="text-button strong"
                        aria-label={`Edit ${w.title}`}
                        onClick={() => {
                          setChecked((c) => ({ ...c, [w.name]: "" })); // what it found was for the old one
                          setOpen(w.name);
                        }}
                      >
                        Edit
                      </button>
                    )}
                    <ConfirmButton
                      label="Delete"
                      className="text-button strong"
                      ask="Delete this watch?"
                      onConfirm={async () => {
                        const v = await run((api) => api.del<WatchList>(`/watches/${encodeURIComponent(w.name)}`));
                        if (v) onChange(v);
                      }}
                    />
                  </>
                }
              />
            )}
          </div>
        ))}
      </div>
      <h3>Add a new watch</h3>
      {open === "" ? (
        <WatchForm view={view} onCancel={() => setOpen(null)} onSaved={done} />
      ) : (
        <button className="primary" onClick={() => setOpen("")}>
          Add new
        </button>
      )}
      <Problem text={problem} />
    </section>
  );
}

/** What to watch, what for, and where. With `row`, that watch edited: the same questions, filled in. */
function WatchForm({ view, row, onCancel, onSaved }: { view: WatchList; row?: WatchRow; onCancel: () => void; onSaved: (v: WatchList) => void }) {
  const { run, problem, busy } = useAction();
  const showSettings = useStore((s) => s.showSettings);
  const [kind, setKind] = useState(row?.source ?? "calendar");
  const [rule, setRule] = useState(row?.rule ?? "");
  const links = view.calendars.map((c) => c.name);
  // Every link is ticked to begin with. Composio's is only when there's no link: both may be the same calendar.
  const calendars = [...links, ...(view.composio ? [COMPOSIO] : [])];
  const named = row?.source === "calendar" ? row.calendars : [];
  const [cals, setCals] = useState<string[]>(
    named.length > 0
      ? named.filter((c) => calendars.includes(c)) // one since removed can't be ticked
      : links.length > 0 || !view.composio
        ? links
        : [COMPOSIO],
  );
  // A watched folder that's no longer connected: none chosen, rather than another one by surprise.
  const [folder, setFolder] = useState(
    row?.folder ? (view.folders.find((f) => f.name === row.folder)?.name ?? "") : (view.folders[0]?.name ?? ""),
  );
  const [sites, setSites] = useState((row?.sites ?? []).join("\n"));
  const every = row?.source === "web" && kind === "web" ? everyWords(row.every) : "6 hours";
  const everyLink = links.length > 0 && cals.length === links.length && links.every((c) => cals.includes(c));
  const ready = kind === "calendar" ? cals.length > 0 : kind === "folder" ? !!folder : !!sites.trim();
  return (
    <div className="watch-form">
      <div className="form-row">
        <select aria-label="What to watch" value={kind} onChange={(e) => setKind(e.target.value)}>
          {KINDS.map(([v, label]) => (
            <option key={v} value={v}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <Field label="What to watch for">
        <textarea
          className="text-area"
          aria-label="What to watch for"
          rows={3}
          placeholder={RULE_EXAMPLES[kind]}
          value={rule}
          onChange={(e) => setRule(e.target.value)}
        />
      </Field>
      {kind === "calendar" &&
        (calendars.length > 0 ? (
          <fieldset>
            <legend className="field-label">Which calendar?</legend>
            {calendars.map((c) => (
              <label key={c} className="tick-line">
                <input
                  type="checkbox"
                  checked={cals.includes(c)}
                  onChange={(e) => setCals(e.target.checked ? [...cals, c] : cals.filter((x) => x !== c))}
                />
                {calendarTitle(c, view.calendars)}
              </label>
            ))}
          </fieldset>
        ) : (
          <p className="field-hint">Add a calendar first, under Calendars above.</p>
        ))}
      {kind === "web" && (
        <div className="field">
          <span className="field-label">Which pages?</span>
          <span className="field-hint">Add up to 5 pages, one on each line. Each one gets read every {every}.</span>
          <textarea
            className="text-area"
            aria-label="Which pages?"
            rows={4}
            placeholder="e.g. https://example.com"
            value={sites}
            onChange={(e) => setSites(e.target.value)}
          />
        </div>
      )}
      {kind === "folder" && (
        <div className="field">
          <span className="field-label">Which folder?</span>
          <span className="field-hint">
            Ombro can use any folder you have already{" "}
            <button className="link-button" onClick={() => showSettings("folders")}>
              added as a Connected folder
            </button>
            .
          </span>
          {view.folders.length > 0 && (
            <span className="form-row tight">
              <select aria-label="Which folder?" value={folder} onChange={(e) => setFolder(e.target.value)}>
                {!folder && (
                  <option value="" disabled>
                    Choose a folder
                  </option>
                )}
                {view.folders.map((f) => (
                  <option key={f.name} value={f.name}>
                    {shortPath(f.path)}
                  </option>
                ))}
              </select>
            </span>
          )}
        </div>
      )}
      <div className="form-actions">
        <button
          className="primary"
          disabled={!ready || busy}
          onClick={async () => {
            const body = {
              source: kind,
              rule: rule.trim(),
              // Every link: none named, so one added later is watched too.
              calendars: kind === "calendar" && !everyLink ? cals : [],
              folder: kind === "folder" ? folder : "",
              sites: kind === "web" ? sites.split("\n").map((s) => s.trim()).filter(Boolean) : [],
            };
            const v = await run((api) =>
              row
                ? api.put<WatchList>(`/watches/${encodeURIComponent(row.name)}`, body)
                : api.post<WatchList>("/watches", body),
            );
            if (v) onSaved(v);
          }}
        >
          Save
        </button>
        <button className="text-button strong" onClick={onCancel}>
          Cancel
        </button>
      </div>
      <Problem text={problem} />
    </div>
  );
}

/** "Fri 18 Dec 2026, 10:00" */
export function comingWhen(row: Pick<UpcomingRow, "day" | "time">): string {
  const day = new Date(`${row.day}T12:00`).toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  return row.time ? `${day.replace(",", "")}, ${row.time}` : day.replace(",", "");
}

function Upcoming({ view, onChange }: { view: WatchList; onChange: (v: WatchList) => void }) {
  const { run, problem } = useAction();
  const [open, setOpen] = useState<string | null>(null); // the row being changed, by key; "" a new one
  const done = (v: WatchList) => {
    onChange(v);
    setOpen(null);
  };
  return (
    <section className="settings-section">
      <h2>Coming up</h2>
      <p className="lede">
        When Ombro learns from your chats and jobs that something is coming up, it notes it here, so it can look ahead
        for you. Change or remove anything it has noted, or add your own. There's no need to add what's already in your
        calendars.
      </p>
      <div className="rows">
        {view.upcoming.map((u) => (
          <div key={u.key} className="row-block">
            {open === u.key ? (
              <ComingForm row={u} onCancel={() => setOpen(null)} onSaved={done} />
            ) : (
              <Item
                name={u.text}
                details={[comingWhen(u), u.source]}
                actions={
                  <>
                    <button className="text-button strong" aria-label={`Edit ${u.text}`} onClick={() => setOpen(u.key)}>
                      Edit
                    </button>
                    <button
                      className="text-button strong"
                      aria-label={`Remove ${u.text}`}
                      onClick={async () => {
                        const v = await run((api) => api.del<WatchList>(`/upcoming/${encodeURIComponent(u.key)}`));
                        if (v) onChange(v);
                      }}
                    >
                      Remove
                    </button>
                  </>
                }
              />
            )}
          </div>
        ))}
      </div>
      {open === "" ? (
        <ComingForm onCancel={() => setOpen(null)} onSaved={done} />
      ) : (
        <div className="form-actions">
          <button className="primary" onClick={() => setOpen("")}>
            Add something
          </button>
        </div>
      )}
      <Problem text={problem} />
    </section>
  );
}

/** Something coming up: its day, its time if it has one, and what it is. With `row`, that one changed. */
function ComingForm({ row, onCancel, onSaved }: { row?: UpcomingRow; onCancel: () => void; onSaved: (v: WatchList) => void }) {
  const { run, problem, busy } = useAction();
  const [day, setDay] = useState(row?.day ?? "");
  const [time, setTime] = useState(row?.time ?? "");
  const [text, setText] = useState(row?.text ?? "");
  return (
    <form
      className="coming-up"
      onSubmit={async (e) => {
        e.preventDefault();
        const v = await run((api) => api.post<WatchList>("/upcoming", { key: row?.key ?? "", day, time, text: text.trim() }));
        if (v) onSaved(v);
      }}
    >
      <div className="coming-form">
        <Field label="Date">
          <input className="text-input" type="date" aria-label="Date" value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
        <Field label="Time (optional)">
          <input className="text-input" type="time" aria-label="Time (optional)" value={time} onChange={(e) => setTime(e.target.value)} />
        </Field>
        <label className="field grow">
          <span className="field-label">What is it?</span>
          <input
            className="text-input"
            aria-label="What is it?"
            placeholder="e.g. Meeting in Manchester"
            maxLength={200}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
      </div>
      <div className="form-actions">
        <button className="primary" type="submit" disabled={busy || !day || !text.trim()}>
          Save
        </button>
        <button className="text-button strong" type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
      <Problem text={problem} />
    </form>
  );
}

function NotInterested({ view, onChange }: { view: WatchList; onChange: (v: WatchList) => void }) {
  const { run, problem } = useAction();
  if (view.not_interested.length === 0) return null;
  return (
    <section className="settings-section">
      <h2>Not interested</h2>
      <p className="field-hint">What you told Ombro you don't want more of. Take a line out to forget it.</p>
      <ul className="memory-lines">
        {view.not_interested.map((line) => (
          <li key={line}>
            <span>{line}</span>
            <button
              className="text-button strong"
              onClick={async () => {
                const v = await run((api) =>
                  api.put<WatchList>("/not-interested", { lines: view.not_interested.filter((l) => l !== line) }),
                );
                if (v) onChange(v);
              }}
            >
              Remove
            </button>
          </li>
        ))}
      </ul>
      <Problem text={problem} />
    </section>
  );
}
