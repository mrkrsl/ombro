// Settings › Watching: what Ombro keeps an eye on. How proactive it is (Off, Normal, Keen), the
// morning digest and quiet hours, how alerts reach you; the calendars it can read; the watches; what
// it has heard is coming (upcoming.md); and what you've said you're not interested in.
// An interim layout: Mark's design pass will arrange it.

import { useState } from "react";
import type { Preferences, WatchList, WatchRow } from "../../api/types";
import { ConfirmButton } from "../../components/ConfirmButton";
import { useStore } from "../../store/store";
import { slugFor } from "../Scheduled";
import { Field, Info, Item, Problem, Saved, useAction, useView } from "./common";

export const LEVELS: [string, string, string][] = [
  ["off", "Off", "Ombro doesn't look ahead or keep an eye on anything by itself."],
  ["normal", "Normal", "Tells you when something needs you, and looks things up for what's coming. Looks two days ahead."],
  ["keen", "Keen", "Looks a week ahead, does more homework, and tells you more."],
];

const KINDS: [string, string][] = [
  ["calendar", "A calendar"],
  ["folder", "A notes folder"],
  ["web", "Web pages"],
];

const CALENDAR_GUIDE = "https://ombro.app/docs/watching/calendars/";

function thousands(n: number): string {
  return n >= 1000 ? `${Math.round(n / 1000)}k` : String(n);
}

/** What a watch looks at, in a few words. */
export function watchSource(w: WatchRow): string {
  if (w.source === "folder") return `The ${w.folder ?? ""} folder`;
  if (w.source === "web") return (w.sites ?? []).map((s) => s.replace(/^https?:\/\//, "").split("/")[0]).join(", ");
  if (w.source === "upcoming") return "What you've mentioned";
  const cals = w.calendars.map((c) => (c === "composio:googlecalendar" ? "Google Calendar (Composio)" : c));
  return cals.length ? cals.join(", ") : "Every calendar";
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
  const level = p.proactivity ?? "normal";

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
            <Field label="Morning digest" hint="One short note of your day, in your Inbox. Leave it empty for none.">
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
            Your calendar's secret link (iCal or ICS) lets Ombro read it without signing in. Google Calendar: Settings,
            your calendar, "Secret address in iCal format". Outlook: Settings, Calendar, Shared calendars, Publish a
            calendar. iCloud: share the calendar as a public calendar. The link is kept with your keys, never shown again.
          </p>
          <p>
            <a href={CALENDAR_GUIDE} target="_blank" rel="noreferrer">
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
            name={c.name}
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
              const v = await run((api) => api.post<WatchList & { name: string; events: number }>("/calendars", { url: link.trim() }));
              if (v) {
                onChange(v);
                setLink("");
                setAdded(`Added ${v.name}: ${v.events} event${v.events === 1 ? "" : "s"} in the next two weeks.`);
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
  const [adding, setAdding] = useState(false);
  const [checked, setChecked] = useState<Record<string, string>>({});
  return (
    <section className="settings-section">
      <h2>Watches</h2>
      {view.watches.length === 0 && (
        <p className="field-hint">
          No watches yet. Even so, Ombro looks ahead at what you've mentioned to it (below). Add one, or ask in a chat:
          "keep an eye on my calendar".
        </p>
      )}
      <div className="rows">
        {view.watches.map((w) => (
          <div key={w.name} className="row-block">
            <Item
              name={w.title}
              title={w.rule}
              details={[
                watchSource(w),
                `every ${w.every}`,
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
                              ? `${r.raised.length} new in your Inbox`
                              : r.findings
                                ? "Nothing worth telling you"
                                : "Nothing new")
                          : "",
                      }));
                    }}
                  >
                    Check now
                  </button>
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
          </div>
        ))}
      </div>
      {adding ? (
        <NewWatch view={view} onCancel={() => setAdding(false)} onAdded={(v) => { onChange(v); setAdding(false); }} />
      ) : (
        <div className="actions">
          <button className="primary" onClick={() => setAdding(true)}>
            New watch
          </button>
        </div>
      )}
      <Problem text={problem} />
    </section>
  );
}

