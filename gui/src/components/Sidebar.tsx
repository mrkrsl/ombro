// The sidebar: the wordmark, the Hub and Scheduled, a rule, New and the chats; the settings
// cog in the bottom-left corner (in the foot instead, when the page has one).

import { CalendarClock, Layers, PanelLeft, Plus, Settings, Smartphone, Star, X } from "lucide-react";
import { JobAvatar } from "./Avatar";
import { counted } from "../store/hub";
import { HUB_ITEM_SCREENS, useStore } from "../store/store";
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
  const { chats, counts, summary, screen, chatOn, current, goHome, openChat, deleteChat, starChat, show, toggleSidebar, resumeSetup, running, setSizes } =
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
        waiting: summary.counts.waiting,
        scheduled: summary.counts.scheduled_jobs,
        unseen: summary.counts.unseen_jobs,
        alerts: summary.counts.alerts ?? 0,
        ideas: summary.counts.ideas ?? 0,
      }
    : null);
  // What's new in the Hub: handovers not opened yet, approvals to decide, alerts not seen. The dot
  // shows while there are any.
  const fresh = c ? c.unseen + c.waiting + (c.alerts ?? 0) + (c.ideas ?? 0) : 0;
  const onHub = screen === "hub" || HUB_ITEM_SCREENS.includes(screen);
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
        <button
          className="nav"
          onClick={() => {
            useStore.setState({ hubFilter: "all" });
            show("hub");
          }}
          aria-current={onHub ? "page" : undefined}
        >
          <Layers size={22} /> {counted("Hub", fresh)}
          {fresh > 0 && <span className="alert-dot" aria-label="Something new" role="img" title="Something new" />}
        </button>
        <button className="nav" onClick={() => show("scheduled")} aria-current={screen === "scheduled" ? "page" : undefined}>
          <CalendarClock size={22} /> {counted("Scheduled", c?.scheduled ?? 0)}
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
          <li key={chat.name} className={chat.pinned ? "chat-row starred" : "chat-row"}>
            <button
              className="chat-link"
              title={`${chat.title} (${chat.when})`}
              aria-current={screen === "chat" && chatOn === chat.name ? "page" : undefined}
              onClick={() => void openChat(chat.name)}
            >
              {chat.jobs.some((id) => running.includes(id)) && (
                <JobAvatar title={chat.title} />
              )}
              {chat.pinned && <Star className="chat-mark starred" size={13} aria-label="Starred" />}
              {chat.via && <Smartphone className="chat-mark" size={13} aria-label="From your phone" />}
              {chat.title}
            </button>
            {/* Shown on hover only, so the title reads in full until then. No confirmation: the chat
                moves to the chats folder's Archive/, kept as it was. */}
            <button
              className={chat.pinned ? "icon-button chat-star on" : "icon-button chat-star"}
              aria-label={chat.pinned ? "Take this chat's star off" : "Star this chat"}
              title={chat.pinned ? "Take this chat's star off" : "Star this chat, to keep it at the top"}
              aria-pressed={chat.pinned}
              onClick={() => void starChat(chat.name, !chat.pinned)}
            >
              <Star size={15} />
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
