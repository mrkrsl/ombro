// What the Settings pages share: calling serve with the problem shown on the page (pages have no
// composer to show it under), deleting in two steps (what stops it, what to know, then yes), a
// labelled field, and the info bubble that keeps a setting's longer help out of the way.

import { Info as InfoIcon } from "lucide-react";
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { unreachable, type Client } from "../../api/serve";
import { problemText, useStore } from "../../store/store";
import { behind } from "../../where";

export type Check = { blocked: string | null; warnings: string[] };

/** Run calls to serve; a failure becomes `problem`, in serve's own words. */
export function useAction() {
  const api = useStore((s) => s.api);
  const fail = useStore((s) => s.fail);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const run = useCallback(
    async <T,>(fn: (api: Client) => Promise<T>): Promise<T | undefined> => {
      if (!api) return undefined;
      setProblem("");
      setBusy(true);
      try {
        return await fn(api);
      } catch (e) {
        // No answer at all: a calm notice, not a problem on the page.
        if (unreachable(e)) fail(e);
        else setProblem(problemText(e));
        return undefined;
      } finally {
        setBusy(false);
      }
    },
    [api, fail],
  );
  return { run, problem, setProblem, busy, api };
}

/** Load a view when the page opens, again on `reload()`, and again when the link to serve comes
 * back. While serve can't be reached, the page keeps what it showed: the window says it's reconnecting. */
export function useView<T>(path: string): { data: T | null; reload: () => Promise<void>; set: (d: T) => void; problem: string } {
  const api = useStore((s) => s.api);
  const reloads = useStore((s) => s.reloads);
  const fail = useStore((s) => s.fail);
  const [data, setData] = useState<T | null>(null);
  const [problem, setProblem] = useState("");
  const reload = useCallback(async () => {
    if (!api) return;
    try {
      setData(await api.get<T>(path));
      setProblem("");
    } catch (e) {
      if (unreachable(e)) fail(e, true);
      else setProblem(problemText(e));
    }
  }, [api, path, fail]);
  useEffect(() => {
    void reload();
  }, [reload, reloads]);
  return { data, reload, set: setData, problem };
}

/** Which row is being deleted, and what its check said. */
export function useRemoval() {
  const [target, setTarget] = useState<string | null>(null);
  const [check, setCheck] = useState<Check | null>(null);
  const [problem, setProblem] = useState("");
  async function ask(key: string, fn: () => Promise<Check>) {
    setTarget(key);
    setCheck(null);
    setProblem("");
    try {
      setCheck(await fn());
    } catch (e) {
      if (unreachable(e)) {
        useStore.getState().fail(e);
        setTarget(null);
      } else setProblem(problemText(e));
    }
  }
  function cancel() {
    setTarget(null);
    setCheck(null);
    setProblem("");
  }
  return { target, check, problem, ask, cancel, setProblem };
}

/** Under a row being deleted: why it can't be, or what to know and Yes/Cancel. */
export function RemovePanel({ removal, what, onConfirm }: {
  removal: ReturnType<typeof useRemoval>;
  what: string;
  onConfirm: () => Promise<boolean | void>;
}) {
  const { check, problem } = removal;
  if (problem) {
    return (
      <div className="remove-ask" role="alert">
        <p className="problem">{problem}</p>
        <button className="text-button strong" onClick={removal.cancel}>OK</button>
      </div>
    );
  }
  if (!check) return <div className="remove-ask muted">Checking…</div>;
  if (check.blocked) {
    return (
      <div className="remove-ask" role="alert">
        <p className="problem">{check.blocked}</p>
        <button className="text-button strong" onClick={removal.cancel}>OK</button>
      </div>
    );
  }
  return (
    <div className="remove-ask" role="group" aria-label={`Delete ${what}?`}>
      <p>
        <b>Delete {what}?</b> It's moved aside into Ombro's removed folder, not erased.
      </p>
      {check.warnings.map((w) => (
        <p key={w} className="muted">
          {w}
        </p>
      ))}
      <div className="remove-buttons">
        <button
          className="primary small"
          onClick={async () => {
            const ok = await onConfirm();
            if (ok !== false) removal.cancel();
          }}
        >
          Delete
        </button>
        <button className="text-button strong" onClick={removal.cancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

export function Problem({ text }: { text: string }) {
  const serverVersion = useStore((s) => s.serverVersion);
  if (!text) return null;
  // A server older than the app isn't an error: it's said as a notice, in blue.
  if (text === behind(serverVersion)) {
    return (
      <p className="problem notice" role="status">
        {text}
      </p>
    );
  }
  return (
    <p className="problem" role="alert">
      {text}
    </p>
  );
}

/** "invented-fact-check" → "Invented fact check". */
export function tidy(name: string): string {
  const s = name.replace(/[-_.]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** A path under the home folder, as people write it: ~/Projects/work. */
export function shortPath(path: string): string {
  return path.replace(/^\/(Users|home)\/[^/]+/, "~");
}

/** A list item on two lines: its name and actions, then what it is, smaller (folders, tools, providers). */
export function Item({ name, title, details, actions }: {
  name: ReactNode;
  title?: string;
  details: ReactNode[];
  actions: ReactNode;
}) {
  const shown = details.filter((d) => d !== null && d !== undefined && d !== "");
  return (
    <div className="item">
      <div className="item-top">
        <span className="item-name" title={title}>
          {name}
        </span>
        <span className="row-actions">{actions}</span>
      </div>
      {shown.length > 0 && (
        <div className="item-detail">
          {shown.map((d, i) => (
            <span key={i}>
              {i > 0 && <span className="sep">·</span>}
              {d}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

/** "Saved", shown for two seconds after `when` changes. */
export function Saved({ when }: { when: number }) {
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!when) return;
    setShown(true);
    const t = setTimeout(() => setShown(false), 2000);
    return () => clearTimeout(t);
  }, [when]);
  return shown ? <span className="saved">Saved</span> : null;
}

/** An "i" beside a setting: a click opens a bubble with its longer help, and a click anywhere else,
 * or Escape, closes it. The bubble sits to the right of the "i", or below it where there's no room. */
export function Info({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const [below, setBelow] = useState(false);
  const wrap = useRef<HTMLSpanElement>(null);
  const bubble = useRef<HTMLDivElement>(null);
  const id = useId();
  // Where it goes is settled before it's drawn, so it just appears there: no jump from right to below.
  useLayoutEffect(() => {
    if (!open || below) return;
    const r = bubble.current?.getBoundingClientRect();
    if (r && r.right > window.innerWidth - 16) setBelow(true);
  }, [open, below]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!wrap.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return (
    <span className="info" ref={wrap}>
      <button
        type="button"
        className="info-button"
        aria-label={label}
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={(e) => { e.preventDefault(); setBelow(false); setOpen(!open); }}
      >
        <InfoIcon size={20} />
      </button>
      {open && (
        <div id={id} ref={bubble} role="note" className={below ? "info-bubble below" : "info-bubble"}>
          {children}
        </div>
      )}
    </span>
  );
}
