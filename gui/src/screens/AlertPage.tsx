// An alert's or an idea's page in the Hub: what Ombro noticed or suggests, in full, and what you can do about it.

import { HubFrame, ItemHead, useBackToHub } from "../components/HubFrame";
import { MarkdownFile } from "../components/Markdown";
import type { HubItem } from "../api/types";
import { screenFor, useStore } from "../store/store";

const TAKE_UP: Record<string, string> = { brief: "Brief it", schedule: "Schedule it", watch: "Keep an eye on it", fix: "Fix the brief" };

/** A tip (ombro.tips) says what its button reads, and the page it opens unless that's a chat. */
const isTip = (item: HubItem) => item.source === "tips";

/** The button that takes an item up in a new chat: what an idea offers, or a brief from an alert.
 * None for Ombro's own notes (the morning digest, the watches' tokens) and those with another way on. */
export function takenUpAs(item: HubItem): string {
  if (isTip(item)) return item.page ? "" : (item.button ?? "");
  if (item.type === "idea") return TAKE_UP[item.action ?? "brief"] ?? "";
  return item.action || item.source === "digest" || item.source === "watches" ? "" : TAKE_UP.brief;
}

export function AlertPage() {
  const { screenArgs, hub, hubAct, showSettings, readHandover, show, say, takeUp } = useStore();
  const back = useBackToHub();
  const item = hub.find((i) => i.ref === screenArgs);

  async function act(action: string, until?: string, said = "") {
    await hubAct(screenArgs, action, until);
    show("hub");
    if (said) say(said);
  }

  // Done with once its page is open: nothing more comes of it in the Hub.
  async function openTip(page: string) {
    await hubAct(screenArgs, "done");
    showSettings(screenFor(page).page ?? "you");
  }

  return (
    <div className="page">
      <HubFrame>
        {item ? (
          <>
            <ItemHead type={item.type} title={item.title} when={item.when} item={item} back={back} />
            <div className="alert-body">{item.body ? <MarkdownFile text={item.body} /> : <p className="muted">Nothing more to add.</p>}</div>
            <div className="actions">
              {item.action === "sign_in" && (
                <button className="primary" onClick={() => showSettings("browser")}>
                  Sign in{item.site ? ` to ${item.site}` : ""}
                </button>
              )}
              {item.action === "calendar" && (
                <button className="primary" onClick={() => showSettings("watching")}>
                  Connect a calendar
                </button>
              )}
              {isTip(item) && item.page && (
                <button className="primary" onClick={() => void openTip(item.page ?? "")}>
                  {item.button}
                </button>
              )}
              {takenUpAs(item) && (
                <button className={item.type === "idea" ? "primary" : "secondary"} onClick={() => void takeUp(item.ref)}>
                  {takenUpAs(item)}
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
              <button className="text-button" onClick={() => void act("not_this_kind", undefined, isTip(item) ? "No more tips from now on." : "Ombro will raise fewer like it.")}>
                Not this kind
              </button>
            </div>
          </>
        ) : (
          <p className="muted">This is no longer in the Hub.</p>
        )}
      </HubFrame>
    </div>
  );
}
