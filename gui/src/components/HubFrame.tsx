// What the Hub's list and its items' pages share: the menu at the left (it folds to its icons),
// the badge saying what an item is, its star, and the head of an item's page.

import { useEffect, useState, type ReactElement, type ReactNode } from "react";
import { ArrowLeft, Bell, Check, Layers, Lightbulb, Menu, Play, Square, SquareCheckBig, SquarePlay, Star, ToggleLeft, ToggleRight, X } from "lucide-react";
import type { HubItem } from "../api/types";
import { counted, hubDate, ofFilter, type HubFilter } from "../store/hub";
import { useStore } from "../store/store";

const PARTS: [HubFilter, string, ReactElement][] = [
  ["all", "All", <Layers key="a" size={22} />],
  ["approvals", "Approvals", <Check key="p" size={22} />],
  ["jobs", "Jobs", <SquarePlay key="j" size={22} />],
  ["alerts", "Alerts", <Bell key="l" size={22} />],
  ["ideas", "Ideas", <Lightbulb key="i" size={22} />],
];

/** A part's name, as the menu has it. */
export function partName(filter: HubFilter): string {
  return PARTS.find(([id]) => id === filter)?.[1] ?? "Starred";
}

const SWITCH = 22;
const MARK = 10;

/** A switch that says what it shows, names or no names: play for running, a square for completed, at
 * its top right. The mark's lines are as thick as the switch's (an icon's scale with its size). */
function SwitchIcon({ on, of }: { on: boolean; of: "running" | "completed" }) {
  const Toggle = on ? ToggleRight : ToggleLeft;
  const Mark = of === "running" ? Play : Square;
  return (
    <span className={on ? "hub-switch" : "hub-switch off"}>
      <Toggle size={SWITCH} />
      <Mark size={MARK} strokeWidth={(2 * SWITCH) / MARK} className="hub-switch-mark" />
    </span>
  );
}

/** The Hub's menu. Its counts are of what's new; on the list, two switches under a rule hide the
 * running and the completed items (they stay in the Hub). */
function HubNav({ list }: { list: boolean }) {
  const { hub, hubFilter, hubPrefs, setHubPrefs, show } = useStore();
  const { narrow } = hubPrefs;
  const go = (filter: HubFilter) => {
    useStore.setState({ hubFilter: filter });
    show("hub");
  };
  const part = (id: HubFilter, label: string, icon: ReactElement, n: number, apart = false) => (
    <button
      key={id}
      className={apart ? "settings-link apart" : "settings-link"}
      aria-current={list && hubFilter === id ? "page" : undefined}
      aria-label={narrow ? counted(label, n) : undefined}
      title={narrow ? counted(label, n) : undefined}
      onClick={() => go(id)}
    >
      {icon} {!narrow && counted(label, n)}
    </button>
  );
  const here = ofFilter(hub, hubFilter);
  const toggle = (key: "running" | "completed", label: string) => {
    const n = counted(label, here.filter((i) => i.state === key).length);
    const on = hubPrefs[key];
    return (
      <button
        className="settings-link"
        role="switch"
        aria-checked={on}
        aria-label={n}
        title={`${on ? "Hide" : "Show"} ${label.toLowerCase()} items`}
        onClick={() => setHubPrefs({ [key]: !on })}
      >
        <SwitchIcon on={on} of={key} /> {!narrow && n}
      </button>
    );
  };
  return (
    <nav className="settings-nav hub-nav" aria-label="Hub">
      <button
        className="hub-fold"
        aria-label={narrow ? "Show the menu's names" : "Hide the menu's names"}
        title={narrow ? "Show the menu's names" : "Hide the menu's names"}
        aria-expanded={!narrow}
        onClick={() => setHubPrefs({ narrow: !narrow })}
      >
        <Menu size={20} />
      </button>
      {PARTS.map(([id, label, icon]) => part(id, label, icon, ofFilter(hub, id).filter((i) => i.state === "new").length))}
      {part("starred", "Starred", <Star size={22} />, hub.filter((i) => i.starred).length, true)}
      {list && (
        <>
          <hr />
          {toggle("running", "Running")}
          {toggle("completed", "Completed")}
        </>
      )}
    </nav>
  );
}

