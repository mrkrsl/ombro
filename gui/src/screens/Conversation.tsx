// A conversation (designs 03–05): the lines, kept scrolled to the newest.

import { useEffect, useRef } from "react";
import { Lines } from "../components/Lines";
import type { Conversation as C, Line } from "../store/conversation";

/** Within this many pixels of the end counts as at the end. */
const NEAR_END = 48;

/** While you're at the end of the conversation, it stays there when its box changes height: a long
 * message growing the input box (or the box shrinking again) never hides the latest line.
 * Scrolled back to read something, you stay where you are. */
export function useStayAtEnd(page: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    const el = page.current;
    if (!el) return;
    let atEnd = true;
    const measure = () => {
      atEnd = el.scrollHeight - el.scrollTop - el.clientHeight <= NEAR_END;
    };
    el.addEventListener("scroll", measure, { passive: true });
    if (typeof ResizeObserver === "undefined") return () => el.removeEventListener("scroll", measure);
    const watch = new ResizeObserver(() => {
      if (atEnd) el.scrollTop = el.scrollHeight;
    });
    watch.observe(el);
    return () => {
      el.removeEventListener("scroll", measure);
      watch.disconnect();
    };
  }, [page]);
}

/** The lines, and Ombro's reply as it streams in, after them: shown as it is written, until the
 * whole reply takes its place. */
export function withDraft(c: C): Line[] {
  const text = c.now?.text?.trim();
  if (!text || c.state !== "working") return c.lines;
  return [...c.lines, { key: "draft", kind: "lead", text, streamed: true }];
}

export function Conversation({ conversation }: { conversation: C }) {
  const page = useRef<HTMLDivElement>(null);
  const count = conversation.lines.length + (conversation.now?.text ? 1 : 0);
  // A question's card takes the place of the line that led up to it: as many lines, but a new one.
  const newest = conversation.lines.at(-1)?.key;
  // All the way to the end, the page's own bottom padding included, so there's nothing left to scroll.
  useEffect(() => {
    const el = page.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [count, newest, conversation.id]);
  useStayAtEnd(page);
  return (
    <div className="page" ref={page}>
      <div className="column">
        <Lines lines={withDraft(conversation)} chat={conversation.id} busy={conversation.state === "working"} />
        {/* Under the last message: the thinking line goes here (the input draws it), then room for
            the next message to come in. */}
        <div id="thinking-slot" className="thinking-slot" />
      </div>
    </div>
  );
}
