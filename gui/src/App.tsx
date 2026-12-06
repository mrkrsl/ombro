// The window: the sidebar and the main column (title bar, notices, page) above the foot where you
// type, which runs under the sidebar to the window's left edge, the halftone shadow behind it; the
// side panel beside them all. The page is the home screen, a conversation, or one of the pages.

import { useEffect, type CSSProperties, type ReactElement } from "react";
import { panelWidth } from "./components/Splitter";
import { PanelLeft, PanelRight } from "lucide-react";
import { Composer } from "./components/Composer";
import { Halftone } from "./components/Halftone";
import { SettingsCog, Sidebar } from "./components/Sidebar";
import { LiveView } from "./components/LiveView";
import { Restarting, Toasts } from "./components/Toasts";
import { Conversation } from "./screens/Conversation";
import { Home, HomeGreeting } from "./screens/Home";
import { Inspector } from "./components/Inspector";
import { Logo } from "./components/Logo";
import { Approvals } from "./screens/Approvals";
import { Connect } from "./screens/Connect";
import { Jobs } from "./screens/Jobs";
import { Placeholder } from "./screens/Placeholder";
import { BriefPage } from "./screens/BriefPage";
import { ReportPage } from "./screens/ReportPage";
import { Scheduled } from "./screens/Scheduled";
import { Settings, settingsTitle } from "./screens/settings/Settings";
import { isMac, onTrayOpen, quitApp, setTray, startZoom } from "./platform";
import { shortcutFor } from "./shortcuts";
import { inTauri } from "./api/serve";
import { linkNotice, useStore } from "./store/store";
import { startUpdates } from "./updates";

