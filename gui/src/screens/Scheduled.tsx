// Scheduled work: each schedule's name, its spec, and when it runs, in words. On or off,
// Edit (when it runs, in place) and Delete (moved aside, never erased). New scheduled job: a saved
// brief (a spec, saved when a job was briefed), when, and a title. When is once on a date, or a
// repeat with an optional last day ("until"), and whether it catches up: runs once when the computer
// is back if it was asleep or off when due (on for new schedules). A schedule whose last day has
// passed shows as ended and stays until it is deleted. Under the title, a line when the scheduler service that runs them
// is missing or broken, with Install now.

import { useEffect, useState } from "react";
import { ConfirmButton } from "../components/ConfirmButton";
import { Info, Item } from "./settings/common";
import { useStore } from "../store/store";

const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
type Often = "once" | "daily" | "weekdays" | "weekly" | "monthly" | "cron";

/** Today as YYYY-MM-DD, in local time. */
function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/** A schedule's file name from its title: "News briefing" → "news-briefing". */
export function slugFor(title: string): string {
  return title.trim().toLowerCase().replace(/[^a-z0-9_]+/g, "-").replace(/^-+|-+$/g, "");
}

/** The cron expression for a choice of how often and when (`date`, YYYY-MM-DD, for once). */
export function cronFor(often: Often, time: string, day: number, cron: string, date = ""): string {
  const [h, m] = time.split(":").map((x) => Number(x) || 0);
  if (often === "once") {
    const [, mo, d] = date.split("-").map((x) => Number(x) || 0);
    return `${m} ${h} ${d} ${mo} *`;
  }
  if (often === "daily") return `${m} ${h} * * *`;
  if (often === "weekdays") return `${m} ${h} * * 1-5`;
  if (often === "weekly") return `${m} ${h} * * ${day}`;
  if (often === "monthly") return `${m} ${h} ${Math.min(Math.max(day, 1), 28)} * *`;
  return cron.trim();
}

/** A schedule's timing: its cron, and the last day it runs (the date itself for once; null runs on). */
export function timingFor(often: Often, time: string, day: number, cron: string, date: string, until: string): Timing {
  if (often === "once") return { cron: cronFor(often, time, day, cron, date), until: date || null };
  return { cron: cronFor(often, time, day, cron), until: until || null };
}

type Timing = { cron: string; until: string | null };

/** The form's fields for a choice of when, as the edit form opens them. */
export type WhenFields = { often: Often; time: string; day: number; cron: string; date: string; until: string };

const NEW_WHEN: WhenFields = { often: "daily", time: "06:00", day: 1, cron: "", date: "", until: "" };

/** A schedule's timing back as the form's fields, so Edit opens as it is now: the inverse of
 * timingFor. Anything the simple choices can't say exactly opens as its cron expression. */
export function whenFields(cron: string, until: string | null): WhenFields {
  const keep = { ...NEW_WHEN, date: today(), until: until ?? "" };
  const parts = cron.trim().split(/\s+/);
  if (parts.length !== 5) return { ...keep, often: "cron", cron: cron.trim() };
  const [m, h, dom, mon, dow] = parts;
  const num = (x: string, lo: number, hi: number) => (/^\d+$/.test(x) && +x >= lo && +x <= hi ? +x : null);
  const mm = num(m, 0, 59);
  const hh = num(h, 0, 23);
  if (mm === null || hh === null) return { ...keep, often: "cron", cron: cron.trim() };
  const time = `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}`;
  const d = num(dom, 1, 31);
  const mo = num(mon, 1, 12);
  if (d !== null && mo !== null && dow === "*" && until) {
    const [, um, ud] = until.split("-").map(Number);
    if (um === mo && ud === d) return { ...keep, often: "once", time, date: until, until: "" };
  }
  if (mon === "*") {
    if (dom === "*" && dow === "*") return { ...keep, often: "daily", time };
    if (dom === "*" && dow === "1-5") return { ...keep, often: "weekdays", time };
    const wd = num(dow, 0, 6);
    if (dom === "*" && wd !== null) return { ...keep, often: "weekly", time, day: wd };
    const md = num(dom, 1, 28);
    if (md !== null && dow === "*") return { ...keep, often: "monthly", time, day: md };
  }
  return { ...keep, often: "cron", cron: cron.trim() };
}

