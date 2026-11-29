// Settings › Your circle: the people your Ombro keeps up to date, and who keep you up to date,
// through folders you both sync. Your Ombro (name and fingerprint), a note to send people so they get
// Ombro too, People in your circle (what each cares about, Mute), Shared folders for updates
// (members to accept, Leave, ignored files, and adding one), and What arrived (Forget). Updates are ambient: a
// signed one from someone you accepted is simply kept, with no notice; the only yes is accepting
// someone. Nothing here sends: an update goes from chat, where you say yes.

import { Copy } from "lucide-react";
import { useEffect, useState } from "react";
import { inTauri } from "../../api/serve";
import type { CircleFolder, CirclePerson, CircleUpdate } from "../../api/types";
import { sentWhen } from "../../store/circle";
import { openLink } from "../../platform";
import { useStore } from "../../store/store";
import { Field, Item, Problem, shortPath, useAction, useView } from "./common";

const STATE: Record<string, string> = {
  waiting: "Waiting for you",
  accepted: "Accepted",
  ignored: "Ignored",
  muted: "Muted",
};

const DOCS = "https://ombro.app/docs/features/ombro-to-ombro/";

const INVITE =
  "I've been using Ombro, an AI assistant that runs on your own computer. If you use it too, our Ombros can " +
  "keep each other up to date. It's free: https://ombro.app";

async function pickFolder(): Promise<string | null> {
  const { open } = await import("@tauri-apps/plugin-dialog");
  const picked = await open({ directory: true, multiple: false, title: "Add a folder to your circle" });
  return typeof picked === "string" ? picked : null;
}

