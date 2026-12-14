// The sidebar: the wordmark, Jobs, Inbox and Scheduled, a rule, New and the chats; the settings
// cog in the bottom-left corner (in the foot instead, when the page has one).

import { BriefcaseBusiness, CalendarClock, Inbox, PanelLeft, Pin, PinOff, Plus, Settings, Smartphone, X } from "lucide-react";
import { JobAvatar } from "./Avatar";
import { useStore } from "../store/store";
import { Logo } from "./Logo";
import { clampSidebar, SIDEBAR_DEFAULT, Splitter } from "./Splitter";

/** Settings, as the cog alone. */
export function SettingsCog() {
  const screen = useStore((s) => s.screen);
  const show = useStore((s) => s.show);
  return (
    <button
      className="icon-button settings-cog"
      aria-label="Settings"
      title="Settings"
      onClick={() => show("settings")}
      aria-current={screen === "settings" ? "page" : undefined}
    >
      <Settings size={24} />
    </button>
  );
}

/** `cog`: the settings cog goes at the sidebar's foot (there's no foot under the page). */
export function Sidebar({ cog = true }: { cog?: boolean }) {
  const { chats, counts, summary, screen, chatOn, current, goHome, openChat, deleteChat, pinChat, show, toggleSidebar, resumeSetup, running, setSizes } =
    useStore();
  // Set-up in progress, to come back to from a page (not while its welcome waits on the home screen).
  const setup = useStore((s) =>
    s.welcome
      ? undefined
      : Object.values(s.conversations).find((c) => c.kind === "setup" && (c.state === "working" || c.state === "waiting")),
  );
  const onSetup = !!setup && current === setup.id && (screen === "chat" || screen === "home");
  const c = counts ?? (summary
    ? {
        active: summary.counts.active_jobs,
        waiting: summary.counts.waiting,
        scheduled: summary.counts.scheduled_jobs,
        unseen: summary.counts.unseen_jobs,
        alerts: summary.counts.alerts ?? 0,
      }
    : null);
  // Jobs counts the running ones and the finished ones whose handover hasn't been opened; a check
  // shows while there are any of the latter.
  const jobsCount = c ? c.active + c.unseen : 0;
  return (
    <nav className="sidebar" aria-label="Ombro">
      <Splitter
        side="right"
        label="Resize the sidebar"
        onDrag={(x) => setSizes({ sidebar: clampSidebar(x) })}
        onDone={() => setSizes({}, true)}
        onReset={() => setSizes({ sidebar: SIDEBAR_DEFAULT }, true)}
      />
      <div className="sidebar-top" data-tauri-drag-region>
        <button className="icon-button" aria-label="Hide the sidebar" onClick={toggleSidebar}>
          <PanelLeft size={22} />
        </button>
      </div>
      <div className="logo-wrap" data-tauri-drag-region>
        <Logo size={30} />
      </div>
      <div className="sidebar-nav">
        <button className="nav" onClick={() => show("jobs")} aria-current={screen === "jobs" ? "page" : undefined}>
          <BriefcaseBusiness size={22} /> Jobs{jobsCount ? ` (${jobsCount})` : ""}
          {c && c.unseen > 0 && <span className="alert-dot jobs-new" aria-label="Newly completed" role="img" title="Newly completed" />}
        </button>
        <button className="nav" onClick={() => show("approvals")} aria-current={screen === "approvals" ? "page" : undefined}>
          <Inbox size={22} /> Inbox{c ? ` (${c.waiting + (c.alerts ?? 0)})` : ""}
        </button>
        <button className="nav" onClick={() => show("scheduled")} aria-current={screen === "scheduled" ? "page" : undefined}>
          <CalendarClock size={22} /> Scheduled{c ? ` (${c.scheduled})` : ""}
        </button>
      </div>
      <hr className="sidebar-rule" />
      <button className="nav new" onClick={goHome} aria-current={screen === "home" ? "page" : undefined}>
        <Plus size={22} /> New
      </button>
      <ul className="chats" aria-label="Chats">
        {setup && (
          <li>
            <button className="chat-link" aria-current={onSetup ? "page" : undefined} onClick={resumeSetup}>
              Setting up Ombro
            </button>
          </li>
        )}
        {chats.map((chat) => (
          <li key={chat.name} className={chat.pinned ? "chat-row pinned" : "chat-row"}>
            <button
              className="chat-link"
              title={`${chat.title} (${chat.when})`}
              aria-current={screen === "chat" && chatOn === chat.name ? "page" : undefined}
              onClick={() => void openChat(chat.name)}
            >
              {chat.jobs.some((id) => running.includes(id)) && (
                <JobAvatar title={chat.title} />
              )}
              {chat.pinned && <Pin className="pin-mark" size={13} aria-label="Pinned" />}
              {chat.via && <Smartphone className="pin-mark" size={13} aria-label="From your phone" />}
              {chat.title}
            </button>
            {/* Shown on hover only, so the title reads in full until then. No confirmation: the chat
                moves to the chats folder's Archive/, kept as it was. */}
            <button
              className="icon-button chat-pin"
              aria-label={chat.pinned ? "Unpin this chat" : "Pin this chat"}
              title={chat.pinned ? "Unpin this chat" : "Pin this chat to the top"}
              onClick={() => void pinChat(chat.name, !chat.pinned)}
            >
              {chat.pinned ? <PinOff size={15} /> : <Pin size={15} />}
            </button>
            <button
              className="icon-button chat-delete"
              aria-label="Delete this chat"
              title="Delete this chat (it's kept in Chats/Archive)"
              onClick={() => void deleteChat(chat.name)}
            >
              <X size={15} />
            </button>
          </li>
        ))}
      </ul>
      {cog && (
        <div className="sidebar-cog">
          <SettingsCog />
        </div>
      )}
    </nav>
  );
}
