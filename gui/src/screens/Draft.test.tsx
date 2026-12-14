// Ombro's reply as it streams in, and the thinking line's timer.
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { newConversation } from "../store/conversation";
import { withDraft } from "./Conversation";
import { LiveFacts, LiveWords } from "../components/Composer";
import { jobState } from "../components/Inspector";
import type { JobRow } from "../api/types";

const now = { type: "live" as const, phase: "writing", started: 0, tokens: 0, estimated: false, text: "", thinking: "", tool: "", tool_args: "" };

describe("the streaming reply", () => {
  it("shows after the lines while Ombro works, and not otherwise", () => {
    const c = { ...newConversation("s"), state: "working" as const, now: { ...now, text: "Fresh bread" } };
    expect(withDraft(c).at(-1)).toEqual({ key: "draft", kind: "lead", text: "Fresh bread", streamed: true });
    expect(withDraft({ ...c, state: "idle" })).toEqual([]);
    expect(withDraft({ ...c, now: { ...now, text: "  " } })).toEqual([]);
  });

  it("the timer and the token count, ~ while it's an estimate", () => {
    const started = Date.now() / 1000 - 75;
    const { container } = render(<LiveFacts now={{ ...now, started, tokens: 1420, estimated: true }} />);
    expect(container.textContent).toBe("1m 15s · ~1.4k tokens");
  });
});

describe("the thinking line's words", () => {
  it("says what Ombro is doing, or Thinking, with the dots drawn unless the words trail off", () => {
    expect(render(<LiveWords line="Searching the web for “rye”" />).container.firstElementChild?.className).toBe("thinking-word thinking-words");
    expect(render(<LiveWords line="" />).container.textContent).toBe("Thinking");
    expect(render(<LiveWords line="The user wants a list of…" />).container.firstElementChild?.className).toBe("thinking-words");
  });

  it("a running job in the job menu says what its step is doing", () => {
    const job = { job_id: "j1", active: true, status: "running" } as JobRow;
    expect(jobState(job, 0, "Reading halloway.md")).toBe("Reading halloway.md");
    expect(jobState(job)).toBe("Working…");
  });
});
