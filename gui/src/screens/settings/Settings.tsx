// Settings (designs 09–16): its own sub-navigation beside the page. /preferences, /crew, /folder,
// /tools, /skills and /models open it at their page. Setup sits apart at the foot of the list:
// the others are for day-to-day use, Setup is how Ombro runs.

import { BadgeCheck, CircleUserRound, Folder, Settings2, UserRoundGroup, Wrench } from "lucide-react";
import type { ReactElement } from "react";
import { useStore, type SettingsPage } from "../../store/store";
import { Crews } from "./Crews";
import { Folders } from "./Folders";
import { Setup } from "./Setup";
import { Skills } from "./Skills";
import { Tools } from "./Tools";
import { You } from "./You";

const PAGES: [SettingsPage, string, ReactElement][] = [
  ["you", "You", <CircleUserRound key="y" size={22} />],
  ["crews", "Crews", <UserRoundGroup key="c" size={22} />],
  ["folders", "Folders", <Folder key="f" size={22} />],
  ["tools", "Tools", <Wrench key="t" size={22} />],
  ["skills", "Skills", <BadgeCheck key="s" size={22} />],
  ["setup", "Setup", <Settings2 key="u" size={22} />],
];

export function Settings() {
  const { settingsPage, showSettings } = useStore();
  const page: Record<SettingsPage, ReactElement> = {
    you: <You />,
    crews: <Crews />,
    folders: <Folders />,
    tools: <Tools />,
    skills: <Skills />,
    setup: <Setup />,
  };
  return (
    <div className="page">
      <div className="settings-screen">
        <nav className="settings-nav" aria-label="Settings">
          {PAGES.map(([id, label, icon]) => (
            <button
              key={id}
              className={id === "setup" ? "settings-link apart" : "settings-link"}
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
