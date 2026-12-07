// Writing a message: the little Markdown it understands (lists from "- " and "1. ", `code` and
// ``` blocks), help with lists as you type, and drafts kept when you go elsewhere and come back.

/** A new line in a list, as an edit (replace from..to with insert): the next item (a bullet, "• ",
 * or the next number), or, on an empty item, the end of the list (its marker taken away). Null
 * when the line isn't a list item. */
export function listEdit(value: string, start: number, end: number): { from: number; to: number; insert: string } | null {
  const lineStart = value.lastIndexOf("\n", start - 1) + 1;
  const nl = value.indexOf("\n", end);
  const lineEnd = nl < 0 ? value.length : nl;
  const line = value.slice(lineStart, lineEnd);
  const m = /^(\s*)(?:([-*•])|(\d+)\.) (.*)$/.exec(line);
  if (!m || start < lineStart + m[0].length - m[4].length) return null; // the caret is in the marker
  const [, indent, bullet, num, rest] = m;
  if (!rest.trim()) return { from: lineStart, to: lineEnd, insert: "" }; // an empty item: the list ends
  const marker = bullet ? "• " : `${Number(num) + 1}. `;
  return { from: start, to: end, insert: `\n${indent}${marker}` };
}

/** The same, applied: the new text and where the caret goes. */
export function continueList(value: string, start: number, end: number): { value: string; cursor: number } | null {
  const e = listEdit(value, start, end);
  return e && { value: value.slice(0, e.from) + e.insert + value.slice(e.to), cursor: e.from + e.insert.length };
}

/** "- " or "* " typed at the start of a line becomes a bullet, "• ", as it would look sent (outside
 * a ``` block). The same length, so the caret stays where it is. Null when nothing changes. */
export function bulletise(value: string, at: number): string | null {
  const lineStart = value.lastIndexOf("\n", at - 1) + 1;
  const m = /^(\s*)[-*] $/.exec(value.slice(lineStart, at));
  if (!m || inCodeBlock(value, lineStart)) return null;
  const i = lineStart + m[1].length;
  return value.slice(0, i) + "•" + value.slice(i + 1);
}

/** Code fences, line by line. A block opens on a line starting ``` (text after it is code, or one word,
 * like ```python, its language) and closes on a line ending ``` (text before it is code); ```code```
 * on one line is a block of its own. One still open runs to the end. `open`: whether the last one is. */
export type FenceMark = { fenced: boolean; opens: boolean; closes: boolean };

