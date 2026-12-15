// Settings › Memory: what Ombro remembers, each crew's notes line by line. A line you change becomes
// yours, so a job never rewrites it.

import { useState } from "react";
import type { MemoryLine, MemoryView } from "../../api/types";
import { useStore } from "../../store/store";
import { Problem, Saved, useAction, useView } from "./common";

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

export function Memory() {
  const view = useView<MemoryView>("/memory");
  const { run, problem, busy } = useAction();
  const showSettings = useStore((s) => s.showSettings);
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
    <>
      <h1 className="page-title">What Ombro remembers</h1>
      <p className="lede">
        Things Ombro has picked up along the way, kept for each crew. Change or remove anything that's out of date. A
        line you change becomes yours, and jobs won't rewrite it. Dates Ombro has heard are coming up are in{" "}
        <button className="link-button" onClick={() => showSettings("watching")}>
          Watching
        </button>
        .
      </p>
      <section className="settings-section">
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
    </>
  );
}