function When({
  onSave,
  onCancel,
  saveLabel,
  catchUp: initialCatchUp = true,
  onlyNew: initialOnlyNew = false,
  initial = NEW_WHEN,
}: {
  onSave: (t: Timing & { catch_up: boolean; only_new: boolean }) => void;
  onCancel: () => void;
  saveLabel: string;
  catchUp?: boolean;
  onlyNew?: boolean;
  initial?: WhenFields;
}) {
  const [often, setOften] = useState<Often>(initial.often);
  const [time, setTime] = useState(initial.time);
  const [day, setDay] = useState(initial.day);
  const [cron, setCron] = useState(initial.cron);
  const [date, setDate] = useState(initial.date || today());
  const [until, setUntil] = useState(initial.until);
  const [catchUp, setCatchUp] = useState(initialCatchUp);
  const [onlyNew, setOnlyNew] = useState(initialOnlyNew);
  return (
    <div className="form-row">
      <select aria-label="How often" value={often} onChange={(e) => setOften(e.target.value as Often)}>
        <option value="once">Once on</option>
        <option value="daily">Every day</option>
        <option value="weekdays">Weekdays</option>
        <option value="weekly">Every week on</option>
        <option value="monthly">Every month on day</option>
        <option value="cron">A cron expression</option>
      </select>
      {often === "weekly" && (
        <select aria-label="Day" value={day} onChange={(e) => setDay(Number(e.target.value))}>
          {DAYS.map((d, i) => (
            <option key={d} value={i}>
              {d}
            </option>
          ))}
        </select>
      )}
      {often === "once" && <input aria-label="Date" type="date" min={today()} value={date} onChange={(e) => setDate(e.target.value)} />}
      {often === "monthly" && (
        <input aria-label="Day of the month" type="number" min={1} max={28} value={day} onChange={(e) => setDay(Number(e.target.value))} />
      )}
      {often === "cron" ? (
        <input aria-label="Cron expression" placeholder="30 7 * * 1-5" value={cron} onChange={(e) => setCron(e.target.value)} />
      ) : (
        <input aria-label="Time" type="time" value={time} onChange={(e) => setTime(e.target.value)} />
      )}
      {often !== "once" && (
        <label className="muted until-field">
          until
          <input aria-label="Last day (optional)" type="date" min={today()} value={until} onChange={(e) => setUntil(e.target.value)} />
        </label>
      )}
      <span className="catch-up-field">
        <label className="muted">
          <input type="checkbox" checked={catchUp} onChange={(e) => setCatchUp(e.target.checked)} />
          Catch up if missed
        </label>
        <Info label="About catching up">
          <p>
            If your computer is asleep or off when this is due, Ombro runs it once when you're back. If it missed several,
            it runs only the latest and tells the job what it missed.
          </p>
        </Info>
      </span>
      <span className="catch-up-field">
        <label className="muted">
          <input type="checkbox" checked={onlyNew} onChange={(e) => setOnlyNew(e.target.checked)} />
          Tell me only if something's new
        </label>
        <Info label="About telling you only what's new">
          <p>
            Each run compares what it finds with the last run's handover. If nothing has changed, it ends quietly: no
            notification, and it doesn't wait in Jobs as new. Good for searches you repeat, like job listings or prices.
          </p>
        </Info>
      </span>
      <button
        className="primary small"
        disabled={often === "once" && !date}
        onClick={() => onSave({ ...timingFor(often, time, day, cron, date, until), catch_up: catchUp, only_new: onlyNew })}
      >
        {saveLabel}
      </button>
      <button className="text-button" onClick={onCancel}>
        Cancel
      </button>
    </div>
  );
}

