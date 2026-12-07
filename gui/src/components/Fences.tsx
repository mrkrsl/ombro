// A shaded box behind the lines between ``` fences, as you type them: a copy of the field's text, laid
// out exactly as the field lays it out, sits behind it with the words invisible and only the fenced
// lines shaded. The field's own text is untouched, so its caret and selection are where they always are.

import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { COPIED } from "./Caret";
import { scanFences } from "../typing";

/** The text in runs: plain lines, and fenced ones (from an opening ``` through its closing one, or to
 * the end while it's still open), as scanFences reads them. */
export function fenceRuns(text: string): { fenced: boolean; text: string }[] {
  const lines = text.split("\n");
  const { marks } = scanFences(lines);
  const runs: { fenced: boolean; lines: string[] }[] = [];
  lines.forEach((line, i) => {
    const last = runs[runs.length - 1];
    if (last && last.fenced === marks[i].fenced && !marks[i].opens) last.lines.push(line);
    else runs.push({ fenced: marks[i].fenced, lines: [line] });
  });
  return runs.map((r) => ({ fenced: r.fenced, text: r.lines.join("\n") }));
}

export function Fences({ field, text }: { field: RefObject<HTMLTextAreaElement | HTMLInputElement | null>; text: string }) {
  const box = useRef<HTMLDivElement | null>(null);
  const inner = useRef<HTMLDivElement | null>(null);
  const [, redraw] = useState(0);
  const on = text.includes("```");

  // Placed over the field, styled as it is, and scrolled as it is.
  useLayoutEffect(() => {
    const el = field.current;
    if (!on || !el || !(el instanceof HTMLTextAreaElement)) return;
    const place = () => {
      const b = box.current;
      const i = inner.current;
      if (!b || !i) return;
      const style = getComputedStyle(el);
      for (const k of COPIED) i.style[k] = style[k];
      i.style.width = `${el.clientWidth}px`;
      i.style.borderColor = "transparent";
      i.style.borderStyle = "solid";
      b.style.left = `${el.offsetLeft}px`;
      b.style.top = `${el.offsetTop}px`;
      b.style.width = `${el.offsetWidth}px`;
      b.style.height = `${el.offsetHeight}px`;
      i.style.transform = `translateY(${-el.scrollTop}px)`;
    };
    place();
    el.addEventListener("scroll", place);
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => redraw((n) => n + 1)) : null;
    ro?.observe(el);
    return () => {
      el.removeEventListener("scroll", place);
      ro?.disconnect();
    };
  });

  if (!on) return null;
  return (
    <div ref={box} className="fences" aria-hidden="true">
      <div ref={inner} className="fences-text">
        {fenceRuns(text).map((r, i) => (
          <div key={i} className={r.fenced ? "fence" : undefined}>
            {/* A block drops an empty last line, which the field shows: kept with a zero-width space. */}
            {r.text === "" || r.text.endsWith("\n") ? r.text + "\u200b" : r.text}
          </div>
        ))}
      </div>
    </div>
  );
}