export function scanFences(lines: string[]): { marks: FenceMark[]; open: boolean } {
  let inside = false;
  const marks = lines.map((line): FenceMark => {
    if (!inside) {
      const m = /^\s*```(.*)$/.exec(line);
      if (!m) return { fenced: false, opens: false, closes: false };
      const single = /\S.*```\s*$/.test(m[1]);
      inside = !single;
      return { fenced: true, opens: true, closes: single };
    }
    if (/```\s*$/.test(line)) {
      inside = false;
      return { fenced: true, opens: false, closes: true };
    }
    return { fenced: true, opens: false, closes: false };
  });
  return { marks, open: inside };
}

/** The code on a fence line (the text beside its ```), or null when there's none. */
function fenceCode(line: string, mark: FenceMark): string | null {
  if (mark.opens) {
    let rest = line.replace(/^\s*```/, "");
    if (mark.closes) rest = rest.replace(/```\s*$/, "");
    else if (!rest.trim() || /^[\w+#.-]+\s*$/.test(rest)) return null; // nothing, or its language (```python)
    return rest.trim() ? rest.replace(/^\s/, "") : null;
  }
  const before = line.replace(/```\s*$/, "");
  return before.trim() ? before.trimEnd() : null;
}

/** What's sent: bullets typed here go as Markdown's "- ", so Ombro reads them as a list. */
export function unbulletise(value: string): string {
  const lines = value.split("\n");
  const { marks } = scanFences(lines);
  return lines.map((l, i) => (marks[i].fenced ? l : l.replace(/^(\s*)• /, "$1- "))).join("\n");
}

/** Whether the caret is inside a ``` block that hasn't been closed: Enter then makes a new line. */
export function inCodeBlock(value: string, at: number): boolean {
  return scanFences(value.slice(0, at).split("\n")).open;
}

export type Block =
  | { kind: "text"; text: string }
  | { kind: "code"; text: string }
  | { kind: "ul"; items: string[] }
  | { kind: "ol"; start: number; items: string[] };

/** Your words in blocks: ``` code blocks, lists ("- ", "* ", "1. "), and the rest as typed. Nothing
 * else is read as Markdown, so a # or a * stays what it was. */
export function blocks(text: string): Block[] {
  const out: Block[] = [];
  const lines = text.split("\n");
  let i = 0;
  const push = (b: Block) => {
    const last = out[out.length - 1];
    if (b.kind === "text" && last?.kind === "text") last.text += "\n" + b.text;
    else out.push(b);
  };
  const { marks } = scanFences(lines);
  while (i < lines.length) {
    const line = lines[i];
    if (marks[i].opens) {
      // From its opening line to its closing one (or the end): the code beside the fences, and between.
      const body: string[] = [];
      for (;;) {
        const mark = marks[i];
        const code = mark.opens || mark.closes ? fenceCode(lines[i], mark) : lines[i];
        if (code !== null) body.push(code);
        i += 1;
        if (mark.closes || i >= lines.length) break;
      }
      out.push({ kind: "code", text: body.join("\n") });
      continue;
    }
    const ul = /^\s*[-*•] (.*)$/.exec(line);
    const ol = /^\s*(\d+)\. (.*)$/.exec(line);
    if (ul || ol) {
      const items: string[] = [];
      const re = ul ? /^\s*[-*•] (.*)$/ : /^\s*\d+\. (.*)$/;
      let m: RegExpExecArray | null;
      while (i < lines.length && (m = re.exec(lines[i]))) {
        items.push(m[1]);
        i += 1;
      }
      out.push(ul ? { kind: "ul", items } : { kind: "ol", start: Number(ol![1]), items });
      continue;
    }
    push({ kind: "text", text: line });
    i += 1;
  }
  // Blank lines either side of a list or a code block are its spacing, not text.
  return out
    .map((b) => (b.kind === "text" ? { ...b, text: b.text.replace(/^\n+|\n+$/g, "") } : b))
    .filter((b) => b.kind !== "text" || b.text !== "");
}

/** A line's `code` spans: [text, code, text, ...]. */
export type Inline = { kind: "text" | "code" | "bold" | "italic"; text: string };

/** A line's `code`, **bold** and *italic*, in order. Stars only count snug against their words, so
 * 2 * 3 * 4, or a lone *, stays as typed; nothing inside `code` is read. */
export function inlineParts(text: string): Inline[] {
  const out: Inline[] = [];
  const re = /`([^`\n]+)`|\*\*(?=\S)([^*\n]*?\S)\*\*(?!\*)|(?<![\w*])\*(?=[^\s*])([^*\n]*?[^\s*])\*(?![\w*])/g;
  let at = 0;
  for (const m of text.matchAll(re)) {
    if (m.index! > at) out.push({ kind: "text", text: text.slice(at, m.index) });
    if (m[1] !== undefined) out.push({ kind: "code", text: m[1] });
    else if (m[2] !== undefined) out.push({ kind: "bold", text: m[2] });
    else out.push({ kind: "italic", text: m[3] });
    at = m.index! + m[0].length;
  }
  if (at < text.length) out.push({ kind: "text", text: text.slice(at) });
  return out;
}

export function inlineCode(text: string): string[] {
  return text.split(/`([^`\n]+)`/);
}

// -- drafts ------------------------------------------------------------------------------------

const PREFIX = "ombro.draft.";
const memory = new Map<string, string>();

/** What you had typed in a chat (by its key) and not sent: kept here and, for a saved chat (a key
 * starting "chat:"), in the window's storage so it outlasts a restart. */
export function draft(key: string): string {
  if (memory.has(key)) return memory.get(key)!;
  try {
    return localStorage.getItem(PREFIX + key) ?? "";
  } catch {
    return "";
  }
}

export function keepDraft(key: string, text: string): void {
  if (text) memory.set(key, text);
  else memory.delete(key);
  if (!key.startsWith("chat:")) return;
  try {
    if (text) localStorage.setItem(PREFIX + key, text);
    else localStorage.removeItem(PREFIX + key);
  } catch {
    // storage refused: the draft is kept for as long as the window is open
  }
}

/** Every draft forgotten (for tests). */
export function forgetDrafts(): void {
  memory.clear();
}
