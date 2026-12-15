// Settings › Chat apps: talk to Ombro from Telegram. Make a bot with BotFather, paste its token,
// send the pairing code to the bot, then choose what it sends. The bot runs in whichever Ombro owns
// the home: this app while it's open, or the server, always (Remote).

import { useEffect, useState } from "react";
import { useStore } from "../../store/store";
import { Field, Problem, useAction, useView } from "./common";

type Tell = { approvals: boolean; jobs: boolean; scheduled: boolean; needs_you: boolean; alerts?: boolean };
type Telegram = {
  set: boolean;
  bot: string;
  running: boolean;
  problem: string;
  paired: boolean;
  username: string;
  name: string;
  code: string;
  content: "full" | "notify";
  tell: Tell;
  approve: "on" | "off" | "some";
  keep_in_app: string[];
  server: boolean;
};
type Channels = { telegram: Telegram };

const KINDS: [string, string][] = [
  ["external", "Sending or publishing outside Ombro (emails, posts)"],
  ["internal", "Changes inside your tools"],
  ["skills", "Skills"],
  ["files", "Files placed in your folders"],
  ["forms", "Forms on websites"],
];

const TELL: [keyof Tell, string][] = [
  ["approvals", "Something waits for my approval"],
  ["jobs", "A job I started ends"],
  ["scheduled", "A scheduled job ends"],
  ["needs_you", "A job needs me at the computer"],
  ["alerts", "Something in my Inbox can't wait"],
];