export default function App() {
  const s = useStore();
  const { status, problem, screen, current, conversations, sidebar, theme, titles, inspector } = s;

  useEffect(() => {
    void useStore.getState().start();
    void onTrayOpen((screen) => {
      const st = useStore.getState();
      // View › Chat: the chat on screen last, or the home screen when there is none.
      if (screen === "home" || (screen === "chat" && !st.current)) st.goHome();
      else if (screen !== "current") st.show(screen as Parameters<typeof st.show>[0]);
    });
  }, []);

  // The menu bar item shows the same counts as the sidebar.
  const counts = s.counts;
  useEffect(() => {
    if (counts)
      void setTray({ active: counts.active, scheduled: counts.scheduled, waiting: counts.waiting, unseen: counts.unseen, crews_ready: counts.crews_ready });
  }, [counts]);

  useEffect(() => startZoom(), []);
  useEffect(() => startUpdates(), []);

  // Keyboard shortcuts (shortcuts.ts): Cmd on macOS, Ctrl elsewhere.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      // Linux: Ctrl+Q quits, as in other desktop apps (macOS's Cmd+Q comes from its menu).
      if (!isMac && e.ctrlKey && !e.metaKey && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "q") {
        e.preventDefault();
        void quitApp();
        return;
      }
      const action = shortcutFor(e, isMac);
      if (!action) return;
      e.preventDefault();
      const st = useStore.getState();
      if (action === "new") st.goHome();
      else if (action === "sidebar") st.toggleSidebar();
      else if (action === "inspector") st.toggleInspector();
      else if (action === "settings") st.showSettings("you");
      else if (action === "commands") {
        // The / menu, in the input: from a page, the chat or home screen comes back first.
        if (st.screen !== "home" && st.screen !== "chat") st.current ? st.show("chat") : st.goHome();
        setTimeout(() => window.dispatchEvent(new Event("ombro:commands")), 0);
      } else st.show(action);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  // "Same as the system": follow it when it changes.
  const themeChoice = s.themeChoice;
  useEffect(() => {
    if (themeChoice !== "auto" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const follow = () => useStore.setState({ theme: mq.matches ? "dark" : "light" });
    mq.addEventListener?.("change", follow);
    return () => mq.removeEventListener?.("change", follow);
  }, [themeChoice]);

  // Leaving the new chat screen: the side panel there is asked for afresh next time.
  useEffect(() => {
    if (screen !== "home" && useStore.getState().homePanel) useStore.setState({ homePanel: false });
  }, [screen]);

  if (status === "choose") {
    return <Connect onReady={() => void s.connectNow()} />;
  }
  // Until the first load is in (your name, chats, preferences, set-up), the starting panel stays:
  // otherwise the window shows a first-run welcome for a moment, then jumps to yours.
  if ((status === "starting" || status === "connected" || status === "lost") && !s.loaded) {
    return (
      <div className="startup">
        <div className="startup-panel">
          <Logo size={34} />
          <p>{(s.where && s.where.mode !== "local") || s.remote ? "Connecting to the server…" : "Starting Ombro…"}</p>
          {(s.link === "slow" || s.link === "down") && <StartupLink />}
        </div>
      </div>
    );
  }
  if (status === "failed" && s.where && (s.where.mode === "ssh" || s.where.mode === "direct")) {
    return (
      <>
        <Connect problem={problem} onReady={() => void s.connectNow()} />
        {s.restarting && <Restarting />}
      </>
    );
  }
  if (status === "failed") {
    return (
      <div className="startup">
        <div>
          <p>Ombro could not start.</p>
          <p>{problem}</p>
        </div>
      </div>
    );
  }

  const conversation = current ? conversations[current] ?? null : null;
  // The side panel is about a chat: on the pages (Jobs, Approvals, Scheduled, Settings, a handover)
  // it and its button are hidden.
  const chatScreen = screen === "home" || screen === "chat";
  // On the new chat screen it stays hidden, to keep that screen clear, unless asked for there.
  const showInspector = inspector && (screen === "chat" || (screen === "home" && s.homePanel));
  const inChat = screen === "chat" && conversation;
  const PAGE_TITLES: Record<string, string> = {
    jobs: "Jobs", approvals: "Approvals", scheduled: "Scheduled work", settings: "Settings", report: "Handover", brief: "Job details",
  };
  const title =
    screen === "chat"
      ? (current && titles[current]) || (conversation?.kind === "setup" ? "Setting up Ombro" : "New chat")
      : screen === "settings"
        ? settingsTitle(s.settingsPage)
        : PAGE_TITLES[screen] ?? "";
  const pages: Record<string, ReactElement> = {
    jobs: <Jobs />, approvals: <Approvals />, scheduled: <Scheduled />, report: <ReportPage />, brief: <BriefPage />, settings: <Settings />,
  };

  return (
    <div
      className={`window ${isMac ? "mac" : "linux"}`}
      style={
        {
          "--sidebar-w": `${s.sizes.sidebar}px`,
          "--panel-w": panelWidth(s.sizes.panel, sidebar ? s.sizes.sidebar : 0),
        } as CSSProperties
      }
    >
      <div className="shell">
        <div className="upper">
          <Halftone />
          {sidebar && <Sidebar cog={!chatScreen} />}
          <main className="main">
            <div className={`main-top ${sidebar ? "" : "wide"}`} data-tauri-drag-region>
              {!sidebar && (
                <button className="icon-button left" aria-label="Show the sidebar" onClick={s.toggleSidebar}>
                  <PanelLeft size={22} />
                </button>
              )}
              <div className="column" data-tauri-drag-region>
                <div className="title" data-tauri-drag-region>
                  {title}
                </div>
              </div>
              {chatScreen && !showInspector && (
                <button className="icon-button right" aria-label="Show the side panel" onClick={s.toggleInspector}>
                  <PanelRight size={22} />
                </button>
              )}
            </div>
            <Toasts />
            {screen === "home" && <Home />}
            {inChat && <Conversation conversation={conversation} />}
            {!inChat && screen !== "home" && (pages[screen] ?? <Placeholder screen={screen} args={s.screenArgs} />)}
            {screen === "home" && <HomeGreeting />}
          </main>
        </div>
        {chatScreen && (
          <div className="foot-bar">
            {sidebar && (
              <div className="foot-left">
                <SettingsCog />
              </div>
            )}
            <div className="foot-right">
              <Composer conversation={inChat || (screen === "home" && s.welcome) ? conversation : null} />
            </div>
          </div>
        )}
      </div>
      {showInspector && <Inspector />}
      <LiveView />
      {s.restarting && <Restarting />}
    </div>
  );
}

/** On the starting panel, when the link was lost while starting: that it's still trying, then (down)
 * what to check, with the same buttons as the notice the window shows once started. */
function StartupLink() {
  const { link, remote, where, tryNow, connectionSettings, connectNow } = useStore();
  const { text } = linkNotice(link, remote, where?.host ?? where?.address ?? "");
  return (
    <div className="startup-link">
      <p>{text}</p>
      {link === "down" && (
        <div className="startup-actions">
          <button className="secondary" onClick={tryNow}>
            Try now
          </button>
          {remote && where && (
            <button className="secondary" onClick={connectionSettings}>
              Connection settings
            </button>
          )}
          {!remote && inTauri && (
            <button className="secondary" onClick={() => void connectNow()}>
              Restart Ombro
            </button>
          )}
        </div>
      )}
    </div>
  );
}
