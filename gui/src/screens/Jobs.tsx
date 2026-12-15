// Jobs: each job as a two-line item, as in Settings: its readable name, and under it
// its status or when it finished (the brief shows on hover). Three lists, each shown only when it
// has jobs: Newly completed (finished, handover not yet opened), Running, and Past Jobs. Finished:
// View (the handover), Job details (an i: the brief and Ombro's record), Files (a download icon)
// and Clear (an ×). Running: Job details and Stop. Cleared jobs are only hidden (their folders
// stay), and "Show cleared" lists them again, each with Put back.

import { useState } from "react";
import { FileDown, Info, X } from "lucide-react";
import type { JobRow } from "../api/types";
import { ConfirmButton } from "../components/ConfirmButton";
import { Item } from "./settings/common";
import { useStore } from "../store/store";

export function when(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

export function statusText(status: string | null, active: boolean, finished: string | null): string {
  if (active) return "Running";
  const s = (status ?? "").replace(/_/g, " ");
  const label = s ? s.charAt(0).toUpperCase() + s.slice(1) : "Not started";
  return finished ? `${label} ${when(finished)}` : label;
}

/** A job that has ended, so it can be cleared: not running now. */
export function isFinished(j: JobRow): boolean {
  return !j.active && j.status !== "running";
}

/** Finished with a handover nobody has opened yet (here or in a chat's right panel). The server's
 * `unseen` count, which the sidebar shows, counts the same jobs. */
export function isNew(j: JobRow): boolean {
  return isFinished(j) && !j.seen_at && j.has_report && !j.cleared_at;
}

export function Jobs() {
  const { jobs, readHandover, readBrief, stopJob, clearJobs, restoreJob, openFolder, remote } = useStore();
  const [showCleared, setShowCleared] = useState(false);
  const shown = jobs.filter((j) => !j.cleared_at);
  const cleared = jobs.filter((j) => j.cleared_at);
  const finished = shown.filter(isFinished).length;
  const lists: [string, JobRow[]][] = [
    ["Newly completed", shown.filter(isNew)],
    ["Running", shown.filter((j) => !isFinished(j))],
    ["Past Jobs", shown.filter((j) => isFinished(j) && !isNew(j))],
  ];

  const row = (j: JobRow) => (
    <div className="row-block" key={j.job_id}>
      <Item
        name={
          // A finished job's name opens its handover, as View does, and looks just as it did.
          j.active ? (
            j.name
          ) : (
            <button className="item-name-link" onClick={() => void readHandover(j.job_id)}>
              {j.name}
            </button>
          )
        }
        title={j.brief}
        details={[j.nothing_new ? `Nothing new ${when(j.finished_at)}` : statusText(j.status, j.active, j.finished_at)]}
        actions={
          <>
            {!j.active && (
              <button className="text-button" onClick={() => void readHandover(j.job_id)}>
                View
              </button>
            )}
            <button
              className="text-button"
              aria-label="Job details"
              title="Job details: the brief and Ombro's record"
              onClick={() => void readBrief(j.job_id)}
            >
              <Info size={16} />
            </button>
            {j.active ? (
              <ConfirmButton label="Stop" ask="Stop it? It writes its handover first." onConfirm={() => stopJob(j.job_id)} />
            ) : (
              <>
                <button
                  className="text-button"
                  aria-label={remote ? "Save to this computer" : "Files"}
                  title={remote ? "Save its files to this computer" : "Open its files"}
                  onClick={() => void openFolder(`${j.path}/workspace`)}
                >
                  <FileDown size={16} />
                </button>
                {j.cleared_at ? (
                  <button className="text-button" onClick={() => void restoreJob(j.job_id)}>
                    Put back
                  </button>
                ) : (
                  isFinished(j) && (
                    <button
                      className="text-button"
                      aria-label="Clear"
                      title="Clear it from this list. Its handover and files are kept."
                      onClick={() => void clearJobs(j.job_id)}
                    >
                      <X size={16} />
                    </button>
                  )
                )}
              </>
            )}
          </>
        }
      />
    </div>
  );

  return (
    <div className="page">
      <div className="column wide-page">
        <div className="page-title-row">
          <h1 className="page-title">Jobs</h1>
          {finished > 0 && (
            <ConfirmButton
              label="Clear all finished"
              ask={`Clear ${finished} finished job${finished === 1 ? "" : "s"} from this list? Handovers and files are kept.`}
              onConfirm={() => clearJobs()}
            />
          )}
        </div>
        {jobs.length === 0 && <p className="muted">No jobs yet. Brief a task in a chat, and its job shows here.</p>}
        {jobs.length > 0 && shown.length === 0 && <p className="muted">No jobs on the list. Cleared jobs are kept below.</p>}
        {lists.map(
          ([title, rows]) =>
            rows.length > 0 && (
              <section className="jobs-section" key={title}>
                <h2>{title}</h2>
                <div className="rows">{rows.map(row)}</div>
              </section>
            ),
        )}
        {cleared.length > 0 && (
          <>
            <p>
              <button className="text-button" onClick={() => setShowCleared((v) => !v)}>
                {showCleared ? "Hide cleared jobs" : `Show cleared jobs (${cleared.length})`}
              </button>
            </p>
            {showCleared && <div className="rows cleared">{cleared.map(row)}</div>}
          </>
        )}
      </div>
    </div>
  );
}