export function ChatApps() {
  const view = useView<Channels>("/channels");
  const { run, problem, busy } = useAction();
  const remote = useStore((s) => s.remote);
  const [token, setToken] = useState("");
  const [removing, setRemoving] = useState(false);
  const t = view.data?.telegram;
  const { reload } = view;
  // Pairing, your name and the bot's state change from the phone: look again while the page is open.
  useEffect(() => {
    const timer = setInterval(() => void reload(), 4000);
    return () => clearInterval(timer);
  }, [reload]);

  async function act(fn: Parameters<typeof run<Channels>>[0]) {
    const next = await run(fn);
    if (next) view.set(next);
    return next;
  }

  return (
    <>
      <h1 className="page-title">Chat apps</h1>
      <p className="lede">
        Talk to Ombro from Telegram on your phone: chat, check on jobs and hear when something needs you.
        {remote || t?.server
          ? " It runs on your server, so it works with this computer shut."
          : " It works while Ombro is open on this computer, in the menu bar too."}
      </p>
      <Problem text={view.problem} />
      {t && !t.set && (
        <div className="inline-form">
          <h3>Set up Telegram</h3>
          <ol className="steps">
            <li>
              In Telegram, open a chat with <b>@BotFather</b> and send <code>/newbot</code>.
            </li>
            <li>Give your bot a name, and a username ending in “bot”.</li>
            <li>BotFather replies with a token. Paste it here.</li>
          </ol>
          <Field label="Bot token" hint="It's kept with Ombro's other keys, on this Ombro only.">
            <input
              className="text-input"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={token}
              placeholder="123456789:AAE…"
              onChange={(e) => setToken(e.target.value)}
            />
          </Field>
          <div className="form-actions">
            <button
              className="primary"
              disabled={busy || !token.trim()}
              onClick={async () => {
                if (await act((api) => api.put<Channels>("/channels/telegram", { token: token.trim() }))) setToken("");
              }}
            >
              Connect
            </button>
          </div>
        </div>
      )}
      {t?.set && (
        <section className="settings-section">
          <h2>Telegram</h2>
          <p>
            Your bot: <b>@{t.bot}</b>{" "}
            {t.running ? <span className="muted">· running</span> : <span className="problem-inline">· not running</span>}
          </p>
          {!t.running && (
            <p className="problem" role="alert">
              {t.problem || "The bot isn't running."}{" "}
              <button className="text-button strong" onClick={() => void act((api) => api.post<Channels>("/channels/telegram/restart"))}>
                Try again
              </button>
            </p>
          )}
          {t.paired ? (
            <p>
              Connected as <b>{t.username ? `@${t.username}` : t.name || "you"}</b>.{" "}
              <button className="text-button strong" onClick={() => void act((api) => api.post<Channels>("/channels/telegram/unpair"))}>
                Unpair
              </button>
            </p>
          ) : (
            <div className="pairing">
              <p>
                Open your bot in Telegram (<b>@{t.bot}</b>) and send it this message:
              </p>
              <p className="code-line">
                <code>/pair {t.code || "…"}</code>
              </p>
              <p className="muted">
                The code works once, for an hour. Only you can use the bot once it's paired: it ignores everyone else.{" "}
                <button className="text-button" onClick={() => void act((api) => api.post<Channels>("/channels/telegram/code"))}>
                  New code
                </button>
              </p>
            </div>
          )}

          <Field
            label="What it sends"
            hint="Telegram messages aren't end-to-end encrypted, so Telegram can read them. With Notify only, the details stay in Ombro. Your chats from the phone are always sent in full."
          >
            <span className="form-row tight">
              <select
                aria-label="What it sends"
                value={t.content}
                onChange={(e) => void act((api) => api.put<Channels>("/channels/telegram/settings", { content: e.target.value }))}
              >
                <option value="full">Full content</option>
                <option value="notify">Notify only</option>
              </select>
            </span>
          </Field>
          <Field
            label="Approvals from the chat"
            hint="Each one comes as a message with Approve and Decline. Approve is only offered when you can see all of it: long text and files are attached. Editing stays in the app."
          >
            <span className="form-row tight">
              <select
                aria-label="Approvals from the chat"
                value={t.approve}
                onChange={(e) => void act((api) => api.put<Channels>("/channels/telegram/settings", { approve: e.target.value }))}
              >
                <option value="on">On</option>
                <option value="some">Not for some kinds</option>
                <option value="off">Off: only tell me something is waiting</option>
              </select>
            </span>
          </Field>
          {t.approve === "some" && (
            <Field label="Approve these only in Ombro">
              <span className="switches">
                {KINDS.map(([key, label]) => (
                  <label className="switch" key={key}>
                    <span>{label}</span>
                    <input
                      type="checkbox"
                      role="switch"
                      checked={t.keep_in_app.includes(key)}
                      onChange={(e) => {
                        const next = e.target.checked ? [...t.keep_in_app, key] : t.keep_in_app.filter((k) => k !== key);
                        void act((api) => api.put<Channels>("/channels/telegram/settings", { keep_in_app: next }));
                      }}
                    />
                  </label>
                ))}
              </span>
            </Field>
          )}
          <Field label="Tell me when">
            <span className="switches">
              {TELL.map(([key, label]) => (
                <label className="switch" key={key}>
                  <span>{label}</span>
                  <input
                    type="checkbox"
                    role="switch"
                    checked={t.tell[key]}
                    onChange={(e) =>
                      void act((api) => api.put<Channels>("/channels/telegram/settings", { tell: { [key]: e.target.checked } }))
                    }
                  />
                </label>
              ))}
            </span>
          </Field>
          <p className="muted">
            From the chat you can talk to Ombro, approve or decline, and send /status, /jobs, /approvals, /scheduled, /stop
            and /new. Settings, keys and crews can only be changed here.
          </p>
          <div className="form-actions">
            {removing ? (
              <span className="confirm" role="group" aria-label="Remove the bot?">
                <span>Remove the bot from Ombro? You can delete it in BotFather too.</span>
                <button
                  className="text-button strong"
                  onClick={async () => {
                    await act((api) => api.del<Channels>("/channels/telegram"));
                    setRemoving(false);
                  }}
                >
                  Yes
                </button>
                <button className="text-button" onClick={() => setRemoving(false)}>
                  No
                </button>
              </span>
            ) : (
              <button className="secondary" onClick={() => setRemoving(true)}>
                Remove the bot
              </button>
            )}
          </div>
        </section>
      )}
      <Problem text={problem} />
    </>
  );
}
