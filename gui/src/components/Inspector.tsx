// The side panel, half the window beside the chat. At the top, its title: the chat's, then
// "Working" while the chat's job runs, then "Delivered" (or how it ended) and when; once the chat
// has started more than one job, the title opens a list of them to pick which to show. Below it the
// status area: before a job, the chat's own facts (who you're chatting with, the Lead's model,
// usage); once the chat has started a job, that job's status, crew, approvals, folder, models,
// usage and tools. Below that, while the job runs, the background work of every job, newest
// first, with the switch for showing it in the chat too; once the job is delivered, its
// handover and deliverables in place of it.

import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown, PanelRight, Settings as Gear } from "lucide-react";
import type { JobRow, JobStatus, Report } from "../api/types";
import { usageText } from "../store/conversation";
import { modelLabel } from "../store/models";
import { chatJobIds, useStore } from "../store/store";
import { Deliverables, HandoverText } from "./Handover";
import { PANEL_DEFAULT, panelShare, Splitter } from "./Splitter";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const hm = (d: Date) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;

/** When a background line came in, as "10:28, 19 Nov" (local time). */
export function stamp(at: number): string {
  const d = new Date(at);
  return `${hm(d)}, ${d.getDate()} ${MONTHS[d.getMonth()]}`;
}

/** When a job ended, as the panel's title has it: "09:14 on 26 Nov 2026". */
export function endedAt(iso: string | null | undefined): string {
  const d = new Date(iso ?? "");
  if (!iso || Number.isNaN(d.getTime())) return "";
  return `${hm(d)} on ${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}`;
}

/** How a job that has ended ended: the title's word and the status area's. */
export function ending(status: string | null): { title: string; status: string } {
  switch (status) {
    case "completed":
      return { title: "Delivered", status: "Handover" };
    case "stopped_by_limit":
      return { title: "Stopped", status: "Stopped at its limit" };
    case "stopped":
      return { title: "Stopped", status: "Stopped, as you asked" };
    case "insufficient_brief":
      return { title: "Ended", status: "Needs more from you" };
    default:
      return { title: "Ended", status: "Didn't finish" };
  }
}

/** The job the panel shows: the one picked from the chat (a job delivered, or its message
 * clicked), unless the chat started a job since; else the chat's running job, else its latest.
 * A handover outranks the background work of a job still going: with two jobs out, the first
 * delivered shows its handover while the other runs on. */
export function panelJob(jobs: JobRow[], ids: string[], picked: string | null, pickedAt = 0): JobRow | undefined {
  const mine = jobs.filter((j) => ids.includes(j.job_id));
  const latest = (xs: JobRow[]) =>
    xs.slice().sort((a, b) => (a.created_at ?? a.job_id).localeCompare(b.created_at ?? b.job_id)).at(-1);
  const started = (j: JobRow) => Date.parse(j.created_at ?? "") || 0;
  const pick = mine.find((j) => j.job_id === picked);
  const newer = latest(mine.filter((j) => j.active && j.job_id !== picked && started(j) > pickedAt));
  return (pick && !newer ? pick : undefined) ?? newer ?? latest(mine.filter((j) => j.active)) ?? pick ?? latest(mine);
}

const isRunning = (j: JobRow) => j.active || j.status === "running";

/** A chat's jobs in the order it started them, as the chat shows them. */
export function chatJobs(jobs: JobRow[], ids: string[]): JobRow[] {
  return jobs
    .filter((j) => ids.includes(j.job_id))
    .sort((a, b) => (a.created_at ?? a.job_id).localeCompare(b.created_at ?? b.job_id));
}

/** What the job menu says under a job's name: how it stands, when it ended, the files it made. */
export function jobState(job: JobRow, files?: number, now?: string): string {
  if (isRunning(job)) return now || "Working…";
  const t = Date.parse(job.finished_at ?? "");
  const when = Number.isNaN(t) ? "" : ` ${stamp(t)}`;
  const made = files ? ` · ${files} ${files === 1 ? "file" : "files"}` : "";
  return `${ending(job.status).title}${when}${made}`;
}

