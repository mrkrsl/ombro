// The sidebar: the wordmark, New, the chats, then Jobs, Approvals, Scheduled and Settings.

import { BriefcaseBusiness, CalendarClock, Check, CircleCheck, PanelLeft, Pin, PinOff, Plus, Settings, X } from "lucide-react";
import { JobAvatar } from "./Avatar";
import { useStore } from "../store/store";
import { Logo } from "./Logo";
import { clampSidebar, SIDEBAR_DEFAULT, Splitter } from "./Splitter";

export function Sidebar() {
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
        <Logo size={27} />
      </div>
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
      <div className="sidebar-foot">
        <button className="nav" onClick={() => show("jobs")} aria-current={screen === "jobs" ? "page" : undefined}>
          <BriefcaseBusiness size={22} /> Jobs{jobsCount ? ` (${jobsCount})` : ""}
          {c && c.unseen > 0 && (
            <CircleCheck size={18} className="jobs-new" aria-label="Newly completed" role="img">
              <title>Newly completed</title>
            </CircleCheck>
          )}
        </button>
        <button className="nav" onClick={() => show("approvals")} aria-current={screen === "approvals" ? "page" : undefined}>
          <Check size={22} /> Approvals{c ? ` (${c.waiting})` : ""}
        </button>
        <button className="nav" onClick={() => show("scheduled")} aria-current={screen === "scheduled" ? "page" : undefined}>
          <CalendarClock size={22} /> Scheduled{c ? ` (${c.scheduled})` : ""}
        </button>
        <button className="nav settings" onClick={() => show("settings")} aria-current={screen === "settings" ? "page" : undefined}>
          <Settings size={22} /> Settings
        </button>
      </div>
    </nav>
  );
}