/** The menu, and beside it the list (`list`) or one item's page. */
export function HubFrame({ list = false, children }: { list?: boolean; children: ReactNode }) {
  const narrow = useStore((s) => s.hubPrefs.narrow);
  return (
    <div className={`hub-screen${narrow ? " narrow" : ""}`}>
      <HubNav list={list} />
      <div className={list ? "hub-list" : "hub-item"}>{children}</div>
    </div>
  );
}

const TYPES: Record<HubItem["type"], string> = { job: "Job", approval: "Approval", alert: "Alert", idea: "Idea" };

export function Badge({ type }: { type: HubItem["type"] }) {
  return <span className={`hub-badge ${type}`}>{TYPES[type]}</span>;
}

export function StarButton({ item, size = 18 }: { item: HubItem; size?: number }) {
  const hubAct = useStore((s) => s.hubAct);
  const label = item.starred ? "Take the star off" : "Star it";
  return (
    <button
      className={`hub-star${item.starred ? " on" : ""}`}
      aria-label={label}
      title={label}
      aria-pressed={item.starred}
      onClick={() => void hubAct(item.ref, item.starred ? "unstar" : "star")}
    >
      <Star size={size} />
    </button>
  );
}

/** The head of an item's page: back to where you came from and its title; under it what it is and
 * when, and at the right its star, what its type adds (`tools`), and Remove. */
export function ItemHead({ type, title, when, item, back, tools }: {
  type: HubItem["type"];
  title: string;
  when: string | null | undefined;
  item?: HubItem; // its line in the Hub; none for what isn't listed, such as a removed job
  back: { label: string; go: () => void };
  tools?: ReactNode;
}) {
  const removeItem = useStore((s) => s.removeItem);
  return (
    <header className="item-head">
      <div className="item-head-title">
        <button className="item-back" aria-label={back.label} title={back.label} onClick={back.go}>
          <ArrowLeft size={22} />
        </button>
        <h1>{title}</h1>
      </div>
      <div className="item-head-facts">
        <Badge type={type} />
        <span>{hubDate(when)}</span>
        <span className="item-head-tools">
          {item && <StarButton item={item} size={22} />}
          {tools}
          {item?.removable && (
            <button className="item-tool" aria-label="Remove it from the Hub" title="Remove it from the Hub" onClick={() => void removeItem(item)}>
              <X size={22} />
            </button>
          )}
        </span>
      </div>
    </header>
  );
}

/** Back to the Hub's list, as it was left. */
export function useBackToHub(): { label: string; go: () => void } {
  const show = useStore((s) => s.show);
  return { label: "Back to the Hub", go: () => show("hub") };
}

/** How long a choice shows as taken in before its page goes back to the list. */
export const ACCEPTED_MS = 500;

/** Back to the list by itself once you've dealt with the item on screen: `accept` says it was taken
 * in (`accepted`, shown in place of the buttons), then the list comes back, with `notice` on it.
 * Going elsewhere first stops it. */
export function useAccepted(): { accepted: string; accept: (text: string, notice?: string) => void } {
  const { screenArgs, show, say } = useStore();
  const [kept, setKept] = useState<{ ref: string; text: string; notice: string } | null>(null);
  const here = kept?.ref === screenArgs ? kept : null;
  useEffect(() => {
    if (!here) return;
    const timer = setTimeout(() => {
      setKept(null);
      show("hub");
      if (here.notice) say(here.notice);
    }, ACCEPTED_MS);
    return () => clearTimeout(timer);
  }, [here, show, say]);
  return { accepted: here?.text ?? "", accept: (text, notice = "") => setKept({ ref: screenArgs, text, notice }) };
}

export function Accepted({ text }: { text: string }) {
  return (
    <div className="actions accepted" role="status">
      <SquareCheckBig size={20} /> {text}
    </div>
  );
}