export function Inspector() {
  const s = useStore();
  const conversation = s.current ? s.conversations[s.current] : null;
  const chatTitle = (s.current && s.titles[s.current]) || (s.screen === "chat" ? "New chat" : "");
  const ids = s.screen === "chat" ? chatJobIds(s) : [];
  const job = s.screen === "chat" ? panelJob(s.jobs, ids, s.panelJob, s.panelPickedAt) : undefined;
  const mine = chatJobs(s.jobs, ids);
  const running = !!job && isRunning(job);
  const status = useJobStatus(job);
  const report = useReport(job && !running ? job : undefined);
  const crews = s.summary?.crews ?? [];
  const jobCrews = job ? crews.filter((c) => job.crews.includes(c.name)) : [];
  // Each model once: the helpers' model is named apart only when it is another model.
  const models = Array.from(
    new Set(
      jobCrews
        .flatMap((c) => c.roles)
        .map((r) => r.model)
        .filter((m): m is string => !!m)
        .map((m) => modelLabel(m, s.models).replace(/ \(helpers\)$/, "")),
    ),
  );
  const tools = status?.tool_names ?? Array.from(new Set(jobCrews.flatMap((c) => c.roles.flatMap((r) => r.tools ?? [])))).sort();
  const waiting = job ? s.approvals.filter((a) => a.job_id === job.job_id).length || job.waiting : 0;
  const you = s.prefs?.name || s.summary?.name;
  const maxTokens = Number(status?.limits?.max_tokens) || 0;
  const usage = job
    ? maxTokens
      ? `${Math.max(job.total_tokens > 0 ? 1 : 0, Math.round((job.total_tokens / maxTokens) * 100))}%`
      : `${job.total_tokens.toLocaleString()} tokens`
    : usageText(conversation?.usage ?? null).replace(/^Usage: /, "") || "0%";
  const ended = job && !running ? ending(job.status) : null;
  const title = !job ? chatTitle : running ? "Working" : `${ended!.title} ${endedAt(job.finished_at)}`.trim();
  const toCrews = () => s.showSettings("crews");

  const before = conversation?.mode === "Brief"
    ? `Writing a brief${you ? ` with ${you}` : ""}`
    : conversation?.kind === "role.add"
      ? "Adding a crew member"
      : `Chatting${you ? ` with ${you}` : ""}`;

  return (
    <aside className="inspector-wrap" aria-label="Side panel">
      <Splitter
        side="left"
        label="Resize the side panel"
        onDrag={(x) => {
          const room = window.innerWidth - (s.sidebar ? s.sizes.sidebar : 0);
          s.setSizes({ panel: panelShare(window.innerWidth - x, room) });
        }}
        onDone={() => s.setSizes({}, true)}
        onReset={() => s.setSizes({ panel: PANEL_DEFAULT }, true)}
      />
      <div className="inspector-top" data-tauri-drag-region>
        <div className="title" data-tauri-drag-region>
          {s.screen !== "chat" ? "" : job && mine.length > 1 ? <JobMenu title={title} jobs={mine} current={job} /> : title}
        </div>
        <button className="icon-button" aria-label="Hide the side panel" onClick={s.toggleInspector}>
          <PanelRight size={22} />
        </button>
      </div>
      <div className="inspector">
        {s.screen === "chat" && (
          <section className="status-area" aria-label="Status">
            <p>
              <Fact label="Status">{job ? (running ? "Job in progress" : ended!.status) : before}</Fact>
              <Fact label="Crew">{jobCrews.length ? jobCrews.map((c) => c.title).join(", ") : "Not assigned"}</Fact>
              {job && (
                <Fact label="Approvals required">
                  {waiting ? (
                    <button className="link-button" onClick={() => s.show("approvals")}>
                      {waiting}
                    </button>
                  ) : (
                    0
                  )}
                </Fact>
              )}
            </p>
            <p>
              {job && (
                <Fact label="Working folder">
                  <button
                    className="link-button plain"
                    title={s.remote ? "Copy the job's files from the server into Downloads › Ombro" : "Open the job's folder"}
                    onClick={() => void s.openFolder(`${job.path}/workspace`)}
                  >
                    Ombro's files
                  </button>
                </Fact>
              )}
              <Fact label="Model" gear={job ? toCrews : undefined}>
                {job ? models.join(", ") || modelLabel(s.summary?.model, s.models) || "None" : modelLabel(s.summary?.model, s.models) || "None"}
              </Fact>
              <Fact label="Usage">{usage}</Fact>
              {job && (
                <Fact label="Tools" gear={toCrews}>
                  <span title={tools.join(", ")}>{tools.length ? tools.length : "None"}</span>
                </Fact>
              )}
            </p>
          </section>
        )}
        <div className="inspector-body">
          {job && !running ? (
            report ? (
              <>
                <HandoverText report={report} title={mine.length > 1 ? job.name : chatTitle || job.name} />
                <Deliverables report={report} />
              </>
            ) : (
              <p className="muted pad">Opening the handover…</p>
            )
          ) : (
            <Feed />
          )}
        </div>
      </div>
    </aside>
  );
}

