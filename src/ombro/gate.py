"""The guardrail gate. Every model call and tool call passes through here.

Checks happen before a call; usage is recorded after it. Limits are fixed when
the gate is built and nothing in a job can change them.

Three outcomes when a check fails:
- LimitReached: the job stops and goes to its report (tokens, rounds, time,
  a stop request, and Ombro's own step and loop limits).
- BriefLimit: only the current brief ends, and Ombro is told (a role's
  max_steps or loop detection).
- ToolRefused: only this call is refused, and the caller is told (a tool that
  has used its max_calls for the job: only paid services, unless set by hand).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Callable

from ombro.settings import Limits, format_duration


MIN_OUTPUT = 2000  # the shortest reply allowance worth a model call; below it, the cap has been reached


class LimitReached(Exception):
    """A limit stopped the job. `limit` names it; `detail` says what happened."""

    def __init__(self, limit: str, detail: str):
        super().__init__(f"{limit}: {detail}")
        self.limit = limit
        self.detail = detail


class BriefLimit(LimitReached):
    """A limit ended one brief. The job goes on and Ombro is told.

    A subclass of LimitReached, so if one is ever not caught it still stops the job."""


class ToolRefused(Exception):
    """One tool call was refused by a cap. Nothing else stops."""

    def __init__(self, limit: str, detail: str):
        super().__init__(f"{limit}: {detail}")
        self.limit = limit
        self.detail = detail


# Input a provider serves from its cache (the conversation so far, sent again with each call)
# counts as this share of a token against the limits, roughly as it is billed.
CACHED_WEIGHT = 0.1


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0  # of input_tokens
    reasoning_tokens: int = 0  # of output_tokens: thinking, where the provider says (or shows it)
    model_calls: int = 0
    tool_calls: dict[str, int] = field(default_factory=dict)
    tool_refused: dict[str, int] = field(default_factory=dict)
    rounds: int = 0
    estimated_calls: int = 0
    elapsed_seconds: float = 0.0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def counted_tokens(self) -> int:
        """What counts against the token limits: cached input at CACHED_WEIGHT, everything else in full."""
        cached = min(self.cached_input_tokens, self.input_tokens)
        return self.total_tokens - cached + int(cached * CACHED_WEIGHT)


class Gate:
    def __init__(self, limits: Limits, clock: Callable[[], float], what: str = "job"):
        self.limits = limits
        self.clock = clock
        self.what = what  # "job", "chat" or "interview": named in the time-limit message
        self.started = clock()
        self.usage = Usage()
        self.phase = "work"
        self.report_deadline: float | None = None
        self._stop: str | None = None
        self._seen: Counter = Counter()
        self.scope_role: str | None = None
        self.scope_steps = 0
        self.scope_max: int | None = None
        self.scope_brief = False
        self.more_calls: Counter = Counter()  # calls the user allowed in a chat beyond a tool's cap

    # -- state -------------------------------------------------------------

    @property
    def work_token_cap(self) -> int | None:
        if self.limits.max_tokens is None:
            return None
        return int(self.limits.max_tokens * (1 - self.limits.report_reserve))

    def elapsed(self) -> float:
        """Time working: since the job started, or since a chat's or interview's current turn began."""
        return self.clock() - self.started

    def begin_turn(self) -> None:
        """A chat or interview starts one turn of work after waiting on the person. Its time limit
        bounds each turn: hours left open between messages are not work and never count."""
        self.started = self.clock()

    def pause(self, seconds: float) -> None:
        """Time spent waiting for the user (a CAPTCHA, a step they finish): not work, so not counted."""
        self.started += max(0.0, seconds)

    def timed_out(self) -> bool:
        return self.phase == "work" and self.elapsed() >= self.limits.job_timeout

    def request_stop(self, reason: str) -> None:
        if self._stop is None:
            self._stop = reason

    @property
    def stop_requested(self) -> bool:
        return self._stop is not None

    def begin_scope(self, role: str, max_steps: int, brief: bool = False) -> None:
        """Start counting model calls for one brief (brief=True) or one Lead decision."""
        self.scope_role, self.scope_steps, self.scope_max = role, 0, max_steps
        self.scope_brief = brief

    def enter_report_phase(self, phase: str = "report") -> None:
        """Leave the work for good. `phase` is "notes" for Ombro's rewrite of
        notes.md, then "report"; each starts its own report_timeout."""
        self.phase = phase
        self.report_deadline = self.clock() + self.limits.report_timeout
        self.scope_role, self.scope_max = None, None

    # -- checks ------------------------------------------------------------

    def _work_checks(self) -> None:
        if self._stop:
            raise LimitReached("stopped", self._stop)
        if self.elapsed() >= self.limits.job_timeout:
            limit = format_duration(self.limits.job_timeout)
            raise LimitReached(
                "job_timeout",
                f"the job reached its time limit of {limit}"
                if self.what == "job"
                else f"this message reached the {self.what}'s time limit of {limit}",
            )

    def check_model_call(self, model: str, est_input: int, requested_output: int | None = None) -> tuple[int, float]:
        """Raise LimitReached if this call may not happen. Return (max_output_tokens, timeout)."""
        L = self.limits
        cap_out = L.max_output_tokens
        if self.phase == "report":
            cap_out = min(cap_out, L.report_max_output_tokens)
        max_out = min(requested_output or cap_out, cap_out)

        if self.phase == "work":
            self._work_checks()
            if self.scope_max is not None and self.scope_steps >= self.scope_max:
                raise (BriefLimit if self.scope_brief else LimitReached)(
                    "max_steps",
                    f"{self.scope_role} used all {self.scope_max} model calls allowed for one brief",
                )
            token_cap = self.work_token_cap
            timeout = L.job_timeout - self.elapsed()
            where = "available before the report reserve"
        else:
            now = self.clock()
            if now >= self.report_deadline:
                raise LimitReached("report_timeout", f"no time was left for the {self.phase} call")
            token_cap = L.max_tokens
            timeout = self.report_deadline - now
            where = "in the job"

        if token_cap is not None:
            # Near the cap, the reply may be shorter, never the total longer: the output allowance
            # shrinks to what is left, down to a floor below which a reply is not worth asking for.
            left = token_cap - self.usage.counted_tokens - est_input
            max_out = max(min(max_out, left), min(MIN_OUTPUT, max_out))
        worst_tokens = est_input + max_out
        if token_cap is not None and self.usage.counted_tokens + worst_tokens > token_cap:
            raise LimitReached(
                "max_tokens",
                f"the next call could use up to {worst_tokens:,} tokens; "
                f"{self.usage.counted_tokens:,} of {token_cap:,} tokens {where} are already used"
                + (" (cached input counted at a tenth)" if self.usage.cached_input_tokens else ""),
            )
        if self.phase == "work":
            self.scope_steps += 1
        return max_out, max(timeout, 0.001)

    def record_model_call(
        self,
        model: str,
        input_tokens: int,
        output_tokens: int,
        estimated: bool = False,
        cached: int = 0,
        reasoning: int = 0,
    ) -> None:
        self.usage.model_calls += 1
        self.usage.reasoning_tokens += min(reasoning, output_tokens)
        self.usage.input_tokens += input_tokens
        self.usage.cached_input_tokens += min(cached, input_tokens)
        self.usage.output_tokens += output_tokens
        if estimated:
            self.usage.estimated_calls += 1

    def record_lost_calls(self, model: str, n: int, est_input: int, max_output: int) -> int:
        """Attempts that timed out and were tried again: the provider may have done and
        billed them, with no usage to show. Each counts at its worst case, as estimated.
        Returns the tokens counted."""
        for _ in range(n):
            self.record_model_call(model, est_input, max_output, estimated=True)
        return n * (est_input + max_output)

    def check_round(self) -> None:
        self._work_checks()
        if self.usage.rounds >= self.limits.max_rounds:
            raise LimitReached("max_rounds", f"Ombro has used all {self.limits.max_rounds} delegation rounds")

    def record_round(self) -> int:
        self.usage.rounds += 1
        return self.usage.rounds

    def check_tool_call(self, role: str, tool: str, args_key: str, brief: bool = False, capped: bool = True) -> None:
        """Check one tool call. brief=True for a role's call inside a brief, where
        loop detection ends the brief rather than the job. capped=False for the
        Lead's own tools, which max_rounds bounds instead of a per-tool cap."""
        if self.phase != "work":
            raise LimitReached("tools_disabled", "tools are disabled while the report is written")
        self._work_checks()
        # Loop detection counts every attempt, refused or not, so retrying a
        # refused call with the same arguments is still caught.
        key = (role, tool, args_key)
        if self._seen[key] >= self.limits.loop_threshold:
            raise (BriefLimit if brief else LimitReached)(
                "loop_detection",
                f"{role} called {tool} with the same arguments {self._seen[key] + 1} times "
                f"(the threshold is {self.limits.loop_threshold})",
            )
        self._seen[key] += 1
        if not capped:
            return
        cap = self.limits.max_calls_for(tool)
        used = self.usage.tool_calls.get(tool, 0)
        if cap is not None and used >= cap + self.more_calls[tool]:
            self.usage.tool_refused[tool] = self.usage.tool_refused.get(tool, 0) + 1
            raise ToolRefused(
                "max_calls", f"{tool} has used all {cap + self.more_calls[tool]} calls allowed in this {self.what}"
            )
        self.usage.tool_calls[tool] = used + 1

    def allow_more(self, tool: str) -> int:
        """The user said a chat may carry on with a tool that reached its cap: as many calls again, the call
        just refused among them (counted now, no longer as refused). How many."""
        n = self.limits.max_calls_for(tool) or 0
        self.more_calls[tool] += n
        if self.usage.tool_refused.get(tool):
            self.usage.tool_refused[tool] -= 1
            if not self.usage.tool_refused[tool]:
                del self.usage.tool_refused[tool]
        self.usage.tool_calls[tool] = self.usage.tool_calls.get(tool, 0) + 1
        return n

    def forget_reads(self, role: str) -> None:
        """A role changed files: reading or listing them again is not a loop."""
        for key in [k for k in self._seen if k[0] == role and k[1] in ("workspace.read", "workspace.list")]:
            del self._seen[key]

    def snapshot(self) -> dict:
        self.usage.elapsed_seconds = round(self.elapsed(), 3)
        d = asdict(self.usage)
        d["total_tokens"] = self.usage.total_tokens
        d["counted_tokens"] = self.usage.counted_tokens
        return d