function NewWatch({ view, onCancel, onAdded }: { view: WatchList; onCancel: () => void; onAdded: (v: WatchList) => void }) {
  const { run, problem } = useAction();
  const [kind, setKind] = useState("calendar");
  const [title, setTitle] = useState("");
  const [rule, setRule] = useState("");
  const [cals, setCals] = useState<string[]>([]);
  const [folder, setFolder] = useState(view.folders[0] ?? "");
  const [rulesNote, setRulesNote] = useState("");
  const [sites, setSites] = useState("");
  const calendars = [...view.calendars.map((c) => c.name), ...(view.composio ? ["composio:googlecalendar"] : [])];
  const ready =
    !!slugFor(title) && (kind !== "folder" || !!folder) && (kind !== "web" || !!sites.trim());
  return (
    <div className="new-schedule">
      <div className="form-row">
        <select aria-label="What to watch" value={kind} onChange={(e) => setKind(e.target.value)}>
          {KINDS.map(([v, label]) => (
            <option key={v} value={v}>
              {label}
            </option>
          ))}
        </select>
        <input className="text-input" aria-label="Title" placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
      </div>
      <Field label="What to tell you about" hint="In your words. Ombro tells you only what this says matters.">
        <textarea
          className="text-area"
          aria-label="What to tell you about"
          rows={2}
          placeholder={
            kind === "web"
              ? "The green dress in a size 12, under £120"
              : kind === "folder"
                ? "Deadlines for clients, and anything overdue"
                : "Clashes, prep I haven't done, travel to book. Ignore my standing 1:1s."
          }
          value={rule}
          onChange={(e) => setRule(e.target.value)}
        />
      </Field>
      {kind === "calendar" && calendars.length > 0 && (
        <Field label="Calendars" hint="None chosen: every calendar link.">
          <span className="form-row">
            {calendars.map((c) => (
              <label key={c} className="muted">
                <input
                  type="checkbox"
                  checked={cals.includes(c)}
                  onChange={(e) => setCals(e.target.checked ? [...cals, c] : cals.filter((x) => x !== c))}
                />{" "}
                {c === "composio:googlecalendar" ? "Google Calendar (Composio)" : c}
              </label>
            ))}
          </span>
        </Field>
      )}
      {kind === "calendar" && calendars.length === 0 && (
        <p className="field-hint">Add a calendar above first.</p>
      )}
      {kind === "folder" && (
        <>
          <Field label="Folder" hint={view.folders.length ? "One of your shared folders. Ombro only reads it." : "Share a folder first, in Folders."}>
            <select aria-label="Folder" value={folder} onChange={(e) => setFolder(e.target.value)}>
              {view.folders.map((f) => (
                <option key={f} value={f}>
                  {f}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Rules note (optional)" hint="A note in that folder whose words Ombro adds to the rule, like Ombro rules.md.">
            <input className="text-input" aria-label="Rules note" value={rulesNote} onChange={(e) => setRulesNote(e.target.value)} />
          </Field>
        </>
      )}
      {kind === "web" && (
        <Field label="Pages" hint="Up to five web addresses, one a line. Read every six hours.">
          <textarea className="text-area" aria-label="Pages" rows={3} value={sites} onChange={(e) => setSites(e.target.value)} />
        </Field>
      )}
      <div className="actions">
        <button
          className="primary"
          disabled={!ready}
          onClick={async () => {
            const v = await run((api) =>
              api.post<WatchList>("/watches", {
                name: slugFor(title),
                title,
                source: kind,
                rule,
                calendars: kind === "calendar" ? cals : [],
                folder: kind === "folder" ? folder : "",
                rules_note: kind === "folder" ? rulesNote : "",
                sites: kind === "web" ? sites.split("\n").map((s) => s.trim()).filter(Boolean) : [],
              }),
            );
            if (v) onAdded(v);
          }}
        >
          Add
        </button>
        <button className="text-button" onClick={onCancel}>
          Cancel
        </button>
      </div>
      <Problem text={problem} />
    </div>
  );
}

function Upcoming({ view, onChange }: { view: WatchList; onChange: (v: WatchList) => void }) {
  const { run, problem, busy } = useAction();
  const [text, setText] = useState<string | null>(null);
  const [saved, setSaved] = useState(0);
  const shown = text ?? view.upcoming_text;
  return (
    <section className="settings-section">
      <h2>Coming up</h2>
      <p className="field-hint">
        Dates Ombro has heard about, from your chats and jobs, so it can look ahead for you. One a line, like{" "}
        <code>- 2026-12-18 10:00 · Meeting in Manchester</code>. Change or take out any line.
      </p>
      <textarea
        className="text-area"
        aria-label="Coming up"
        rows={Math.min(12, Math.max(3, shown.split("\n").length + 1))}
        value={shown}
        onChange={(e) => setText(e.target.value)}
      />
      <div className="form-actions">
        <button
          className="primary"
          disabled={busy || text === null || text === view.upcoming_text}
          onClick={async () => {
            const v = await run((api) => api.put<WatchList>("/upcoming", { text: shown }));
            if (v) {
              onChange(v);
              setText(null);
              setSaved(Date.now());
            }
          }}
        >
          Save
        </button>
        {text !== null && text !== view.upcoming_text && (
          <button className="secondary" onClick={() => setText(null)}>
            Cancel
          </button>
        )}
        <Saved when={saved} />
      </div>
      <Problem text={problem} />
    </section>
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
