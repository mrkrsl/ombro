// A job's page in the Hub: its handover, the same parts as the side panel shows when a job is
// delivered, under the Hub's own head. Its summary folds away, and stays as you left it.

import { Download, Info } from "lucide-react";
import { Deliverables, HandoverText } from "../components/Handover";
import { HubFrame, ItemHead, useBackToHub } from "../components/HubFrame";
import { useStore } from "../store/store";

export function ReportPage() {
  const { report, hub, readBrief, openJob, remote } = useStore();
  const back = useBackToHub();
  return (
    <div className="page handover-page">
      <HubFrame>
        {report ? (
          <>
            <ItemHead
              type="job"
              title={report.name}
              when={report.finished_at ?? report.created_at}
              item={hub.find((i) => i.ref === `j:${report.job_id}`)}
              back={back}
              tools={
                <>
                  <button className="item-tool" aria-label="Job details" title="Job details: the brief and Ombro's record" onClick={() => void readBrief(report.job_id)}>
                    <Info size={22} />
                  </button>
                  <button
                    className="item-tool"
                    aria-label={remote ? "Save its files to this computer" : "Open its files"}
                    title={remote ? "Save its files to this computer" : "Open its files"}
                    onClick={() => void openJob(report.job_id)}
                  >
                    <Download size={22} />
                  </button>
                </>
              }
            />
            <HandoverText report={report} />
            <Deliverables report={report} />
          </>
        ) : (
          <p className="muted">Opening the handover…</p>
        )}
      </HubFrame>
    </div>
  );
}
