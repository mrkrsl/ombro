import { describe, expect, it } from "vitest";
import { blocks, bulletise, continueList, draft, inCodeBlock, inlineCode, inlineParts, keepDraft, unbulletise } from "./typing";
import { crispGrid } from "./components/ombro-avatar/OmbroAvatar";

describe("continueList", () => {
  it("starts the next bullet", () => {
    const v = "- one";
    expect(continueList(v, v.length, v.length)).toEqual({ value: "- one\n• ", cursor: 8 });
  });
  it("numbers the next item", () => {
    const v = "1. one\n2. two";
    expect(continueList(v, v.length, v.length)).toEqual({ value: "1. one\n2. two\n3. ", cursor: 17 });
  });
  it("keeps the indent", () => {
    const v = "  * one";
    expect(continueList(v, v.length, v.length)?.value).toBe("  * one\n  • ");
  });
  it("ends the list on an empty item", () => {
    const v = "- one\n- ";
    expect(continueList(v, v.length, v.length)).toEqual({ value: "- one\n", cursor: 6 });
  });
  it("leaves other lines alone", () => {
    expect(continueList("hello", 5, 5)).toBeNull();
    expect(continueList("-not a list", 11, 11)).toBeNull();
  });
});

describe("inCodeBlock", () => {
  it("is true between an open fence and the caret", () => {
    expect(inCodeBlock("```\nx", 5)).toBe(true);
    expect(inCodeBlock("```\nx\n```", 9)).toBe(false);
    expect(inCodeBlock("plain", 5)).toBe(false);
    expect(inCodeBlock("``` a\nb```", 10)).toBe(false); // closed at the end of a line
    expect(inCodeBlock("```ls```", 8)).toBe(false); // one line
  });
});

describe("blocks", () => {
  it("reads lists, code and the rest as typed", () => {
    expect(blocks("Hi\n\n- a\n- b\n\n1. x\n2. y\n```\ncode *here*\n```\n# not a heading")).toEqual([
      { kind: "text", text: "Hi" },
      { kind: "ul", items: ["a", "b"] },
      { kind: "ol", start: 1, items: ["x", "y"] },
      { kind: "code", text: "code *here*" },
      { kind: "text", text: "# not a heading" },
    ]);
  });
  it("runs a fence that's still open to the end", () => {
    expect(blocks("```\nhalf")).toEqual([{ kind: "code", text: "half" }]);
  });
  it("keeps code written beside its fences, and drops a language", () => {
    expect(blocks("``` Hello\n\n`hello`\n\nzzzz```\n\nSss")).toEqual([
      { kind: "code", text: "Hello\n\n`hello`\n\nzzzz" },
      { kind: "text", text: "Sss" },
    ]);
    expect(blocks("```python\nprint(1)\n```")).toEqual([{ kind: "code", text: "print(1)" }]);
    expect(blocks("see\n```ls -l```\nok")).toEqual([
      { kind: "text", text: "see" },
      { kind: "code", text: "ls -l" },
      { kind: "text", text: "ok" },
    ]);
  });
  it("splits inline code", () => {
    expect(inlineCode("run `ls` now")).toEqual(["run ", "ls", " now"]);
  });
});

describe("drafts", () => {
  it("keeps and clears", () => {
    keepDraft("chat:a", "hello");
    expect(draft("chat:a")).toBe("hello");
    keepDraft("chat:a", "");
    expect(draft("chat:a")).toBe("");
  });
});

describe("crispGrid", () => {
  it("lays a small avatar on whole screen pixels", () => {
    const g = crispGrid(24, false, 2)!;
    expect((g.cell * 2) % 1).toBe(0);
    expect((g.gap * 2) % 1).toBe(0);
    expect(g.square).toBe(true);
  });
  it("leaves large or slanted ones as designed", () => {
    expect(crispGrid(132, false, 2)).toBeNull();
    expect(crispGrid(24, true, 2)).toBeNull();
  });
});

describe("bullets as you type", () => {
  it("turns a dash or star at the start of a line into a bullet", () => {
    expect(bulletise("- ", 2)).toBe("• ");
    expect(bulletise("Hi\n  * ", 7)).toBe("Hi\n  • ");
  });
  it("leaves dashes elsewhere, and in code, alone", () => {
    expect(bulletise("a - ", 4)).toBeNull();
    expect(bulletise("```\n- ", 6)).toBeNull();
  });
  it("continues a bulleted list with a bullet", () => {
    expect(continueList("• one", 5, 5)?.value).toBe("• one\n• ");
  });
  it("sends bullets as Markdown dashes, but not inside code", () => {
    expect(unbulletise("• a\n  • b\n```\n• c\n```")).toBe("- a\n  - b\n```\n• c\n```");
  });
  it("shows bullets as a list", () => {
    expect(blocks("• a\n• b")).toEqual([{ kind: "ul", items: ["a", "b"] }]);
  });
});

describe("fenced lines as you type", () => {
  it("are runs of their own, from fence to fence, or to the end while open", async () => {
    const { fenceRuns } = await import("./components/Fences");
    expect(fenceRuns("a\n```\ncode\n```\nb")).toEqual([
      { fenced: false, text: "a" },
      { fenced: true, text: "```\ncode\n```" },
      { fenced: false, text: "b" },
    ]);
    expect(fenceRuns("``` Hello\nx\nzzzz```\nSss")).toEqual([
      { fenced: true, text: "``` Hello\nx\nzzzz```" },
      { fenced: false, text: "Sss" },
    ]);
    expect(fenceRuns("```\nx\n```\n```\ny")).toEqual([
      { fenced: true, text: "```\nx\n```" },
      { fenced: true, text: "```\ny" },
    ]);
  });
});

describe("bold and italic", () => {
  it("are read snug against their words, beside code", () => {
    expect(inlineParts("a **big** and *small* `x*y*z` end")).toEqual([
      { kind: "text", text: "a " },
      { kind: "bold", text: "big" },
      { kind: "text", text: " and " },
      { kind: "italic", text: "small" },
      { kind: "text", text: " " },
      { kind: "code", text: "x*y*z" },
      { kind: "text", text: " end" },
    ]);
  });
  it("leave sums and lone stars as typed", () => {
    expect(inlineParts("2 * 3 * 4")).toEqual([{ kind: "text", text: "2 * 3 * 4" }]);
    expect(inlineParts("a* b *c")).toEqual([{ kind: "text", text: "a* b *c" }]);
    expect(inlineParts("file_name*.md")).toEqual([{ kind: "text", text: "file_name*.md" }]);
  });
});
