// Settings › You: what Ombro should call you, a few words about you, what you have on, and what
// Ombro remembers. All of it is optional: Ombro works without it, just knowing less about you. What
// you have on is never called "projects" here: the heading asks what's on your plate, and each one
// goes by its name. What Ombro remembers is each crew's notes, line by line: a line you change
// becomes yours, so a job never rewrites it.

import { useState } from "react";
import type { MemoryLine, MemoryView, Preferences, ProjectList, ProjectRow } from "../../api/types";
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

/** "2026-11-11" → "11 Nov". */
function shortDate(day: string): string {
  const d = new Date(`${day}T12:00:00`);
  return Number.isNaN(d.getTime()) ? day : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

function whose(line: MemoryLine): string {
  if (!line.key) return "New";
  if (line.source === "jobs") return "Learnt from a job";
  return line.date ? `You, ${shortDate(line.date)}` : "You";
}

function Remembered({ view }: { view: Loaded<MemoryView> }) {
  const { run, problem, busy } = useAction();
  const [draft, setDraft] = useState<Record<string, MemoryLine[]>>({});
  const [saved, setSaved] = useState(0);
  if (!view.data) return <Problem text={view.problem} />;
  const crews = view.data.crews;
  const linesOf = (crew: string) => draft[crew] ?? crews.find((c) => c.crew === crew)?.lines ?? [];
  const setLines = (crew: string, lines: MemoryLine[]) => setDraft({ ...draft, [crew]: lines });
  const changed = crews.filter(
    (c) => draft[c.crew] && JSON.stringify(draft[c.crew]) !== JSON.stringify(c.lines),
  );
  return (
    <section className="settings-section">
      <h2>What Ombro remembers</h2>
      <p className="field-hint plate-hint">
        Things Ombro has picked up along the way, kept for each crew. Change or remove anything that's out of date. A
        line you change becomes yours, and jobs won't rewrite it.
      </p>
      {crews.map((c) => {
        const lines = linesOf(c.crew);
        return (
          <div key={c.crew} className="memory-crew">
            <h3>{c.title}</h3>
            {lines.length === 0 && <p className="field-hint">Nothing yet.</p>}
            <ul className="memory-lines">
              {lines.map((ln, i) => (
                <li key={ln.key || `new-${i}`}>
                  <textarea
                    aria-label={`Something ${c.title} remembers`}
                    className="text-area memory-line"
                    rows={Math.max(1, Math.ceil(ln.text.length / 90))}
                    value={ln.text}
                    onChange={(e) =>
                      setLines(c.crew, lines.map((l, j) => (j === i ? { ...l, text: e.target.value } : l)))
                    }
                  />
                  <span className="memory-meta">
                    <span className="memory-source">{whose(ln)}</span>
                    <button
                      className="text-button strong"
                      onClick={() => setLines(c.crew, lines.filter((_, j) => j !== i))}
                    >
                      Remove
                    </button>
                  </span>
                </li>
              ))}
            </ul>
            <button
              className="secondary small"
              onClick={() => setLines(c.crew, [...lines, { key: "", source: "you", text: "", date: "" }])}
            >
              Add a line
            </button>
          </div>
        );
      })}
      <div className="form-actions">
        <button
          className="primary"
          disabled={busy || changed.length === 0}
          onClick={async () => {
            let last: MemoryView | null = null;
            const left = { ...draft };
            for (const c of changed) {
              const next = await run((api) =>
                api.put<MemoryView>(`/memory/${encodeURIComponent(c.crew)}`, {
                  lines: draft[c.crew],
                  seen: c.lines.map((l) => l.key),
                }),
              );
              if (!next) break; // the problem shows; what wasn't saved stays as typed
              last = next;
              delete left[c.crew];
            }
            setDraft(left);
            if (last) {
              view.set(last);
              setSaved(Date.now());
            }
          }}
        >
          Save
        </button>
        {changed.length > 0 && (
          <button className="secondary" disabled={busy} onClick={() => setDraft({})}>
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
  const memory = useView<MemoryView>("/memory");
  // A server older than the app has neither: say so once, not under each.
  const behind = !list.data && !memory.data && list.problem && list.problem === memory.problem;
  return (
    <>
      <h1 className="page-title">You and what you have on</h1>
      <p className="lede">Tell Ombro about yourself and what you're working on, so it can help you as well as it can.</p>
      <AboutYou />
      {behind ? (
        <Problem text={list.problem} />
      ) : (
        <>
          <Plate list={list} />
          <Remembered view={memory} />
        </>
      )}
    </>
  );
}
