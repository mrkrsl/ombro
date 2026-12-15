// Home: Ombro's avatar, who you're working with, how things stand, what's running or new in the Hub,
// the crews, and the greeting above the input. Each line that has a page of its own opens it.
// Typing starts a chat.

import type { ReactElement } from "react";
import { Bell, CalendarClock, Check, Layers, Lightbulb, SquarePlay, UserRoundGroup } from "lucide-react";
import { HomeAvatar, ReplyAvatar } from "../components/Avatar";
import { Markdown } from "../components/Markdown";
import { opening } from "../store/conversation";
import { counted, hubTitle } from "../store/hub";
import { useStore } from "../store/store";

/** How many of the Hub's items are listed, before "+3". */
const SHOWN = 5;

function Fact({ icon, count, one, many = `${one}s`, go }: { icon: ReactElement; count: number; one: string; many?: string; go: () => void }) {
  return (
    <button className="home-line" onClick={go}>
      {icon}
      <span>
        <b>{count}</b> {count === 1 ? one : many}
      </span>
    </button>
  );
}

function InTheHub() {
  const { hub, show, openItem } = useStore();
  const now = [...hub.filter((i) => i.state === "running"), ...hub.filter((i) => i.state === "new")];
  const toHub = () => {
    useStore.setState({ hubFilter: "all" });
    show("hub");
  };
  return (
    <section className="home-block" aria-label="In the Hub">
      <button className="home-line heading" onClick={toHub}>
        <Layers size={22} />
        <h3>{counted("In the Hub", now.length)}</h3>
      </button>
      {now.length === 0 && <p className="home-none muted">Nothing is running or new.</p>}
      {now.slice(0, SHOWN).map((i) =>
        i.state === "running" ? (
          <button key={i.ref} className="home-item running" onClick={toHub}>
            <span className={`home-dot ${i.type}`} />
            <span className="home-item-title">{hubTitle(i)}</span>
            <span className="home-item-state">Running</span>
          </button>
        ) : (
          <button key={i.ref} className="home-item" onClick={() => openItem(i)}>
            <span className={`home-dot ${i.type}`} />
            <span className="home-item-title">{hubTitle(i)}</span>
          </button>
        ),
      )}
      {now.length > SHOWN && (
        <button className="home-item more" aria-label={`${now.length - SHOWN} more in the Hub`} onClick={toHub}>
          +{now.length - SHOWN}
        </button>
      )}
    </section>
  );
}

export function Home() {
  const { summary, counts, show, showSettings } = useStore();
  if (!summary) return <div className="page" />;
  // Every new chat starts here, after /new too: the line above the input says the last chat was saved.
  const c = summary.counts;
  const toCrews = () => showSettings("crews");
  // The red team is listed as one more crew, last, while it's on.
  const red = summary.red_team?.enabled ? [{ name: "red team", title: summary.red_team.title }] : [];
  const crews = [...summary.crews, ...red];
  return (
    <div className="page">
      <div className="home">
        <div className="home-grid">
          <div className="logo-wrap">
            <HomeAvatar />
          </div>
          <div className="home-facts">
            <h2 className="who">{summary.name ? `Working with ${summary.name}` : "Working with you"}</h2>
            <section aria-label="How things stand">
              <Fact icon={<UserRoundGroup size={22} />} count={c.crews_ready} one="crew ready to work" many="crews ready to work" go={toCrews} />
              <Fact icon={<SquarePlay size={22} />} count={counts?.active ?? c.active_jobs} one="active job" go={() => show("jobs")} />
              <Fact icon={<CalendarClock size={22} />} count={counts?.scheduled ?? c.scheduled_jobs} one="scheduled job" go={() => show("scheduled")} />
              <Fact icon={<Check size={22} />} count={counts?.waiting ?? c.waiting} one="approval" go={() => show("approvals")} />
              <Fact icon={<Bell size={22} />} count={counts?.alerts ?? c.alerts ?? 0} one="alert" go={() => show("alerts")} />
              <Fact icon={<Lightbulb size={22} />} count={counts?.ideas ?? c.ideas ?? 0} one="idea" go={() => show("ideas")} />
            </section>
            <InTheHub />
            <section className="home-block" aria-label="Crews">
              <button className="home-line heading" onClick={toCrews}>
                <UserRoundGroup size={22} />
                <h3>
                  {["Lead", "Ombro"].includes(summary.lead.title) ? "Ombro" : summary.lead.title} (lead){crews.length > 0 && " +"}
                </h3>
              </button>
              {crews.map((crew) => (
                <button key={crew.name} className="home-item crew" onClick={toCrews}>
                  <span className="home-item-title">{crew.title}</span>
                </button>
              ))}
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}

/** The Lead's first line, above the input: the greeting, or that the last chat was saved. It is
 * the conversation's first line, so it looks like one. */
export function HomeGreeting() {
  const name = useStore((s) => s.summary?.name ?? "");
  const opener = useStore((s) => s.opener);
  const first = useStore((s) => s.chats.length === 0);
  // A fresh install: set-up's first question is the greeting (it arrives a moment after start).
  const welcome = useStore((s) => (s.welcome ? s.conversations[s.current ?? ""]?.question?.field.label ?? "" : null));
  if (welcome === "") return null;
  const text = welcome ?? opener ?? opening(name, first);
  return (
    <div className="column greeting-turn">
      <div className="turn">
        <ReplyAvatar id="home:greeting" seed={text} moving />
        <Markdown className="greeting line lead" text={text} />
      </div>
    </div>
  );
}
