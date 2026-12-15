// A job's details, as a page of its own, from its handover in the Hub or the side panel: the brief it
// ran from (the copy of the spec it keeps), then Ombro's record of how it went, once it has ended.

import { MessageSquare } from "lucide-react";
import { HubFrame, ItemHead, useBackToHub } from "../components/HubFrame";
import { Markdown } from "../components/Markdown";
import { useStore } from "../store/store";

/** The record without its own heading: the page gives it one. */
function withoutHeading(record: string): string {
  return record.replace(/^#\s+(Job details|Ombro's record)\s*\n+/, "").trim();
}

export function BriefPage() {
  const { brief, record, hub, show, readHandover, discussBrief, detailsFrom } = useStore();
  const toHub = useBackToHub();
  const back =
    detailsFrom === "chat"
      ? { label: "Back to the chat", go: () => show("chat") }
      : detailsFrom === "report" && brief
        ? { label: "Back to the handover", go: () => void readHandover(brief.job_id) }
        : toHub;
  const item = brief ? hub.find((i) => i.ref === `j:${brief.job_id}`) : undefined;
  return (
    <div className="page report-page">
      <HubFrame>
        {brief ? (
          <>
            <ItemHead type="job" title={brief.name} when={item?.when} item={item} back={back} />
            <div className="report-card">
              <div className="report-head">
                <span>
                  <b>Brief</b>
                </span>
                {brief.spec ? (
                  <span className="report-tools">
                    <button
                      className="text-button"
                      onClick={() => void discussBrief(brief.job_id)}
                      title="Start a chat about this brief: change it, start it again or schedule it"
                    >
                      <MessageSquare size={16} /> Discuss this brief
                    </button>
                  </span>
                ) : null}
              </div>
              <div className="report-body">
                {brief.spec ? <Markdown text={brief.spec} /> : <p className="muted">This job has no brief saved.</p>}
              </div>
            </div>
            <div className="report-card">
              <div className="report-head">
                <span>
                  <b>Job details</b>
                </span>
              </div>
              <div className="report-body">
                {record ? (
                  <Markdown className="record" text={withoutHeading(record)} />
                ) : (
                  <p className="muted">The job's details are written when it ends.</p>
                )}
              </div>
            </div>
          </>
        ) : (
          <p className="muted">Opening the job's details…</p>
        )}
      </HubFrame>
    </div>
  );
}
