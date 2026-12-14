// Settings (designs 09–16): its own sub-navigation beside the page. /preferences, /crew, /folder,
// /tools, /skills and /models open it at their page. Three groups, a space between each: you and
// the people you work with (You, Your circle); what Ombro works with (Crews, Folders, Tools, Browser
// use, Skills); and, at the foot of the list, what Ombro keeps an eye on, remembers and how it runs
// (Watching, Memory, Chat apps, Setup).

import { BadgeCheck, CircleUserRound, Eye, Folder, Globe, Orbit, RotateCcwClock, Settings2, Smartphone, UserRoundGroup, Wrench } from "lucide-react";
import type { ReactElement } from "react";
import { useStore, type SettingsPage } from "../../store/store";
import { BrowserUse } from "./BrowserUse";
import { ChatApps } from "./ChatApps";
import { Circle } from "./Circle";
import { Crews } from "./Crews";
import { Folders } from "./Folders";
import { Memory } from "./Memory";
import { Setup } from "./Setup";
import { Skills } from "./Skills";
import { Tools } from "./Tools";
import { Watching } from "./Watching";
import { You } from "./You";

const PAGES: [SettingsPage, string, ReactElement][] = [
  ["you", "You", <CircleUserRound key="y" size={22} />],
  ["circle", "Your circle", <Orbit key="o" size={22} />],
  ["crews", "Crews", <UserRoundGroup key="c" size={22} />],
  ["folders", "Folders", <Folder key="f" size={22} />],
  ["tools", "Tools", <Wrench key="t" size={22} />],
  ["browser", "Browser use", <Globe key="b" size={22} />],
  ["skills", "Skills", <BadgeCheck key="s" size={22} />],
  ["watching", "Watching", <Eye key="w" size={22} />],
  ["memory", "Memory", <RotateCcwClock key="r" size={22} />],
  ["chat-apps", "Chat apps", <Smartphone key="m" size={22} />],
  ["setup", "Setup", <Settings2 key="u" size={22} />],
];

/** The title bar's words on a settings page: the page's own name. */
export function settingsTitle(page: SettingsPage): string {
  return PAGES.find(([id]) => id === page)?.[1] ?? "Settings";
}

/** The pages that start a group, after a space. */
const GROUP_STARTS = new Set<SettingsPage>(["crews", "watching"]);

export function Settings() {
  const { settingsPage, showSettings } = useStore();
  const page: Record<SettingsPage, ReactElement> = {
    you: <You />,
    circle: <Circle />,
    crews: <Crews />,
    folders: <Folders />,
    tools: <Tools />,
    skills: <Skills />,
    memory: <Memory />,
    watching: <Watching />,
    setup: <Setup />,
    "chat-apps": <ChatApps />,
    browser: <BrowserUse />,
  };
  return (
    <div className="page">
      <div className="settings-screen">
        <nav className="settings-nav" aria-label="Settings">
          {PAGES.map(([id, label, icon]) => (
            <button
              key={id}
              className={GROUP_STARTS.has(id) ? "settings-link apart" : "settings-link"}
              aria-current={settingsPage === id ? "page" : undefined}
              onClick={() => showSettings(id)}
            >
              {icon} {label}
            </button>
          ))}
        </nav>
        <div className="settings-page" key={settingsPage}>
          {page[settingsPage]}
        </div>
      </div>
    </div>
  );
}
