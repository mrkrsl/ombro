"""Model clients. An OpenAI-compatible chat client with tool calling; Anthropic's own API is in
anthropic_client.py. Messages are kept in the OpenAI shape everywhere else in Ombro.

Every call streams. Whoever makes it can pass `on_delta` to watch the reply arrive (thinking,
text, tool calls taking shape, a running token count); either way `complete` returns the whole
reply once it is in. A stream that breaks before the reply is whole is tried again, and the
watcher is told to start over. A provider that answers with plain JSON instead is read as before."""

from __future__ import annotations

import json
import random
import re
from contextlib import nullcontext
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

from ombro.slots import NoSlot

import httpx


class ModelError(Exception):
    def __init__(self, message: str, *, timed_out: bool = False, status: int | None = None):
        super().__init__(message)
        self.timed_out = timed_out
        self.status = status
        self.lost_attempts = 0  # attempts that timed out: the provider may have done (and billed) them


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict | None  # None when the model sent arguments that are not a JSON object
    raw_arguments: str = ""


@dataclass
class Usage:
    input_tokens: int
    output_tokens: int
    estimated: bool = False
    cached_input: int = 0  # of input_tokens, how many the provider served from its cache
    reasoning: int = 0  # of output_tokens, how many the model spent thinking before it answered
    reasoning_estimated: bool = False  # counted from the thinking text, the provider gave no figure


@dataclass
class ModelReply:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=lambda: Usage(0, 0, True))
    finish_reason: str | None = None
    lost_attempts: int = 0  # earlier attempts at this call that timed out and were tried again
    cut_off: bool = False  # it reached the output limit, so its text or a tool call is incomplete
    # The reply as the provider sent it, for a provider that needs it back exactly (Anthropic's thinking
    # blocks). Kept on the message under "_blocks"; other providers never see keys that start with "_".
    blocks: list[dict[str, Any]] | None = None
    items: list[dict[str, Any]] | None = None  # the same for OpenAI's Responses API (the ChatGPT plan): "_items"

    def as_message(self) -> dict[str, Any]:
        msg: dict[str, Any] = {"role": "assistant", "content": self.content if self.content is not None else ""}
        if self.blocks:
            msg["_blocks"] = self.blocks
        if self.items:
            msg["_items"] = self.items
        if self.tool_calls:
            msg["content"] = self.content
            msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": tc.raw_arguments or json.dumps(tc.arguments or {})},
                }
                for tc in self.tool_calls
            ]
        return msg


@dataclass
class Delta:
    """A piece of a reply as it streams in, for whoever watches a call live.

    kind: "thinking" (the model's thinking, or a provider's summary of it), "text" (the reply),
    "tool" (a tool call taking shape: `name` once known, `text` a fragment of its arguments), or
    "restart" (the call is being tried again: forget what came so far). `out_tokens` is a running
    estimate of this call's output tokens, from the characters received; usage settles it after."""

    kind: str
    text: str = ""
    name: str = ""
    out_tokens: int = 0


OnDelta = Callable[[Delta], None]
LIVE_CHARS_PER_TOKEN = 4  # for the live count only; the figure that's recorded comes from usage


