// Who moves a conversation: it follows its newest line until you scroll it yourself; from then on
// nothing moves it but you, until you scroll back to its end (or send a message). Everything that
// scrolls a conversation goes through here, so the rule holds for all of it.
//
// The browser moves it too, if it's let: a page that gets shorter (the thinking line goes, or a draft
// that came to nothing) is pulled down to its new end, and something above you changing height shifts
// what you're reading (the browser's own cure for that is off: app.css). So the page is never let get
// shorter than where you're looking (`hold`), and a shift above you is taken back (`settle`).

import { useCallback, useEffect, type RefObject } from "react";

/** Scrolled down to within this many pixels of the end, you're back at it. Small: stop a line or two
 * short to read, and you'd be moved the rest of the way. */
const NEAR_END = 8;

const GREW = "ombro:grew";

/** Something in the conversation has grown without a new line: a job's handover has loaded in its
 * place, or room has been made for the bigger box. At the end, the conversation stays there. Not
 * for what you open yourself ("Show all"), which should stay where you clicked it. */
export function grew(el: HTMLElement | null) {
  el?.dispatchEvent(new Event(GREW, { bubbles: true }));
}

/** The room still being given back after the bigger box closed (app.css), in pixels; 0 once it's done. */
function leaving(el: HTMLElement): number {
  const slot = el.querySelector(".talk");
  if (!slot || document.querySelector(".big-editor")) return 0;
  const css = getComputedStyle(slot);
  return Math.max(0, parseFloat(css.paddingBottom) - parseFloat(css.getPropertyValue("--rest"))) || 0;
}

/** Whether a page follows its newest line, and the only way the app scrolls it. */
export class Follower {
  private on = true;
  /** Where the app last left the page, or you did: anywhere else, you have scrolled since. */
  private top: number;
  /** The app put the page at its very end (not partway down a reply typing itself out). */
  private ended = false;
  /** The first line you can see, and where it was in the page. */
  private reading: { line: HTMLElement; at: number } | null = null;

  constructor(private el: HTMLElement) {
    this.top = el.scrollTop;
  }

  /** Take in any scrolling of yours. Asked before every move too, as the scroll event comes a frame late. */
  look() {
    const { scrollTop, scrollHeight, clientHeight } = this.el;
    const by = scrollTop - this.top;
    if (Math.abs(by) <= 1) return;
    this.top = scrollTop;
    this.hold();
    const left = scrollHeight - scrollTop - clientHeight;
    // Moved up, yet at the end: the page got shorter (the bigger box closed), or bounced. Not a choice
    // of yours; but if you had scrolled back, you're at the end again, so it follows again.
    if (by < 0 && left <= 2) {
      if (!this.on) this.on = this.ended = true;
      return;
    }
    this.on = by > 0 && left <= NEAR_END;
    this.ended = this.on;
  }

  /** Keep the page at least as long as it takes to stay where it is, and note the line you're reading.
   * The room under the last line (.talk's padding) isn't held: the bigger box's is given back. */
  private hold() {
    const talk = this.el.querySelector<HTMLElement>(".talk");
    if (!talk) return;
    const { scrollHeight, clientHeight } = this.el;
    const top = Math.min(this.el.scrollTop, scrollHeight - clientHeight); // not while it bounces past its end
    const below = parseFloat(getComputedStyle(talk).paddingBottom) + parseFloat(getComputedStyle(this.el).paddingBottom);
    talk.style.minHeight = `${Math.max(0, Math.floor(top + clientHeight - talk.offsetTop - below))}px`;
    const lines = talk.querySelector(".lines")?.children ?? [];
    let [from, to] = [0, lines.length];
    while (from < to) {
      const mid = (from + to) >> 1;
      const l = lines[mid] as HTMLElement;
      if (l.offsetTop + l.offsetHeight > top) to = mid;
      else from = mid + 1;
    }
    const line = lines[from] as HTMLElement | undefined;
    this.reading = line ? { line, at: line.offsetTop } : null;
  }

  get following(): boolean {
    this.look();
    return this.on;
  }

  /** Move the page by this much, if it is following. */
  by(px: number) {
    if (!this.following) return;
    this.el.scrollTop += px;
    this.top = this.el.scrollTop;
    this.hold();
    this.ended = false;
  }

  /** To the end, if the page is following; `always`, whatever you did before, and follow from here. */
  toEnd(always = false) {
    if (!always && !this.following) return;
    // Your own message, or another chat: no room is kept from before.
    if (always) this.el.querySelector<HTMLElement>(".talk")?.style.removeProperty("min-height");
    // A message sent from the bigger box arrives as its room goes: to where the end will be, if that's
    // further down, and otherwise left for the shrinking page to bring it there. Never up, then down.
    const going = leaving(this.el);
    if (going > 1) {
      const end = this.el.scrollHeight - this.el.clientHeight - going;
      if (end > this.el.scrollTop) this.el.scrollTop = end;
    } else this.el.scrollTop = this.el.scrollHeight;
    this.top = this.el.scrollTop;
    this.hold();
    this.on = true;
    this.ended = true;
  }

  /** Its height, or that of something in it, changed: if it was at its end, it still is; otherwise
   * the line you're reading stays where it was. */
  settle() {
    if (this.following && this.ended) return this.toEnd();
    const { reading } = this;
    const by = reading?.line.isConnected ? reading.line.offsetTop - reading.at : 0;
    if (Math.abs(by) >= 1) {
      this.el.scrollTop += by;
      this.top = this.el.scrollTop;
    }
    this.hold();
  }
}

const followers = new WeakMap<HTMLElement, Follower>();

export function follower(el: HTMLElement): Follower {
  let f = followers.get(el);
  if (!f) followers.set(el, (f = new Follower(el)));
  return f;
}

/** Keeps a conversation at its end while it's following: as its box changes height (a long message
 * growing the input box, or the box shrinking again) and as something in it grows (see `grew`).
 * Returns the way to its end. */
export function useStayAtEnd(page: RefObject<HTMLElement | null>): (always?: boolean) => void {
  useEffect(() => {
    const el = page.current;
    if (!el) return;
    const f = follower(el);
    const look = () => f.look();
    const stay = () => f.settle();
    el.addEventListener("scroll", look, { passive: true });
    el.addEventListener(GREW, stay);
    const watch = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(stay);
    watch?.observe(el);
    // The conversation itself, whatever in it grows or shrinks; and the room under the last line,
    // which the bigger box makes and gives back over a moment (app.css): kept
    // up with at each step, so the conversation glides rather than jumps. Its padding is what changes.
    const slot = el.querySelector(".talk");
    if (slot) watch?.observe(slot, { box: "border-box" });
    return () => {
      el.removeEventListener("scroll", look);
      el.removeEventListener(GREW, stay);
      watch?.disconnect();
    };
  }, [page]);
  return useCallback((always = false) => {
    if (page.current) follower(page.current).toEnd(always);
  }, [page]);
}
