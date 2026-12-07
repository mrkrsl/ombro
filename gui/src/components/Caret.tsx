// The input's caret, drawn by the app: a clear, flashing bar wherever the insertion point is, any
// time the box has focus. The foot has no box around it, so the caret is what says "type here".
// WebKit sometimes leaves its own caret unpainted after the page changes under it (opening a chat
// from the sidebar, then clicking in); this one can't be lost. It's placed by measuring the text up
// to the insertion point in a hidden copy of the field, styled as the field is. Hidden while text is
// selected (the selection shows) or the window is in the background, and solid, not flashing, for a moment after each keystroke.

import { useEffect, useRef, useState, type RefObject } from "react";

type Field = HTMLTextAreaElement | HTMLInputElement;

/** The styles that decide where text falls, copied onto the hidden measure. */
export const COPIED = [
  "boxSizing", "width", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft", "borderTopWidth",
  "borderRightWidth", "borderBottomWidth", "borderLeftWidth", "fontFamily", "fontSize", "fontWeight",
  "fontStyle", "fontVariant", "fontFeatureSettings", "fontVariationSettings", "letterSpacing", "lineHeight",
  "textTransform", "textIndent", "wordSpacing", "tabSize",
] as const;

type Spot = { left: number; top: number; height: number };

/** Where the insertion point is, in px from the field's top-left, scrolling allowed for. */
function caretSpot(el: Field): Spot | null {
  const at = el.selectionStart;
  if (at === null) return null;
  const style = getComputedStyle(el);
  const div = document.createElement("div");
  const d = div.style;
  for (const k of COPIED) d[k] = style[k];
  d.position = "absolute";
  d.visibility = "hidden";
  d.top = "0";
  d.left = "-9999px";
  const isArea = el instanceof HTMLTextAreaElement;
  d.whiteSpace = isArea ? "pre-wrap" : "pre";
  d.overflowWrap = isArea ? "break-word" : "normal";
  d.overflow = "hidden";
  d.height = "auto";
  const text = el.type === "password" ? "•".repeat(el.value.length) : el.value;
  div.textContent = text.slice(0, at);
  const mark = document.createElement("span");
  mark.textContent = text.slice(at) || "​";
  div.appendChild(mark);
  document.body.appendChild(div);
  const lineHeight = parseFloat(style.lineHeight) || parseFloat(style.fontSize) * 1.4;
  const fontSize = parseFloat(style.fontSize) || 16;
  const height = Math.round(fontSize * 1.3);
  const spot = {
    left: mark.offsetLeft - el.scrollLeft,
    // A little above the line's middle: the text is set 2px low in its line (app.css), and the caret
    // stays where it was, level with Chat / Brief.
    top: mark.offsetTop - el.scrollTop + (lineHeight - height) / 2 - 2,
    height,
  };
  document.body.removeChild(div);
  return spot;
}

/** The drawn caret for `field`, which must sit in the same positioned box as this. */
/** Scrolls the field so the line the insertion point is on is in view, padding and all: for text
 * put in by the app (the next item of a list), which the field doesn't scroll to by itself. */
export function caretIntoView(el: Field): void {
  const spot = caretSpot(el);
  if (!spot) return;
  const style = getComputedStyle(el);
  const line = parseFloat(style.lineHeight) || spot.height;
  const top = spot.top - (line - spot.height) / 2; // the line's top, in view coordinates
  const below = top + line + (parseFloat(style.paddingBottom) || 0) - el.clientHeight;
  if (below > 0) el.scrollTop += below;
  else if (top < (parseFloat(style.paddingTop) || 0)) el.scrollTop += top - (parseFloat(style.paddingTop) || 0);
}

export function Caret({ field, text }: { field: RefObject<Field | null>; text: string }) {
  const [spot, setSpot] = useState<Spot | null>(null);
  const [typing, setTyping] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => {
    const el = field.current;
    if (!el) return;
    let frame = 0;
    const place = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const f = field.current;
        if (!f || document.activeElement !== f || !document.hasFocus() || f.selectionStart !== f.selectionEnd) {
          setSpot(null);
          return;
        }
        const at = caretSpot(f);
        setSpot(at && { ...at, left: at.left + f.offsetLeft, top: at.top + f.offsetTop });
      });
    };
    const keyed = () => {
      setTyping(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setTyping(false), 500);
      place();
    };
    const events = ["focus", "blur", "click", "select", "scroll", "input", "keyup", "mouseup"] as const;
    events.forEach((e) => el.addEventListener(e, place));
    el.addEventListener("keydown", keyed);
    document.addEventListener("selectionchange", place);
    window.addEventListener("resize", place);
    // Gone while the window is in the background, as a native caret is.
    window.addEventListener("focus", place);
    window.addEventListener("blur", place);
    const ro = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(place);
    ro?.observe(el);
    place();
    return () => {
      cancelAnimationFrame(frame);
      clearTimeout(timer.current);
      events.forEach((e) => el.removeEventListener(e, place));
      el.removeEventListener("keydown", keyed);
      document.removeEventListener("selectionchange", place);
      window.removeEventListener("resize", place);
      window.removeEventListener("focus", place);
      window.removeEventListener("blur", place);
      ro?.disconnect();
    };
    // The field itself changes between the textarea and a secret's input.
  }, [field, field.current]);

  // What's typed moves the insertion point (and the field's height) without a key event sometimes
  // (an answer chosen, a command taken): place it again then too.
  useEffect(() => {
    const f = field.current;
    if (f && document.activeElement === f) f.dispatchEvent(new Event("keyup"));
  }, [text, field]);

  if (!spot) return null;
  return (
    <span
      className={typing ? "caret typing" : "caret"}
      aria-hidden="true"
      style={{ left: spot.left, top: spot.top, height: spot.height }}
    />
  );
}
