// The Hub: every job, approval, alert and idea in one list. Running at the top, then New, Starred (an
// item is here as well as where it belongs) and Completed. A line opens its item; its star and,
// under the pointer, its tick (a new item's, to complete it unopened) and its cross work from the
// list. A running job has nothing to open yet.

import { useLayoutEffect, useRef } from "react";
import { SquareCheckBig, X } from "lucide-react";
import type { HubItem } from "../api/types";
import { ConfirmButton } from "../components/ConfirmButton";
import { Badge, HubFrame, StarButton, partName } from "../components/HubFrame";
import { counted, hubDate, hubSections, hubTitle, type HubFilter, type Section } from "../store/hub";
import { useStore } from "../store/store";

// How far down the list was, to come back to from an item's page.
let left = 0;

function Dot({ item }: { item: HubItem }) {
  const fresh = item.state !== "completed";
  return <span className={fresh ? "hub-dot on" : "hub-dot"} role="img" aria-label={item.state === "new" ? "New" : fresh ? "Running" : "Seen"} />;
}

function RunningLine({ item }: { item: HubItem }) {
  const stopJob = useStore((s) => s.stopJob);
  return (
    <li className="hub-line running">
      <div className="hub-line-top">
        <Dot item={item} />
        <Badge type={item.type} />
        <span className="hub-title">{hubTitle(item)}</span>
        <span className="hub-stop">
          <ConfirmButton label="Stop" ask="Stop it? It writes its handover first." onConfirm={() => stopJob(item.job_id)} />
        </span>
        <StarButton item={item} />
        <span className="hub-when">Now</span>
      </div>
    </li>
  );
}

function Line({ item }: { item: HubItem }) {
  const { openItem, removeItem, hubAct } = useStore();
  const completes = item.state === "new" && item.type !== "approval"; // an approval is decided, not ticked off
  return (
    <li className={item.state === "new" ? "hub-line new" : "hub-line"}>
      <div className="hub-line-top">
        <Dot item={item} />
        <Badge type={item.type} />
        {/* The button's reach is the whole line (app.css); the star, the tick and the cross sit above it. */}
        <button className="hub-title hub-open" onClick={() => openItem(item)}>
          {hubTitle(item)}
        </button>
        <time className="hub-when" dateTime={item.when}>
          {hubDate(item.when)}
        </time>
        {completes && (
          // The same as opening it: an alert that changes later is new again.
          <button className="hub-complete" aria-label={`Mark ${hubTitle(item)} as completed`} title="Mark as completed" onClick={() => void hubAct(item.ref, "seen")}>
            <SquareCheckBig size={17} />
          </button>
        )}
        {item.removable && (
          <button className="hub-remove" aria-label={`Remove ${hubTitle(item)} from the Hub`} title="Remove it from the Hub" onClick={() => void removeItem(item)}>
            <X size={18} />
          </button>
        )}
      </div>
      <div className="hub-line-under">
        <span className="hub-preview">{item.preview}</span>
        <StarButton item={item} />
      </div>
    </li>
  );
}

/** What an empty part says: its first words stand out, the rest is under them. */
const NOTHING: Record<HubFilter, [string, string]> = {
  all: ["Nothing here yet.", "Jobs, approvals, alerts and ideas all land in the Hub."],
  approvals: ["No approvals.", "When something needs your yes before it's sent or changed, it waits here."],
  jobs: ["No jobs.", "Brief a task in a chat, and its job shows here."],
  alerts: ["No alerts.", "Settings › Watching says what Ombro keeps an eye on."],
  ideas: ["No ideas just now.", "When Ombro thinks of something worth doing, it shows here."],
  starred: ["Nothing starred.", "Star an item to keep it to hand here."],
};
/** An empty section of the list, in a line. Running has none: it shows only while something runs. */
const EMPTY_SECTION: Record<Section["id"], string> = {
  running: "",
  new: "You're up to date.",
  starred: "Starred items appear here.",
  completed: "Completed items appear here.",
};

function Empty({ filter }: { filter: HubFilter }) {
  const [first, rest] = NOTHING[filter];
  return (
    <section className="hub-section hub-empty" aria-label={partName(filter)}>
      <h2>{partName(filter)}</h2>
      <p>
        <b>{first}</b>
      </p>
      <p>{rest}</p>
    </section>
  );
}

export function Hub() {
  const { hub, hubFilter, hubPrefs } = useStore();
  const page = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = page.current;
    if (el) el.scrollTop = left;
    return () => {
      left = el?.scrollTop ?? 0;
    };
  }, []);
  const sections = hubSections(hub, hubFilter, hubPrefs);
  return (
    <div className="page" ref={page}>
      <HubFrame list>
        {sections.length === 0 && <Empty filter={hubFilter} />}
        {sections.map((s) => (
          <section key={s.id} className="hub-section" aria-label={s.title}>
            <h2>{counted(s.title, s.items.length)}</h2>
            {s.items.length === 0 ? (
              <p className="hub-none">{EMPTY_SECTION[s.id]}</p>
            ) : (
              <ul className="hub-lines">
                {s.items.map((i) => (i.state === "running" ? <RunningLine key={i.ref} item={i} /> : <Line key={i.ref} item={i} />))}
              </ul>
            )}
          </section>
        ))}
      </HubFrame>
    </div>
  );
}
