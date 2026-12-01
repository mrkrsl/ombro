// A new reply from the Lead types itself out: its words appear one after another, briskly, rather
// than all at once. Stage A: the window types a reply once it has arrived; streaming the model's words
// as they come is a later stage. The Markdown is laid out in full from the start, every word in place
// but unseen, so nothing jumps while it types.

import { useEffect, useRef } from "react";
import { Markdown } from "./Markdown";

/** Milliseconds a word takes; a long reply goes faster so it never takes longer than CAP_MS. */
const WORD_MS = 22;
const SENTENCE_PAUSE_MS = 90;
const CLAUSE_PAUSE_MS = 30;
const HESITATE_MS = 110;
const CAP_MS = 1600;

/** Replies already typed (or shown) in this window, by chat and line: each types once. */
const typed = new Set<string>();

/** Whether a reply should type: motion allowed, and not switched off for this window. */
export function typingOn(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return false;
  try {
    if (window.localStorage.getItem("ombro.typing") === "off") return false;
  } catch {
    // no storage: typing stays on
  }
  return true;
}

export function hasTyped(id: string): boolean {
  return typed.has(id);
}

export function markTyped(id: string): void {
  typed.add(id);
}

// -- splitting the reply into words --------------------------------------------------------------

type HNode = {
  type: string;
  value?: string;
  tagName?: string;
  properties?: Record<string, unknown>;
  children?: HNode[];
};

/** Blocks that show something before their first word (a bullet, a box, a rule): they appear with it. */
const BLOCKS = new Set(["li", "pre", "blockquote", "table", "tr", "hr", "img", "h1", "h2", "h3", "h4", "h5", "h6"]);

/** A rehype plugin: each word becomes a span numbered in reading order, and each block above takes
 * the number of its first word. */
export function rehypeWords() {
  return (tree: HNode) => {
    let n = 0;
    const walk = (node: HNode) => {
      if (!node.children) return;
      const out: HNode[] = [];
      for (const child of node.children) {
        if (child.type === "text" && child.value) {
          for (const part of child.value.split(/(\s+)/)) {
            if (!part) continue;
            if (/^\s+$/.test(part)) out.push({ type: "text", value: part });
            else
              out.push({
                type: "element",
                tagName: "span",
                properties: { className: ["tw"], dataTw: n++ },
                children: [{ type: "text", value: part }],
              });
          }
          continue;
        }
        if (child.type === "element" && child.tagName && BLOCKS.has(child.tagName)) {
          child.properties = { ...child.properties, dataTw: n };
        }
        walk(child);
        out.push(child);
      }
      node.children = out;
    };
    walk(tree);
  };
}

const PLUGINS = [rehypeWords];

/** A small random number generator seeded from the reply, so a reply always has the same rhythm. */
function seeded(words: string[]): () => number {
  let h = 2166136261;
  for (const w of words) for (let i = 0; i < w.length; i++) h = Math.imul(h ^ w.charCodeAt(i), 16777619);
  let s = h >>> 0 || 1;
  return () => {
    s ^= s << 13;
    s ^= s >>> 17;
    s ^= s << 5;
    return (s >>> 0) / 4294967296;
  };
}

/** When each word appears, from the start, in milliseconds. Uneven, as a model's words come: a few
 * words at once, then single ones, a pace that drifts, now and then a short hesitation, and a breath
 * after a sentence or clause; scaled down to fit CAP_MS. The last entry is when the whole reply is shown. */
export function wordTimes(words: string[]): number[] {
  const rand = seeded(words);
  const times: number[] = [];
  let t = 0;
  let burst = 0; // words still to come with this one, at once
  for (const w of words) {
    times.push(t);
    if (burst > 0) {
      burst--;
      t += 2;
    } else {
      t += WORD_MS * (0.5 + rand() * 1.2);
      const r = rand();
      if (r < 0.22) burst = 1 + Math.floor(rand() * 3);
      else if (r < 0.3) t += HESITATE_MS * (0.5 + rand());
    }
    if (/[.!?…]["'”’)\]]*$/.test(w)) {
      t += SENTENCE_PAUSE_MS * (0.6 + rand() * 0.8);
      burst = 0;
    } else if (/[,;:—]["'”’)\]]*$/.test(w)) t += CLAUSE_PAUSE_MS * (0.5 + rand());
  }
  times.push(t);
  const scale = t > CAP_MS ? CAP_MS / t : 1;
  return times.map((x) => x * scale);
}

/** A new reply, typing itself out; `onDone` once every word is in, when it can show as plain Markdown. */
export function TypedMarkdown({ text, className = "", onDone }: { text: string; className?: string; onDone: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  const done = useRef(onDone);
  done.current = onDone;

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const nodes = Array.from(el.querySelectorAll<HTMLElement>("[data-tw]"));
    const words = nodes.filter((x) => x.classList.contains("tw")).map((x) => x.textContent ?? "");
    const times = wordTimes(words);
    const at = (x: HTMLElement) => times[Math.min(Number(x.dataset.tw), times.length - 1)];
    const scroller = el.closest<HTMLElement>(".page");

    // Follow the words down the page while they type, unless you scroll yourself.
    let follow = true;
    const stop = () => {
      follow = false;
    };
    scroller?.addEventListener("wheel", stop, { passive: true });
    scroller?.addEventListener("touchmove", stop, { passive: true });
    scroller?.addEventListener("keydown", stop);

    let k = 0;
    let start = -1;
    let frame = 0;
    const tick = (now: number) => {
      if (start < 0) {
        start = now;
        // A reply taller than the page starts at its top, not its unseen end.
        if (scroller) {
          const top = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
          if (top < 0) scroller.scrollTop += top - 12;
        }
      }
      const elapsed = now - start;
      let last: HTMLElement | null = null;
      while (k < nodes.length && at(nodes[k]) <= elapsed) {
        last = nodes[k];
        last.classList.add("tw-on");
        k++;
      }
      if (follow && last && scroller) {
        const below = last.getBoundingClientRect().bottom - scroller.getBoundingClientRect().bottom + 16;
        if (below > 0) scroller.scrollTop += below;
      }
      if (k < nodes.length) frame = requestAnimationFrame(tick);
      else frame = window.setTimeout(() => done.current(), 160) as unknown as number;
    };
    frame = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(frame);
      clearTimeout(frame);
      scroller?.removeEventListener("wheel", stop);
      scroller?.removeEventListener("touchmove", stop);
      scroller?.removeEventListener("keydown", stop);
    };
  }, []);

  return (
    <Markdown boxRef={box} className={`${className} typing`} text={text} rehypePlugins={PLUGINS} />
  );
}
