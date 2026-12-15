// An alert's page in the Hub: what Ombro noticed, in full, and what you can do about it.

import { HubFrame, ItemHead, useBackToHub } from "../components/HubFrame";
import { MarkdownFile } from "../components/Markdown";
import { useStore } from "../store/store";

export function AlertPage() {
  const { screenArgs, hub, hubAct, showSettings, readHandover, show, say } = useStore();
  const back = useBackToHub();
  const item = hub.find((i) => i.ref === screenArgs);

  async function act(action: string, until?: string, said = "") {
    await hubAct(screenArgs, action, until);
    show("hub");
    if (said) say(said);
  }

  return (
    <div className="page">
      <HubFrame>
        {item ? (
          <>
            <ItemHead type="alert" title={item.title} when={item.when} item={item} back={back} />
            <div className="alert-body">{item.body ? <MarkdownFile text={item.body} /> : <p className="muted">Nothing more to add.</p>}</div>
            <div className="actions">
              {item.action === "sign_in" && (
                <button className="primary" onClick={() => showSettings("browser")}>
                  Sign in{item.site ? ` to ${item.site}` : ""}
                </button>
              )}
              {item.job_id && (
                <button className="secondary" onClick={() => void readHandover(item.job_id)}>
                  See the job
                </button>
              )}
              <button className="secondary" onClick={() => void act("snooze", "tomorrow", "It comes back tomorrow at 9.")}>
                Remind me tomorrow
              </button>
              <button className="text-button" onClick={() => void act("not_this_kind", undefined, "Ombro will raise fewer like it.")}>
                Not this kind
              </button>
            </div>
          </>
        ) : (
          <p className="muted">This alert is no longer in the Hub.</p>
        )}
      </HubFrame>
    </div>
  );
}
