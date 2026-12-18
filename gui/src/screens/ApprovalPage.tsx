// An approval's page in the Hub: who asks and why, and what exactly it will send, as labelled lines
// rather than JSON; then Approve or Decline, or what became of it. Once decided, it says so for a
// moment and goes back to the list; one that didn't go through stays, to say what happened.

import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { ApprovalDetail } from "../api/types";
import { Accepted, HubFrame, ItemHead, useAccepted, useBackToHub } from "../components/HubFrame";
import { MarkdownFile } from "../components/Markdown";
import { argumentLines, toolAction } from "../store/approvals";
import { useStore } from "../store/store";

const BECAME: Record<string, string> = {
  executing: "You approved it, and it's being done now.",
  executed: "You approved it, and it's done.",
  declined: "You declined it. It never ran.",
  failed: "You approved it, but it didn't go through.",
  uncertain: "Ombro lost contact while it was being done, so it may or may not have happened. Check, then say which.",
};

// Each approval goes by its long reference (job ID and number): the short one (`1015-1`) is the
// same for two jobs started in the same minute, and the server won't guess between them.
export function ApprovalPage() {
  const { screenArgs, hub, call, decide, say, load } = useStore();
  const back = useBackToHub();
  const { accepted, accept } = useAccepted();
  const item = hub.find((i) => i.ref === screenArgs);
  const ref = screenArgs.replace(/^a:/, "");
  const [d, setD] = useState<ApprovalDetail | "lost" | null>(null);
  const [busy, setBusy] = useState(false);
  const status = item?.status; // decided elsewhere (the phone, the terminal): read it again
  useEffect(() => {
    let here = true;
    void call((api) => api.get<ApprovalDetail>(`/approvals/${encodeURIComponent(ref)}`)).then((r) => {
      if (here) setD(r ?? "lost"); // call has said why
    });
    return () => {
      here = false;
    };
  }, [ref, status, call]);

  /** Its status as the Hub has it now: both calls below read the list again. */
  const became = () => useStore.getState().hub.find((i) => i.ref === screenArgs)?.status;

  async function act(approve: boolean) {
    setBusy(true);
    const problems = await decide(approve, [ref]);
    if (problems.length) say(problems.join("\n"), "error");
    else if (became() === (approve ? "executed" : "declined")) accept(approve ? "Approved" : "Declined");
    setBusy(false);
  }

  async function settle(sent: boolean) {
    setBusy(true);
    const done = await call((api) => api.post(`/approvals/${encodeURIComponent(ref)}/resolve`, { sent }));
    await load();
    if (done) accept("Noted");
    setBusy(false);
  }

  const now = (d && d !== "lost" ? d.status : status) ?? "";
  return (
    <div className="page">
      <HubFrame>
        {d === null && !item ? (
          <p className="muted">Opening…</p>
        ) : (
          <ItemHead type="approval" title={toolAction(d && d !== "lost" ? d.tool : (item?.tool ?? ""))} when={item?.when} item={item} back={back} />
        )}
        {d === "lost" && <p className="muted">This approval couldn't be opened.</p>}
        {d && d !== "lost" && (
          <div className="approval-open">
            <Detail d={d} />
            {accepted && <Accepted text={accepted} />}
            {!accepted && BECAME[now] && <p className="approval-became">{BECAME[now]}</p>}
            {!accepted && now === "pending" && (
              <div className="actions">
                <button className="primary" disabled={busy} onClick={() => void act(true)}>
                  Approve
                </button>
                <button className="secondary" disabled={busy} onClick={() => void act(false)}>
                  Decline
                </button>
                <span className="muted">Declined actions never run.</span>
              </div>
            )}
            {!accepted && now === "uncertain" && (
              <div className="actions">
                <button className="primary" disabled={busy} onClick={() => void settle(true)}>
                  It happened
                </button>
                <button className="secondary" disabled={busy} onClick={() => void settle(false)}>
                  It didn't
                </button>
              </div>
            )}
          </div>
        )}
      </HubFrame>
    </div>
  );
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