export function Scheduled() {
  const { schedules, specs, scheduler, call, load, screenArgs } = useStore();
  const [editing, setEditing] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [spec, setSpec] = useState("");

  // Opened with a brief named (Schedule it): the new-schedule form, that brief picked.
  useEffect(() => {
    if (screenArgs && specs.some((s) => s.name === screenArgs)) {
      setAdding(true);
      setSpec(screenArgs);
      setName((n) => n || (specs.find((s) => s.name === screenArgs)?.title ?? screenArgs));
    }
  }, [screenArgs, specs]);

  async function change(fn: Parameters<typeof call>[0]) {
    await call(fn);
    await load("scheduled");
  }

  return (
    <div className="page">
      <div className="column wide-page">
        <h1 className="page-title">Scheduled work</h1>
        {scheduler && !scheduler.ok && (
          <div className="scheduler-notice">
            <span>
              {scheduler.message}
              {scheduler.can_install && " Install it now?"}
            </span>
            {scheduler.can_install && (
              <button className="primary small" onClick={() => void change((api) => api.post("/scheduler/install"))}>
                Install now
              </button>
            )}
          </div>
        )}
        {schedules.length === 0 && <p className="muted">Nothing is scheduled.</p>}
        <div className="rows">
          {schedules.map((s) => (
            <div key={s.name} className={s.ended ? "row-block ended" : "row-block"}>
              <Item
                name={s.name.replace(/-/g, " ").replace(/^./, (c) => c.toUpperCase())}
                details={[
                  <span title={s.spec_title}>{s.spec_title || s.spec}</span>,
                  s.problem ? (
                    <span className="problem-inline">Problem: {s.problem}</span>
                  ) : (
                    <span title={s.next ? `Next: ${s.next.replace("T", " ")}` : ""}>
                      {s.when}
                      {s.catch_up && !s.ended && " · Catches up"}
                      {s.only_new && !s.ended && " · Only what's new"}
                      {s.ended && " · Ended"}
                    </span>
                  ),
                ]}
                actions={
                  <>
                    <label className="switch compact" title={s.enabled ? "On" : "Off"}>
                      <input
                        type="checkbox"
                        role="switch"
                        aria-label={`${s.name} on`}
                        checked={s.enabled}
                        onChange={(e) => void change((api) => api.post(`/schedules/${s.name}/${e.target.checked ? "enable" : "disable"}`))}
                      />
                    </label>
                    <button className="text-button strong" onClick={() => setEditing(editing === s.name ? null : s.name)}>
                      Edit
                    </button>
                    <ConfirmButton
                      label="Delete"
                      className="text-button strong"
                      ask="Delete it? Its jobs are kept."
                      onConfirm={() => change((api) => api.del(`/schedules/${s.name}`))}
                    />
                  </>
                }
              />
              {editing === s.name && (
                <div className="row-open">
                  <p className="muted">
                    Now: {s.when} ({s.cron}{s.until ? `, until ${s.until}` : ""}){s.catch_up ? ", catches up if missed" : ""}
                    {s.only_new ? ", tells you only what's new" : ""}
                  </p>
                  <When
                    saveLabel="Save"
                    catchUp={s.catch_up}
                    onlyNew={s.only_new ?? false}
                    initial={whenFields(s.cron, s.until)}
                    onCancel={() => setEditing(null)}
                    onSave={async (timing) => {
                      await change((api) => api.put(`/schedules/${s.name}`, timing));
                      setEditing(null);
                    }}
                  />
                </div>
              )}
            </div>
          ))}
        </div>
        {!adding ? (
          <div className="actions">
            <button className="primary" onClick={() => setAdding(true)} disabled={!specs.length}>
              New scheduled job
            </button>
            {!specs.length && <span className="muted">Brief a task first: a schedule runs a saved brief again.</span>}
          </div>
        ) : (
          <div className="new-schedule">
            <div className="form-row">
              <input aria-label="Title" placeholder="Title" value={name} onChange={(e) => setName(e.target.value)} />
              <select aria-label="Saved brief" value={spec} onChange={(e) => setSpec(e.target.value)}>
                <option value="">Which brief should it run?</option>
                {specs.map((sp) => (
                  <option key={sp.name} value={sp.name}>
                    {sp.title || sp.name}
                  </option>
                ))}
              </select>
            </div>
            <When
              saveLabel="Add"
              onCancel={() => setAdding(false)}
              onSave={async (timing) => {
                const slug = slugFor(name);
                if (!slug || !spec) return;
                await change((api) => api.post("/schedules", { name: slug, spec, ...timing }));
                setAdding(false);
                setName("");
                setSpec("");
              }}
            />
          </div>
        )}
      </div>
    </div>
  );
}