function TellOthers() {
  const [copied, setCopied] = useState(false);
  return (
    <div className="circle-invite">
      <p>The people you'd like in your circle need Ombro too. Copy a short note to send them.</p>
      <button
        className="text-button"
        onClick={async () => {
          await navigator.clipboard?.writeText(INVITE);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        }}
      >
        <Copy size={16} /> {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

function Person({ p, onChange }: { p: CirclePerson; onChange: () => Promise<void> }) {
  const { run, problem, busy } = useAction();
  const [about, setAbout] = useState<string | null>(null);
  const folder = p.folders[0];
  const setState = (state: string) =>
    run((api) => api.put(`/circle/folders/${encodeURIComponent(folder)}/members/${encodeURIComponent(p.id)}`, { state }));
  return (
    <div className="row-block">
      <Item
        name={p.name}
        title={`Fingerprint: ${p.fingerprint}`}
        details={[
          `On ${p.folders.join(", ")}`,
          p.state === "accepted" ? null : STATE[p.state] ?? p.state,
          <span className="muted">{p.fingerprint}</span>,
        ]}
        actions={
          p.state === "muted" ? (
            <button className="text-button strong" disabled={busy} onClick={async () => (await setState("unmute")) && onChange()}>
              Unmute
            </button>
          ) : p.state === "accepted" ? (
            <button className="text-button strong" disabled={busy} onClick={async () => (await setState("mute")) && onChange()}>
              Mute
            </button>
          ) : null
        }
      />
      {(p.state === "accepted" || p.state === "muted") && (
        <div className="circle-about">
          <input
            className="text-input"
            aria-label={`What ${p.name} cares about`}
            placeholder={`What does ${p.name.split(" ")[0]} care about? (Ombro offers an update only when it matters to them)`}
            value={about ?? p.about}
            maxLength={200}
            onChange={(e) => setAbout(e.target.value)}
          />
          {about !== null && about !== p.about && (
            <button
              className="text-button strong"
              disabled={busy}
              onClick={async () => {
                if (await run((api) => api.put(`/circle/people/${encodeURIComponent(p.id)}`, { about }))) {
                  setAbout(null);
                  await onChange();
                }
              }}
            >
              Save
            </button>
          )}
        </div>
      )}
      <Problem text={problem} />
    </div>
  );
}

function FolderBlock({ f, onChange }: { f: CircleFolder; onChange: () => Promise<void> }) {
  const { run, problem, busy } = useAction();
  const [leaving, setLeaving] = useState(false);
  const state = (member: string, s: string) =>
    run((api) => api.put(`/circle/folders/${encodeURIComponent(f.name)}/members/${encodeURIComponent(member)}`, { state: s }));
  const refused = Object.entries(f.refused);
  return (
    <div className="row-block">
      <Item
        name={f.name}
        title={f.path}
        details={[shortPath(f.path), f.reachable ? null : <span className="problem-inline">Can't be reached just now</span>]}
        actions={
          leaving ? (
            <span className="confirm" role="group" aria-label={`Leave ${f.name}?`}>
              <span>Leave it? What already arrived stays.</span>
              <button
                className="text-button strong"
                disabled={busy}
                onClick={async () => {
                  if (await run((api) => api.del(`/circle/folders/${encodeURIComponent(f.name)}`))) await onChange();
                  setLeaving(false);
                }}
              >
                Yes
              </button>
              <button className="text-button" onClick={() => setLeaving(false)}>
                No
              </button>
            </span>
          ) : (
            <button className="text-button strong" onClick={() => setLeaving(true)}>
              Leave
            </button>
          )
        }
      />
      <ul className="circle-members">
        {f.members.length === 0 && <li className="muted">Nobody else yet. Once they add this folder in their Ombro, they show here.</li>}
        {f.members.map((m) => (
          <li key={m.id}>
            <span>
              {m.name} <span className="muted">· {m.fingerprint}</span>
            </span>
            {m.key_changed ? (
              <span className="problem-inline">
                Their key changed. Check with {m.name.split(" ")[0]} before you accept them again.{" "}
                <button className="text-button strong" disabled={busy} onClick={async () => (await state(m.id, "accept")) && onChange()}>
                  Accept the new key
                </button>
              </span>
            ) : m.state === "waiting" ? (
              <span className="row-actions">
                <span className="muted">{m.name.split(" ")[0]}'s Ombro joined.</span>
                <button className="text-button strong" disabled={busy} onClick={async () => (await state(m.id, "accept")) && onChange()}>
                  Accept
                </button>
                <button className="text-button" disabled={busy} onClick={async () => (await state(m.id, "ignore")) && onChange()}>
                  Ignore
                </button>
              </span>
            ) : (
              <span className="muted">{STATE[m.state] ?? m.state}</span>
            )}
          </li>
        ))}
      </ul>
      {refused.length > 0 && (
        <p className="muted circle-refused">
          {refused.map(([why, n]) => `${n} ${n === 1 ? "file" : "files"} in ${f.name} ${n === 1 ? "was" : "were"} ignored: ${why}.`).join(" ")}
        </p>
      )}
      <Problem text={problem} />
    </div>
  );
}

/** A folder's name as typed ("Anne", "Launch team"), as the short name the circle keeps: lower case,
 * with - between words, as `ombro circle` commands use it. "" leaves serve to name it after the folder. */
export function folderSlug(typed: string): string {
  return typed
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/^[-_]+|-+$/g, "")
    .slice(0, 31)
    .replace(/-+$/, "");
}

function AddFolder({ needName, onAdded }: { needName: boolean; onAdded: () => Promise<void> }) {
  const { run, problem, busy } = useAction();
  const remote = useStore((s) => s.remote);
  const picker = inTauri && !remote;
  const [path, setPath] = useState<string | null>(null);
  const [name, setName] = useState("");
  const slug = folderSlug(name);
  const [yours, setYours] = useState("");
  async function start() {
    if (!picker) return setPath("");
    const picked = await pickFolder();
    if (picked) setPath(picked);
  }
  return (
    <>
      {path === null ? (
        <div className="form-actions">
          <button className="primary" onClick={() => void start()}>
            Add a shared folder for updates
          </button>
        </div>
      ) : (
        <div className="inline-form">
          {picker ? (
            <div className="chosen-path">
              <p>{shortPath(path)}</p>
              <button className="text-button" onClick={() => void start()}>
                Choose another
              </button>
            </div>
          ) : (
            <Field label="Folder" hint={remote ? "The folder's full path on the server." : "The full path, such as /Users/you/Dropbox/Marketing."}>
              <input className="text-input" value={path} onChange={(e) => setPath(e.target.value)} />
            </Field>
          )}
          <Field
            label="Name"
            hint={
              slug && slug !== name.trim()
                ? `For a person, such as Bob, or a group, such as Marketing. Commands call it ${slug}.`
                : "For a person, such as Bob, or a group, such as Marketing. Left empty, it's named after the folder."
            }
          >
            <input className="text-input short" value={name} onChange={(e) => setName(e.target.value)} maxLength={31} />
          </Field>
          {needName && (
            <Field label="Your name" hint="So the people in your circle know who this is.">
              <input className="text-input short" value={yours} onChange={(e) => setYours(e.target.value)} maxLength={60} />
            </Field>
          )}
          <div className="form-actions">
            <button
              className="primary"
              disabled={busy || !path.trim() || (needName && !yours.trim())}
              onClick={async () => {
                const done = await run((api) =>
                  api.post("/circle/folders", { path: path.trim(), name: slug, ...(needName ? { your_name: yours.trim() } : {}) }),
                );
                if (done) {
                  setPath(null);
                  setName("");
                  await onAdded();
                }
              }}
            >
              Add it
            </button>
            <button className="secondary" onClick={() => setPath(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      <Problem text={problem} />
    </>
  );
}

function Arrived({ version, onChange }: { version: number; onChange: () => Promise<void> }) {
  const updates = useView<CircleUpdate[]>("/circle/updates");
  const { run } = useAction();
  const reload = updates.reload;
  useEffect(() => {
    void reload();
  }, [version, reload]);
  const list = updates.data ?? [];
  if (list.length === 0) return null;
  return (
    <section className="settings-section">
      <h2>What arrived</h2>
      <div className="rows">
        {list.map((u) => (
          <div className="row-block" key={u.id}>
            <Item
              name={`${u.name}, ${sentWhen(u.sent)}`}
              details={[u.muted ? "Muted" : null]}
              actions={
                <button
                  className="text-button"
                  onClick={async () => {
                    if (await run((api) => api.del(`/circle/updates/${encodeURIComponent(u.id)}`))) {
                      await updates.reload();
                      await onChange();
                    }
                  }}
                >
                  Forget
                </button>
              }
            />
            <p className="circle-text">{u.text}</p>
          </div>
        ))}
      </div>
    </section>
  );
}

export function Circle() {
  const circle = useStore((s) => s.circle);
  const circleProblem = useStore((s) => s.circleProblem);
  const name = useStore((s) => s.prefs?.name ?? "");
  const [version, setVersion] = useState(0);
  const reload = async () => {
    await useStore.getState().loadCircle();
    setVersion((v) => v + 1);
  };
  useEffect(() => {
    void useStore.getState().loadCircle();
  }, []);
  if (!circle) {
    return circleProblem ? (
      <>
        <h1 className="page-title">Your circle</h1>
        <Problem text={circleProblem} />
      </>
    ) : (
      <p className="muted">Loading…</p>
    );
  }
  const me = circle.me;
  return (
    <>
      <h1 className="page-title">Your circle</h1>
      <p className="lede">
        The people your Ombro keeps up to date, and who keep you up to date, through folders you both sync. Updates
        arrive quietly, and Ombro mentions them when they matter. It sends one only when you say yes in a chat.
      </p>
      {me.fingerprint && (
        <section className="settings-section">
          <h2>Your Ombro</h2>
          <p>
            {me.name || name || "No name yet"} · fingerprint <b>{me.fingerprint}</b>
          </p>
          <p className="field-hint">Read your fingerprint to the others so they can check the update came from you.</p>
        </section>
      )}
      <TellOthers />
      {circle.people.length > 0 && (
        <section className="settings-section">
          <h2>People in your circle</h2>
          <div className="rows spaced">
            {circle.people.map((p) => (
              <Person key={p.id} p={p} onChange={reload} />
            ))}
          </div>
        </section>
      )}
      <section className="settings-section">
        <h2>Shared folders for updates</h2>
        <p className="lede circle-hint">
          Folders live on services like Google Drive and Dropbox, where each Ombro in your circle leaves its updates. Make a
          folder, share it with the people you want to keep in the loop, then add it here. Everyone on a folder sees
          what's sent to it, and an update can't be recalled.{" "}
          <a href="#" onClick={(e) => { e.preventDefault(); void openLink(DOCS); }}>How it works</a>
        </p>
        {circle.folders.length > 0 && (
          <div className="rows spaced">
            {circle.folders.map((f) => (
              <FolderBlock key={f.name} f={f} onChange={reload} />
            ))}
          </div>
        )}
        <AddFolder needName={!(me.name || name)} onAdded={reload} />
      </section>
      <Arrived version={version} onChange={reload} />
    </>
  );
}
