// Settings › You: what Ombro should call you, a few words about you, and what you have on. All of it
// is optional: Ombro works without it, just knowing less about you. What you have on is never called
// "projects" here: the heading asks what's on your plate, and each one goes by its name. What Ombro
// remembers has a page of its own (Memory.tsx).

import { useState } from "react";
import type { Preferences, ProjectList, ProjectRow } from "../../api/types";
import { useStore } from "../../store/store";
import { Field, Problem, Saved, useAction, useView } from "./common";

function AboutYou() {
  const { run, problem, busy } = useAction();
  const prefs = useView<Preferences>("/preferences");
  const [name, setName] = useState<string | null>(null);
  const [about, setAbout] = useState<string | null>(null);
  const [saved, setSaved] = useState(0);
  const p = prefs.data;
  if (!p) return <Problem text={prefs.problem} />;
  const nameNow = name ?? p.name;
  const aboutNow = about ?? p.instructions;
  return (
    <section className="settings-section">
      <Field label="What should Ombro call you?">
        <input className="text-input short" value={nameNow} onChange={(e) => setName(e.target.value)} maxLength={60} />
      </Field>
      <Field label="About you" hint="A few words about you, what you do and how you like to work.">
        <textarea
          aria-label="About you"
          className="text-area"
          rows={8}
          value={aboutNow}
          onChange={(e) => setAbout(e.target.value)}
        />
      </Field>
      <div className="form-actions">
        <button
          className="primary"
          disabled={busy || (nameNow === p.name && aboutNow === p.instructions)}
          onClick={async () => {
            const next = await run((api) => api.put<Preferences>("/preferences", { name: nameNow, instructions: aboutNow }));
            if (next) {
              prefs.set(next);
              setName(null);
              setAbout(null);
              setSaved(Date.now());
              void useStore.getState().refresh(); // the greeting uses the name
            }
          }}
        >
          Save
        </button>
        <Saved when={saved} />
      </div>
      <Problem text={problem} />
    </section>
  );
}

const BLANK: ProjectRow = { id: "", name: "", about: "", paused: false };

type Loaded<T> = ReturnType<typeof useView<T>>;

function Plate({ list }: { list: Loaded<ProjectList> }) {
  const { run, problem, busy } = useAction();
  const [draft, setDraft] = useState<ProjectRow[] | null>(null);
  const [saved, setSaved] = useState(0);
  if (!list.data) return <Problem text={list.problem} />;
  const kept = list.data.projects;
  // There's always one ready to type in when there are none.
  const rows = draft ?? (kept.length ? kept : [BLANK]);
  const changed = draft !== null && JSON.stringify(draft) !== JSON.stringify(kept.length ? kept : [BLANK]);
  const edit = (i: number, change: Partial<ProjectRow>) => setDraft(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
  const remove = (i: number) => {
    const left = rows.filter((_, j) => j !== i);
    setDraft(left.length ? left : [BLANK]);
  };
  return (
    <section className="settings-section">
      <h2>What's on your plate?</h2>
      <p className="field-hint plate-hint">
        The things you're working on, at work or at home. Ombro keeps each one in mind and uses the one you're
        talking about. Pause one to set it aside for now without forgetting it.
      </p>
      <ol className="plate">
        {rows.map((r, i) => (
          <li key={r.id || `new-${i}`} className={r.paused ? "plate-item paused" : "plate-item"}>
            <div className="plate-head">
              <input
                aria-label="Name"
                className="text-input short"
                placeholder="Name"
                value={r.name}
                maxLength={60}
                onChange={(e) => edit(i, { name: e.target.value })}
              />
              {r.paused && <span className="plate-paused">Paused</span>}
            </div>
            <textarea
              aria-label="About it"
              className="text-area plate-about"
              rows={3}
              placeholder="A sentence or two about it, and any way you want to work on it."
              value={r.about}
              onChange={(e) => edit(i, { about: e.target.value })}
            />
            {(r.name || r.about || rows.length > 1) && (
              <div className="plate-actions">
                <button className="secondary small" onClick={() => edit(i, { paused: !r.paused })}>
                  {r.paused ? "Pick up again" : "Pause"}
                </button>
                <button className="text-button strong" onClick={() => remove(i)}>
                  Remove
                </button>
              </div>
            )}
          </li>
        ))}
      </ol>
      <button className="secondary small plate-add" onClick={() => setDraft([...rows, BLANK])}>
        Add another
      </button>
      <div className="form-actions">
        <button
          className="primary"
          disabled={busy || !changed}
          onClick={async () => {
            const next = await run((api) => api.put<ProjectList>("/projects", { projects: rows }));
            if (next) {
              list.set(next);
              setDraft(null);
              setSaved(Date.now());
            }
          }}
        >
          Save
        </button>
        {changed && (
          <button className="secondary" disabled={busy} onClick={() => setDraft(null)}>
            Cancel
          </button>
        )}
        <Saved when={saved} />
      </div>
      <Problem text={problem} />
    </section>
  );
}

export function You() {
  const list = useView<ProjectList>("/projects");
  return (
    <>
      <h1 className="page-title">You and what you have on</h1>
      <p className="lede">Tell Ombro about yourself and what you're working on, so it can help you as well as it can.</p>
      <AboutYou />
      <Plate list={list} />
    </>
  );
}
