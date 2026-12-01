import { render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Line } from "../store/conversation";
import { Lines } from "./Lines";
import { TypedMarkdown, wordTimes } from "./Typing";

function motionAllowed() {
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: false, media: q, addEventListener() {}, removeEventListener() {} }));
}

afterEach(() => vi.unstubAllGlobals());

describe("wordTimes", () => {
  it("paces words unevenly, but the same way for the same reply", () => {
    const words = "One two three four five six seven eight nine ten eleven twelve thirteen fourteen.".split(" ");
    const t = wordTimes(words);
    expect(t).toHaveLength(words.length + 1);
    expect(wordTimes(words)).toEqual(t);
    const gaps = t.slice(1).map((x, i) => x - t[i]);
    expect(gaps.every((g) => g >= 0)).toBe(true);
    expect(new Set(gaps.map(Math.round)).size).toBeGreaterThan(3);
    expect(gaps[gaps.length - 1]).toBeGreaterThan(Math.min(...gaps)); // a breath after the sentence
  });

  it("never takes longer than the cap, however long the reply", () => {
    const t = wordTimes(Array.from({ length: 2000 }, () => "word."));
    expect(t[t.length - 1]).toBeLessThanOrEqual(1600);
  });
});

describe("TypedMarkdown", () => {
  it("lays every word out in reading order, its text unchanged, with list items numbered by their first word", () => {
    const { container } = render(<TypedMarkdown text={"Two **bold** words.\n\n- one\n- two"} onDone={() => {}} />);
    const box = container.querySelector(".markdown.typing")!;
    expect(box.textContent).toContain("Two bold words.");
    const words = [...box.querySelectorAll(".tw")].map((x) => [x.textContent, (x as HTMLElement).dataset.tw]);
    expect(words).toEqual([
      ["Two", "0"],
      ["bold", "1"],
      ["words.", "2"],
      ["one", "3"],
      ["two", "4"],
    ]);
    expect([...box.querySelectorAll("li")].map((x) => (x as HTMLElement).dataset.tw)).toEqual(["3", "4"]);
  });
});

describe("Lines typing", () => {
  const lead = (key: string, text: string, past = false): Line => ({ key, kind: "lead", text, ...(past ? { past } : {}) });

  it("types only a reply that arrives while the chat is shown", () => {
    motionAllowed();
    const before = [lead("s1", "Already here.")];
    const { container, rerender } = render(<Lines lines={before} chat="c1" />);
    expect(container.querySelector(".typing")).toBeNull();
    rerender(<Lines lines={[...before, lead("s2", "Just arrived.")]} chat="c1" />);
    expect(container.querySelectorAll(".typing")).toHaveLength(1);
    expect(container.querySelector(".typing")!.textContent).toBe("Just arrived.");
  });

  it("never types a reopened chat's past, or with reduced motion", () => {
    motionAllowed();
    const { container, rerender } = render(<Lines lines={[]} chat="c2" />);
    rerender(<Lines lines={[lead("s1", "From the record.", true)]} chat="c2" />);
    expect(container.querySelector(".typing")).toBeNull();
    vi.stubGlobal("matchMedia", (q: string) => ({ matches: q.includes("reduce"), media: q }));
    rerender(<Lines lines={[lead("s1", "From the record.", true), lead("s2", "New.")]} chat="c2" />);
    expect(container.querySelector(".typing")).toBeNull();
  });
});
