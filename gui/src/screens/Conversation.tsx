// A conversation (designs 03–05): the lines, kept scrolled to the newest until you scroll back.

import { useEffect, useRef } from "react";
import { Lines } from "../components/Lines";
import { useStayAtEnd } from "../stayAtEnd";
import type { Conversation as C, Line } from "../store/conversation";

/** The lines, and Ombro's reply as it streams in, after them: shown as it is written, until the
 * whole reply takes its place. */
export function withDraft(c: C): Line[] {
  const text = c.now?.text?.trim();
  if (!text || c.state !== "working") return c.lines;
  return [...c.lines, { key: "draft", kind: "lead", text, streamed: true }];
}

export function Conversation({ conversation }: { conversation: C }) {
  const page = useRef<HTMLDivElement>(null);
  const lines = withDraft(conversation);
  // The reply streaming in grows the last line: followed down as it's written.
  const draft = conversation.now?.text?.length ?? 0;
  // A question's card takes the place of the line that led up to it: as many lines, but a new one.
  const newest = conversation.lines.at(-1)?.key;
  // All the way to the end, the page's own bottom padding included, so there's nothing left to scroll.
  const toEnd = useStayAtEnd(page);
  // Only while you're at the end: see stayAtEnd.ts. A chat just opened, or a message you send, always goes there.
  const sent = conversation.lines.filter((l) => l.kind === "you" && l.key.startsWith("local-")).length;
  const last = useRef({ id: "", sent: 0 });
  useEffect(() => {
    const always = last.current.id !== conversation.id || sent > last.current.sent;
    last.current = { id: conversation.id, sent };
    toEnd(always);
  }, [toEnd, lines.length, draft, newest, sent, conversation.id]);
  return (
    <div className="page" ref={page}>
      <div className="column">
        <Lines lines={lines} chat={conversation.id} busy={conversation.state === "working"} />
        {/* Under the last message: the thinking line goes here (the input draws it), then room for
            the next message to come in. */}
        <div id="thinking-slot" className="thinking-slot" />
      </div>
    </div>
  );
}
