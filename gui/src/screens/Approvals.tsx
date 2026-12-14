// The Inbox, for now: approvals first, then alerts and ideas. (Mark's design will replace this
// page with one feed of every kind; finished jobs stay on the Jobs page until then.)
//
// Approvals: tick one or several, then Approve or Decline. Each
// row says in words what it will do, with its crew and job beneath, and opens to show who asked
// and why, and what exactly it will send, as labelled lines rather than JSON.

import { useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { ApprovalDetail, InboxRow } from "../api/types";
import { approvalTitle, argumentLines, toolAction } from "../store/approvals";
import { MarkdownFile } from "../components/Markdown";
import { useStore } from "../store/store";

// Each approval goes by its long reference (job ID and number): the short one (`1015-1`) is the
// same for two jobs started in the same minute, and the server won't guess between them.
export function Approvals() {
  const { approvals, alerts, decide, call, say } = useStore();
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [open, setOpen] = useState<Record<string, ApprovalDetail | "loading">>({});
  const [busy, setBusy] = useState(false);
  const refs = approvals.map((a) => a.long_ref);
  const chosen = refs.filter((r) => picked.has(r));

  function toggle(ref: string) {
    setPicked((p) => {
      const next = new Set(p);
      if (next.has(ref)) next.delete(ref);
      else next.add(ref);
      return next;
    });
  }

  async function expand(ref: string) {
    if (open[ref]) {
      setOpen(({ [ref]: _, ...rest }) => rest);
      return;
    }
    setOpen((o) => ({ ...o, [ref]: "loading" }));
    const d = await call((api) => api.get<ApprovalDetail>(`/approvals/${encodeURIComponent(ref)}`));
    // It couldn't be opened (call shows why): closed again, not left on "Opening…".
    setOpen(({ [ref]: _, ...rest }) => (d ? { ...rest, [ref]: d } : rest));
  }

  async function act(approve: boolean, which: string[] = chosen) {
    setBusy(true);
    // Any that didn't go through, one to a line, as a problem in the corner.
    const problems = await decide(approve, which);
    say(problems.join("\n"), "error");
    setPicked((p) => new Set([...p].filter((r) => !which.includes(r))));
    setOpen((o) => Object.fromEntries(Object.entries(o).filter(([r]) => !which.includes(r))));
    setBusy(false);
  }

  return (
    <div className="page">
      <div className="column wide-page">
        <h1 className="page-title">Inbox</h1>
        <h2>Approvals needed</h2>
        {approvals.length === 0 && <p className="muted">Nothing is waiting for your approval.</p>}
        {approvals.length > 0 && (
          <label className="check-all">
            <input
              type="checkbox"
              checked={chosen.length === refs.length}
              onChange={(e) => setPicked(new Set(e.target.checked ? refs : []))}
            />
            All
          </label>
        )}
        <div className="rows">
          {approvals.map((a) => {
            const d = open[a.long_ref];
            const title = approvalTitle(a.tool, a.arguments);
            return (
              <div key={a.long_ref} className="row-block">
                <div className="approval">
                  <input type="checkbox" aria-label={`Choose ${title}`} checked={picked.has(a.long_ref)} onChange={() => toggle(a.long_ref)} />
                  <button className="approval-head" onClick={() => void expand(a.long_ref)} aria-expanded={!!d}>
                    <span className="approval-title">{title}</span>
                    <span className="approval-meta">
                      {[a.crews.join(", "), a.job_name].filter(Boolean).join(" · ")}
                    </span>
                  </button>
                  <button className="disclose" aria-label={d ? "Hide the detail" : "Show the detail"} onClick={() => void expand(a.long_ref)}>
                    {d ? <ChevronDown size={18} /> : <ChevronRight size={18} />}
                  </button>
                </div>
                {d && (
                  <div className="approval-open">
                    {d === "loading" ? (
                      <p className="muted">Opening…</p>
                    ) : (
                      <>
                        <Detail d={d} />
                        <div className="actions compact">
                          <button className="primary small" disabled={busy} onClick={() => void act(true, [a.long_ref])}>
                            Approve
                          </button>
                          <button className="secondary small" disabled={busy} onClick={() => void act(false, [a.long_ref])}>
                            Decline
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
        {approvals.length > 0 && (
          <div className="actions">
            <button className="primary" disabled={!chosen.length || busy} onClick={() => void act(true)}>
              Approve{chosen.length ? ` (${chosen.length})` : ""}
            </button>
            <button className="secondary" disabled={!chosen.length || busy} onClick={() => void act(false)}>
              Decline{chosen.length ? ` (${chosen.length})` : ""}
            </button>
            <span className="muted">Declined actions never run.</span>
          </div>
        )}
        {alerts.length > 0 && <Alerts rows={alerts} />}
      </div>
    </div>
  );
}

const KIND_LABEL: Record<string, string> = { "heads-up": "Heads-up", idea: "Idea" };

/** Alerts and ideas: what Ombro noticed, each with Done, Snooze, Dismiss and Not this kind. */
function Alerts({ rows }: { rows: InboxRow[] }) {
  const { inboxAct } = useStore();
  const [busy, setBusy] = useState("");

  async function act(ref: string, action: string, until?: string) {
    setBusy(ref);
    await inboxAct(ref, action, until);
    setBusy("");
  }

  return (
    <>
      <h2>Heads-up and ideas</h2>
      <div className="rows">
        {rows.map((r) => (
          <div key={r.ref} className="row-block">
            <div className="approval">
              <span className="approval-head">
                <span className="approval-title">
                  {r.status === "new" && <span className="alert-dot" aria-label="New" role="img" title="New" />} {r.title}
                </span>
                <span className="approval-meta">
                  {[KIND_LABEL[r.kind] ?? r.kind, when(r.when)].filter(Boolean).join(" · ")}
                </span>
              </span>
            </div>
            <div className="approval-open">
              {r.body && <MarkdownFile text={r.body} />}
              <div className="actions compact">
                <button className="primary small" disabled={busy === r.ref} onClick={() => void act(r.ref, "done")}>
                  Done
                </button>
                <button className="secondary small" disabled={busy === r.ref} onClick={() => void act(r.ref, "snooze", "tomorrow")}>
                  Snooze till tomorrow
                </button>
                <button className="secondary small" disabled={busy === r.ref} onClick={() => void act(r.ref, "dismiss")}>
                  Dismiss
                </button>
                <button className="link-button" disabled={busy === r.ref} onClick={() => void act(r.ref, "not_this_kind")}>
                  Not this kind
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
    </>
  );
}

function when(iso: string): string {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return "";
  return new Date(t).toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" });
}

function person(role: string): string {
  const r = role.replace(/[-_]+/g, " ").trim();
  return r ? r.charAt(0).toUpperCase() + r.slice(1) : "A role";
}

function Detail({ d }: { d: ApprovalDetail }) {
  const lines = argumentLines(d.arguments, d.tool);
  const skill = d.skill as { diff?: string; text?: string; adds?: string; jobs?: string[] } | null;
  const [changes, setChanges] = useState(false);
  return (
    <>
      <p>
        {person(d.role)} asks to {toolAction(d.tool).replace(/^./, (c) => c.toLowerCase())}
        {d.reason ? `: ${d.reason.replace(/\.$/, "")}.` : "."}
      </p>
      {skill && (
        <p>
          {skill.adds ? (
            <>
              <b>What it adds over a brief:</b> {skill.adds.replace(/\.$/, "")}.{" "}
            </>
          ) : null}
          {skill.jobs && skill.jobs.length > 0 ? (
            <>
              <b>Earlier jobs of its kind:</b> {skill.jobs.join(", ")}.{" "}
            </>
          ) : null}
          <span className="muted">If you decline it, Ombro won't suggest it again.</span>
        </p>
      )}
      <div className="what-it-does">
        <b>Approving it will {toolAction(d.tool).replace(/^./, (c) => c.toLowerCase())}, with:</b>
        {lines.length > 0 ? (
          <dl>
            {lines.map(([k, v]) => (
              <div key={k} style={{ display: "contents" }}>
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="muted">Nothing more to send.</p>
        )}
      </div>
      {skill?.text && (
        <div className="proposed-file">
          <MarkdownFile text={String(skill.text)} />
        </div>
      )}
      {skill?.diff && (
        <>
          <button className="text-button" aria-expanded={changes} onClick={() => setChanges(!changes)}>
            {changes ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
            {changes ? "Hide what changes" : "Show what changes"}
          </button>
          {changes && <pre>{String(skill.diff)}</pre>}
        </>
      )}
      <p className="muted">
        From the job {d.job_name}
        {d.edited ? " · changed since it was staged" : ""}
      </p>
    </>
  );
}