/** The panel's title when the chat has started more than one job: a button opening the list of
 * them, each by name with how it stands, so any job's handover is one pick away. */
function JobMenu({ title, jobs, current }: { title: string; jobs: JobRow[]; current: JobRow }) {
  const api = useStore((s) => s.api);
  const openHandover = useStore((s) => s.openHandover);
  const jobNow = useStore((s) => s.jobNow);
  const [open, setOpen] = useState(false);
  const [at, setAt] = useState(0);
  const [files, setFiles] = useState<Record<string, number>>({});
  const box = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  // Opened: the job on show is the one highlighted, and the ended jobs' files are counted.
  useEffect(() => {
    if (!open) return;
    setAt(Math.max(0, jobs.findIndex((j) => j.job_id === current.job_id)));
    list.current?.focus();
    const away = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", away);
    if (!api) return () => document.removeEventListener("mousedown", away);
    let live = true;
    for (const j of jobs) {
      if (isRunning(j) || j.job_id in files) continue;
      api.get<Report>(`/jobs/${encodeURIComponent(j.job_id)}/report`).then(
        (r) => live && setFiles((f) => ({ ...f, [j.job_id]: r.deliverables.filter((d) => d.kind !== "other").length })),
        () => undefined,
      );
    }
    return () => {
      live = false;
      document.removeEventListener("mousedown", away);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- counted once per opening
  }, [open]);

  const close = () => {
    setOpen(false);
    button.current?.focus();
  };
  const pick = (j: JobRow) => {
    openHandover(j.job_id);
    close();
  };
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") setAt((i) => Math.min(jobs.length - 1, i + 1));
    else if (e.key === "ArrowUp") setAt((i) => Math.max(0, i - 1));
    else if (e.key === "Home") setAt(0);
    else if (e.key === "End") setAt(jobs.length - 1);
    else if (e.key === "Enter" || e.key === " ") pick(jobs[at]);
    else if (e.key === "Escape") close();
    else if (e.key === "Tab") setOpen(false);
    else return;
    if (e.key !== "Tab") e.preventDefault();
  };

  return (
    <div className="job-menu" ref={box}>
      <button
        ref={button}
        className="job-menu-button"
        aria-haspopup="listbox"
        aria-expanded={open}
        title={`${jobs.length} jobs in this chat`}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="job-menu-title">{title}</span>{" "}
        <span className="job-menu-count">
          ({Math.max(1, jobs.findIndex((j) => j.job_id === current.job_id) + 1)} of {jobs.length})
        </span>
        <ChevronDown size={16} aria-hidden />
      </button>
      {open && (
        <ul
          ref={list}
          className="job-menu-list"
          role="listbox"
          tabIndex={-1}
          aria-label="This chat's jobs"
          aria-activedescendant={`job-menu-${at}`}
          onKeyDown={keys}
        >
          {jobs.map((j, i) => (
            <li
              key={j.job_id}
              id={`job-menu-${i}`}
              role="option"
              aria-selected={i === at}
              aria-current={j.job_id === current.job_id || undefined}
              onMouseEnter={() => setAt(i)}
              onClick={() => pick(j)}
            >
              <span className="job-menu-name">{j.name}</span>
              <span className="job-menu-state">{jobState(j, files[j.job_id], jobNow[j.job_id]?.line)}</span>
              {j.job_id === current.job_id && <Check className="job-menu-tick" size={16} aria-hidden />}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** "Label: value." in the status area, with a gear to change it where there is one. */
function Fact({ label, gear, children }: { label: string; gear?: () => void; children: React.ReactNode }) {
  return (
    <span className="fact">
      <b>{label}:</b> {children}
      {gear ? (
        <button className="icon-button gear" aria-label={`Change the crew's ${label.toLowerCase()}`} onClick={gear}>
          <Gear size={14} />
        </button>
      ) : (
        "."
      )}
    </span>
  );
}

/** The job's own facts (its token limit, its tools), kept up with its usage. */
function useJobStatus(job: JobRow | undefined): JobStatus | null {
  const api = useStore((s) => s.api);
  const [status, setStatus] = useState<JobStatus | null>(null);
  const id = job?.job_id;
  const tokens = job?.total_tokens;
  const reloads = useStore((s) => s.reloads);
  useEffect(() => {
    if (!api || !id) return setStatus(null);
    let live = true;
    api.get<JobStatus>(`/jobs/${encodeURIComponent(id)}`).then((r) => live && setStatus(r), () => undefined);
    return () => {
      live = false;
    };
  }, [api, id, tokens, reloads]);
  return status?.job_id === id ? status : null;
}

/** A delivered job's handover, fetched once it has ended (and seen, once the window is). */
function useReport(job: JobRow | undefined): Report | null {
  const api = useStore((s) => s.api);
  const [report, setReport] = useState<Report | null>(null);
  const id = job?.job_id;
  const finished = job?.finished_at;
  const reloads = useStore((s) => s.reloads);
  useEffect(() => {
    if (!api || !id) return setReport(null);
    let live = true;
    api.get<Report>(`/jobs/${encodeURIComponent(id)}/report`).then(
      (r) => {
        if (!live) return;
        setReport(r);
        if (!r.seen_at) void api.post(`/jobs/${encodeURIComponent(id)}/seen`).catch(() => undefined);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [api, id, finished, reloads]);
  return report?.job_id === id ? report : null;
}

function Feed() {
  const { feed, prefs, setPref } = useStore();
  const on = prefs?.background_feed !== false;
  return (
    <section className="feed" aria-label="Background work">
      <label className="switch feed-switch">
        <span>Updates in main chat are {on ? "On" : "Off"}</span>
        <input type="checkbox" role="switch" checked={on} onChange={(e) => void setPref("background_feed", e.target.checked)} />
      </label>
      <div className="feed-lines" aria-live="polite">
        {feed.length === 0 && <p className="muted">Nothing running just now.</p>}
        {feed
          .slice()
          .reverse()
          .map((f) => (
            <p key={f.key} className={f.status === "running" ? "" : "ended-line"}>
              <span className="feed-when">{stamp(f.at)} - </span>
              {f.status === "running" ? f.line : `${f.name}: ${f.line}`}
            </p>
          ))}
      </div>
    </section>
  );
}