class Live:
    """Hands a call's pieces to its watcher, keeping the running count. A watcher that fails never
    stops the call."""

    def __init__(self, on_delta: OnDelta | None):
        self.on_delta = on_delta
        self.chars = 0

    def send(self, kind: str, text: str = "", name: str = "") -> None:
        self.chars += len(text)
        if self.on_delta is None or (not text and not name and kind != "restart"):
            return
        try:
            self.on_delta(Delta(kind, text, name, self.chars // LIVE_CHARS_PER_TOKEN))
        except Exception:  # noqa: BLE001 - a watcher's mistake is not the call's
            pass

    def restart(self) -> None:
        self.chars = 0
        self.send("restart")


class StreamBroken(ModelError):
    """A stream that stopped or failed before its reply was whole: the call is tried again."""


def sse_events(lines, deadline: float | None = None):
    """(event name, data text) for each server-sent event in a stream of lines. Comments
    (keep-alives) and empty events are skipped. Raises a timeout ModelError if the call's
    deadline passes while the stream is still coming."""
    name, data = "", []
    for raw in lines:
        if deadline is not None and time.monotonic() > deadline:
            raise ModelError("the model call ran out of time", timed_out=True)
        line = raw.rstrip("\r")
        if not line:
            if data:
                yield name, "\n".join(data)
            name, data = "", []
            continue
        if line.startswith(":"):
            continue
        field_name, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field_name == "event":
            name = value
        elif field_name == "data":
            data.append(value)
    if data:
        yield name, "\n".join(data)


def is_event_stream(resp: httpx.Response) -> bool:
    return "text/event-stream" in (resp.headers.get("content-type") or "").lower()


class ChatClient(Protocol):
    def complete(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None,
        max_output_tokens: int,
        timeout: float,
        on_delta: OnDelta | None = None,
    ) -> ModelReply: ...


def estimate_tokens(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None) -> int:
    """A deliberately generous estimate of input tokens, used before a call."""
    chars = len(json.dumps(public(messages), ensure_ascii=False))  # kept blocks repeat what's there, signed
    if tools:
        chars += len(json.dumps(tools, ensure_ascii=False))
    return chars // 3 + 16


def parse_tool_arguments(raw: Any) -> dict | None:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


RETRYABLE = {408, 409, 429, 500, 502, 503, 504, 529}  # 529: Anthropic is overloaded
BUSY_RETRIES = 6  # tries again when a provider is busy (429, or OpenRouter's in-flight 402), up to the call's time
BUSY_MAX_PAUSE = 60.0
_IN_FLIGHT = ("in-flight", "in_flight", "in flight")


THINKING_KEYS = ("reasoning_effort", "reasoning", "thinking")
# An endpoint's refusal of a field it doesn't take, or of a value it doesn't know.
_REFUSED_FIELD = re.compile(
    r"reason|think|effort|unrecogni[sz]ed|unknown|extra|not permitted|not allowed|"
    r"unsupported|not supported|invalid param",
    re.IGNORECASE,
)


def busy_wait(resp: httpx.Response, detail: str) -> float | None:
    """Seconds the provider asks Ombro to wait before trying again when it is busy rather than refusing the
    request: 429 (too many requests), 529 (overloaded) and OpenRouter's 402 for credit held by requests still in
    flight. 0 when it gives no Retry-After; None when this is not that kind of refusal."""
    status = resp.status_code
    if status == 402:
        low = (detail + " " + resp.text[:2000]).lower()
        if not any(w in low for w in _IN_FLIGHT):
            return None  # out of credit: trying again will not help
    elif status not in (429, 529):
        return None
    try:
        return max(0.0, min(float(resp.headers.get("retry-after") or 0), BUSY_MAX_PAUSE))
    except ValueError:
        return 0.0


def busy_pause(wait: float, busy: int) -> float:
    """How long to wait before the `busy`th try again: what the provider asked, or a growing pause, with a little
    jitter so calls that were turned away together don't come back together."""
    return max(wait, min(BUSY_MAX_PAUSE, 2.0**busy)) + random.uniform(0, 0.5)


def no_slot_error(host: str) -> ModelError:
    return ModelError(
        f"every connection Ombro allows to {host} stayed busy until the model call ran out of time", timed_out=True
    )


def public(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Messages without Ombro's own keys (those that start with "_"), for a provider."""
    return [
        {k: v for k, v in m.items() if not k.startswith("_")} if any(k.startswith("_") for k in m) else m
        for m in messages
    ]


_RANGE = re.compile(r"\[\s*\d+\s*,\s*(\d{3,7})\s*\]|max_tokens:\s*\d+\s*>\s*(\d{3,7})")
_AT_MOST = re.compile(
    r"(?:<=|less than or equal to|at most|no more than|maximum(?: value)?(?: of| is)?|up to|"
    r"must not exceed|cannot exceed|exceeds?(?: the)?(?: maximum| limit)?(?: of)?)"
    r"\s*:?\s*`?(\d{3,7})"
)


def allowed_max_tokens(text: str) -> int | None:
    """The most output tokens an endpoint says it allows, from its refusal of max_tokens."""
    low = (text or "").lower()
    if not re.search(r"max_(?:completion_)?tokens|output tokens|max tokens|completion tokens", low):
        return None
    m = _RANGE.search(low) or _AT_MOST.search(low)
    n = int(next(g for g in m.groups() if g)) if m else 0
    return n if n >= 256 else None


class OpenAICompatibleClient:
    """POSTs to {endpoint}/chat/completions. The key is fetched on every call."""

    def __init__(
        self,
        endpoint: str,
        model: str,
        key_getter: Callable[[], str | None],
        *,
        key_required: bool = True,
        transport: httpx.BaseTransport | None = None,
        retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        reasoning_effort: str | None = None,
        slots=None,
        thinking: str | None = None,
    ):
        self.url = endpoint.rstrip("/") + "/chat/completions"
        self.slots = slots  # ombro.slots.ProviderSlots: how many calls may be in flight to this provider at once
        self.host = urlparse(endpoint).netloc or endpoint
        self.model = model
        self.key_getter = key_getter
        self.key_required = key_required
        self.transport = transport
        self.retries = retries
        self.sleep = sleep
        self.learned_max: int | None = None  # the most the endpoint allows per reply, learned from its refusal
        # How hard a thinking model thinks, from models.md. An endpoint that refuses the field gets calls without it.
        self.reasoning_effort = reasoning_effort  # a provider's own word, sent as it is
        self.thinking = thinking  # else a level (ombro.thinking), sent in the form this endpoint takes
        self.endpoint = endpoint
        self.effort_refused = False
        # OpenRouter serves Claude without caching unless the request asks for it; with it, each step of a job
        # reads the steps before it at a small part of the price. One session id per client keeps the calls on the same
        # provider behind OpenRouter, where the cache is.
        self.openrouter = is_openrouter(endpoint)
        self.cache = self.openrouter and is_claude_model(model)
        self.session_id = uuid.uuid4().hex if self.openrouter else None
        # Streaming: an endpoint that refuses stream_options (usage at the end of a stream) is called without
        # it, and one that refuses to stream at all is called without streaming. Both are remembered.
        self.usage_option_refused = False
        self.stream_refused = False

    def complete(self, messages, *, tools=None, max_output_tokens, timeout, on_delta=None) -> ModelReply:
        key = self.key_getter()
        if self.key_required and not key:
            raise ModelError("no API key is set for this model; run `ombro init` or set it with `ombro keys set`")
        if self.learned_max:
            max_output_tokens = min(int(max_output_tokens), self.learned_max)
        body: dict[str, Any] = {"model": self.model, "messages": public(messages), "max_tokens": int(max_output_tokens)}
        if not self.stream_refused:
            body["stream"] = True
            if not self.usage_option_refused:
                body["stream_options"] = {"include_usage": True}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        if not self.effort_refused:
            body.update(self._thinking_fields(self.thinking))
        if self.cache:
            body["cache_control"] = {"type": "ephemeral"}  # the conversation so far: tools, system and messages
        if self.session_id:
            body["session_id"] = self.session_id
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"

        deadline = time.monotonic() + timeout
        attempt = 0
        busy = 0
        lost = 0
        tried: set[str] = set()
        live = Live(on_delta)
        started = False  # a stream began: a retry tells the watcher to start over
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                err = ModelError("the model call ran out of time", timed_out=True)
                err.lost_attempts = lost
                raise err
            retryable = False
            reply = None
            begun = False  # this attempt's stream began
            try:
                with (
                    self.slots.hold(deadline) if self.slots else nullcontext(),
                    httpx.Client(
                        transport=self.transport,
                        timeout=httpx.Timeout(max(0.1, deadline - time.monotonic()), connect=min(remaining, 15.0)),
                    ) as http,
                    http.stream("POST", self.url, json=body, headers=headers) as resp,
                ):
                    if resp.status_code == 200:
                        if started:
                            live.restart()
                        started = begun = True
                        if is_event_stream(resp):
                            reply = self._read_stream(resp.iter_lines(), live, deadline, key)
                        else:
                            resp.read()
                            reply = self._parse(resp, key)
                    else:
                        resp.read()
            except NoSlot:
                err = no_slot_error(self.host)
                err.lost_attempts = lost
                raise err from None
            except httpx.TimeoutException:
                err = ModelError("the model call ran out of time", timed_out=True)
                retryable = True
                lost += 1  # it may have reached the model and been billed, with no usage to show
            except StreamBroken as e:
                err, retryable = e, True
                lost += 1  # the provider may have billed what it sent before it stopped
            except ModelError as e:  # the call's time ran out while the reply was still coming
                e.lost_attempts = lost + 1
                raise
            except httpx.HTTPError as e:
                err = ModelError(f"could not reach {self.host}: {type(e).__name__}")
                retryable = True
                if begun:
                    lost += 1  # the connection dropped mid-stream, after the provider had begun
            else:
                if reply is not None:
                    reply.lost_attempts = lost
                    return reply
                detail = self._error_text(resp, key)
                if resp.status_code in (400, 422) and "stream" in detail.lower() and "stream" in body:
                    # The endpoint won't take part of the streaming request: first the usage option, then streaming.
                    if "stream_options" in body and not self.usage_option_refused:
                        self.usage_option_refused = True
                        del body["stream_options"]
                    else:
                        self.stream_refused = True
                        body.pop("stream", None)
                        body.pop("stream_options", None)
                    continue
                allowed = allowed_max_tokens(detail) if resp.status_code in (400, 422) else None
                if allowed and allowed < body["max_tokens"] and not self.learned_max:
                    # The endpoint allows fewer output tokens than asked: use its maximum from now on.
                    self.learned_max = allowed
                    body["max_tokens"] = allowed
                    continue
                sent = [k for k in THINKING_KEYS if k in body]
                if resp.status_code in (400, 422) and sent and _REFUSED_FIELD.search(detail):
                    for k in sent:
                        del body[k]
                    if self.thinking == "off" and not self.reasoning_effort and "low" not in tried:
                        # A model that must think (OpenRouter's "mandatory" reasoning): the least it takes.
                        tried.add("low")
                        self.thinking = "low"
                        body.update(self._thinking_fields("low"))
                        continue
                    # The endpoint does not take these fields (or not this value): carry on without them.
                    self.effort_refused = True
                    continue
                err = ModelError(f"{self.host} returned HTTP {resp.status_code}: {detail}", status=resp.status_code)
                wait = busy_wait(resp, detail)
                if wait is not None and busy < BUSY_RETRIES:
                    busy += 1
                    if resp.status_code == 402 and body["max_tokens"] > 8192:
                        body["max_tokens"] = max(8192, body["max_tokens"] // 2)  # a smaller reservation of credit
                    pause = busy_pause(wait, busy)
                    if pause < deadline - time.monotonic() - 1:
                        self.sleep(pause)
                        continue
                retryable = resp.status_code in RETRYABLE and wait is None
            if not retryable or attempt >= self.retries:
                err.lost_attempts = lost
                raise err
            attempt += 1
            pause = min(2.0**attempt, max(0.0, deadline - time.monotonic() - 1))
            if pause > 0:
                self.sleep(pause)

    def _thinking_fields(self, level: str | None) -> dict[str, Any]:
        from ombro.thinking import openai_fields

        if self.reasoning_effort:
            if self.openrouter:
                return {"reasoning": {"effort": self.reasoning_effort}}  # OpenRouter's form of reasoning_effort
            return {"reasoning_effort": self.reasoning_effort}
        return openai_fields(level, self.endpoint, self.model)

    def context_tokens(self, timeout: float = 10.0) -> int | None:
        """How many tokens this model reads at once, where the provider says: in its model list (OpenRouter,
        Groq, Mistral, Together and others), or for Google, in Gemini's own API. None if it doesn't say."""
        from ombro.context import from_model_entry

        key = self.key_getter()
        try:
            with httpx.Client(transport=self.transport, timeout=httpx.Timeout(timeout)) as http:
                if (urlparse(self.endpoint).hostname or "").lower() == "generativelanguage.googleapis.com":
                    name = self.model.removeprefix("models/")
                    resp = http.get(
                        f"https://generativelanguage.googleapis.com/v1beta/models/{name}",
                        headers={"x-goog-api-key": key} if key else {},
                    )
                    n = resp.json().get("inputTokenLimit") if resp.status_code == 200 else None
                    return n if isinstance(n, int) and not isinstance(n, bool) and n >= 1000 else None
                headers = {"Authorization": f"Bearer {key}"} if key else {}
                resp = http.get(self.url.removesuffix("/chat/completions") + "/models", headers=headers)
                if resp.status_code != 200:
                    return None
                data = resp.json()
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        entries = data.get("data") if isinstance(data, dict) else data
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and entry.get("id") == self.model:
                return from_model_entry(entry)
        return None

    def list_models(self, timeout: float = 20.0) -> list[str]:
        """The models this endpoint offers to this key (GET {endpoint}/models), sorted.
        Raises ModelError if the endpoint does not say."""
        key = self.key_getter()
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        url = self.url.removesuffix("/chat/completions") + "/models"
        try:
            with httpx.Client(transport=self.transport, timeout=httpx.Timeout(timeout)) as http:
                resp = http.get(url, headers=headers)
        except httpx.HTTPError as e:
            raise ModelError(f"could not reach {self.host}: {type(e).__name__}") from None
        if resp.status_code != 200:
            raise ModelError(
                f"{self.host} returned HTTP {resp.status_code}: {self._error_text(resp, key)}", status=resp.status_code
            )
        try:
            data = resp.json().get("data")
            ids = sorted({str(m["id"]) for m in data if isinstance(m, dict) and m.get("id")})
        except (ValueError, AttributeError, TypeError):
            raise ModelError(f"{self.host} sent a model list Ombro could not read") from None
        if not ids:
            raise ModelError(f"{self.host} listed no models")
        return ids

    @staticmethod
    def _scrub(text: str, key: str | None) -> str:
        if key:
            text = text.replace(key, "***")
        return text

    def _error_text(self, resp: httpx.Response, key: str | None) -> str:
        try:
            data = resp.json()
            err = data.get("error", data) if isinstance(data, dict) else data
            msg = err.get("message") if isinstance(err, dict) else str(err)
        except ValueError:
            msg = resp.text
        return self._scrub(str(msg or "no detail"), key)[:300]

    def _read_stream(self, lines, live: Live, deadline: float, key: str | None) -> ModelReply:
        """A /chat/completions stream read to its end, as the same reply the JSON path gives."""
        texts: list[str] = []
        thinking: list[str] = []
        calls: dict[int, dict[str, Any]] = {}  # by index: id, name, arguments so far
        usage: dict[str, Any] = {}
        finish = None
        done = False
        for _, data in sse_events(lines, deadline):
            if data.strip() == "[DONE]":
                done = True
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            if not isinstance(chunk, dict):
                continue
            if chunk.get("error"):
                err = chunk["error"]
                msg = err.get("message") if isinstance(err, dict) else str(err)
                raise StreamBroken(f"{self.host} stopped its reply: {self._scrub(str(msg or 'no detail'), key)[:300]}")
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
            for choice in chunk.get("choices") or []:
                if not isinstance(choice, dict):
                    continue
                delta = choice.get("delta") or {}
                thought = delta.get("reasoning_content") or delta.get("reasoning")
                if isinstance(thought, str) and thought:
                    thinking.append(thought)
                    live.send("thinking", thought)
                if isinstance(delta.get("content"), str) and delta["content"]:
                    texts.append(delta["content"])
                    live.send("text", delta["content"])
                for j, tc in enumerate(delta.get("tool_calls") or []):
                    if not isinstance(tc, dict):
                        continue
                    i = tc.get("index") if isinstance(tc.get("index"), int) else j
                    entry = calls.setdefault(i, {"id": "", "name": "", "arguments": ""})
                    fn = tc.get("function") or {}
                    if tc.get("id"):
                        entry["id"] = str(tc["id"])
                    if fn.get("name"):
                        entry["name"] += str(fn["name"])
                        live.send("tool", name=entry["name"])
                    if fn.get("arguments"):
                        part = fn["arguments"] if isinstance(fn["arguments"], str) else json.dumps(fn["arguments"])
                        entry["arguments"] += part
                        live.send("tool", part, entry["name"])
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
        if not done and finish is None:
            raise StreamBroken(f"{self.host}'s reply stopped before it finished", status=502)
        msg = {
            "content": "".join(texts) or None,
            "reasoning_content": "".join(thinking) or None,
            "tool_calls": [
                {"id": c["id"] or f"call_{i}", "function": {"name": c["name"], "arguments": c["arguments"]}}
                for i, c in sorted(calls.items())
            ],
        }
        return self._reply(msg, usage, finish)

    def _parse(self, resp: httpx.Response, key: str | None) -> ModelReply:
        try:
            data = resp.json()
            choice = data["choices"][0]
            msg = choice["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise ModelError(f"{self.host} sent a reply Ombro could not read") from None
        return OpenAICompatibleClient._reply(msg, data.get("usage") or {}, choice.get("finish_reason"))

    @staticmethod
    def _reply(msg: dict[str, Any], usage: dict[str, Any], finish: str | None) -> ModelReply:
        calls = []
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function") or {}
            raw = fn.get("arguments")
            raw_s = raw if isinstance(raw, str) else json.dumps(raw or {})
            calls.append(
                ToolCall(
                    id=tc.get("id") or f"call_{i}",
                    name=str(fn.get("name") or ""),
                    arguments=parse_tool_arguments(raw),
                    raw_arguments=raw_s,
                )
            )
        content = msg.get("content")
        if usage.get("prompt_tokens") is not None:
            # DeepSeek says prompt_cache_hit_tokens; OpenAI (and those like it) prompt_tokens_details.cached_tokens.
            details = usage.get("prompt_tokens_details") or {}
            cached = (
                usage.get("prompt_cache_hit_tokens")
                or (details.get("cached_tokens") if isinstance(details, dict) else 0)
                or 0
            )
            u = Usage(
                int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0), cached_input=int(cached)
            )
            # Thinking: OpenAI and DeepSeek say completion_tokens_details.reasoning_tokens; failing that, a
            # reasoning_content (or reasoning) text is counted roughly, as estimate_tokens counts.
            out_details = usage.get("completion_tokens_details") or {}
            thought = out_details.get("reasoning_tokens") if isinstance(out_details, dict) else None
            if thought:
                u.reasoning = int(thought)
            else:
                text = msg.get("reasoning_content") or msg.get("reasoning")
                if isinstance(text, str) and text:
                    u.reasoning, u.reasoning_estimated = min(len(text) // 3 + 1, u.output_tokens), True
        else:
            thought_text = msg.get("reasoning_content") or msg.get("reasoning")
            thought_chars = len(thought_text) if isinstance(thought_text, str) else 0
            out_chars = len(content or "") + sum(len(c.raw_arguments) for c in calls) + thought_chars
            u = Usage(0, out_chars // 3 + 1, estimated=True)
            if thought_chars:
                u.reasoning, u.reasoning_estimated = thought_chars // 3 + 1, True
        return ModelReply(content=content, tool_calls=calls, usage=u, finish_reason=finish)


ANTHROPIC_ENDPOINT = "https://api.anthropic.com/v1"


def is_anthropic(endpoint: str | None) -> bool:
    """Anthropic's own address: its models go through its own API, not the OpenAI-compatible one."""
    return (urlparse(endpoint or "").hostname or "").lower() == "api.anthropic.com"


def is_openrouter(endpoint: str | None) -> bool:
    host = (urlparse(endpoint or "").hostname or "").lower()
    return host == "openrouter.ai" or host.endswith(".openrouter.ai")


def is_claude_model(model: str | None) -> bool:
    """A Claude model as an OpenAI-compatible router names it (anthropic/claude-opus-5.5, ~anthropic/...)."""
    m = (model or "").lower().lstrip("~")
    return m.startswith("anthropic/") or m.startswith("claude-")


def api_for(endpoint: str | None) -> str:
    """The `api:` a new models.md entry for this address gets."""
    return "anthropic" if is_anthropic(endpoint) else "openai"


def make_client(spec, home) -> ChatClient:
    """Build the client for a ModelSpec from models.md."""
    from ombro import keys
    from ombro.fake import ScriptedClient

    if spec.api == "fake":
        return ScriptedClient.shared(spec.script, base=home.root)
    key_name = spec.key
    from ombro import thinking as thinking_mod

    level, raw = thinking_mod.for_spec(spec, home)
    if spec.api == "chatgpt":
        from ombro.chatgpt import Session
        from ombro.responses_client import ChatGPTClient

        return ChatGPTClient(spec.model, Session(home), effort=raw or thinking_mod.responses_effort(level))
    if spec.api == "anthropic" or (spec.api == "openai" and is_anthropic(spec.endpoint)):
        from ombro.anthropic_client import AnthropicClient

        endpoint = spec.endpoint or ANTHROPIC_ENDPOINT
        return AnthropicClient(
            endpoint,
            spec.model,
            (lambda: keys.get_key(home, key_name)) if key_name else (lambda: None),
            effort=raw,
            thinking=level,
            slots=_slots(home, endpoint, spec),
        )
    return OpenAICompatibleClient(
        spec.endpoint,
        spec.model,
        (lambda: keys.get_key(home, key_name)) if key_name else (lambda: None),
        key_required=bool(key_name),
        reasoning_effort=raw,
        thinking=level,
        slots=_slots(home, spec.endpoint, spec),
    )


def _slots(home, endpoint: str | None, spec):
    """The calls in flight to this provider at once, for every Ombro process in the home: `max_concurrent` in
    models.md, or a few. None for an address that isn't a provider's (a local model)."""
    from ombro.slots import for_provider

    host = (urlparse(endpoint or "").hostname or "").lower()
    if not host or host in ("localhost", "127.0.0.1", "::1") or home is None:
        return None
    return for_provider(home, host, getattr(spec, "max_concurrent", None))
