"""Streaming: every model call streams, a watcher sees the reply arrive, and the app gets it live
(never logged). Recorded-shape streams, mock transports and the fake model; no network."""

from __future__ import annotations

import json
import time

import httpx
import pytest

from ombro import fake
from ombro.anthropic_client import AnthropicClient
from ombro.client import Delta, OpenAICompatibleClient
from ombro.fake import ScriptedClient
from ombro.livecall import Watch, facts, job_now, job_now_writer
from ombro.ui import Live

KEY = "sk-test-INVENTED-streaming"
HI = [{"role": "user", "content": "hi"}]


def sse(events: list, *, done: bool = True, named: bool = False) -> httpx.Response:
    """A server-sent event stream: each event a dict (sent as JSON) or a raw line (a comment)."""
    lines = []
    for ev in events:
        if isinstance(ev, str):
            lines.append(ev + "\n")
            continue
        if named:
            lines.append(f"event: {ev['type']}\n")
        lines.append(f"data: {json.dumps(ev)}\n\n")
    if done:
        lines.append("data: [DONE]\n\n")
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, content="".join(lines).encode())


def chunk(**delta) -> dict:
    finish = delta.pop("finish", None)
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def openai(handler, **kw) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(
        "https://models.invalid/v1",
        "m",
        lambda: KEY,
        transport=httpx.MockTransport(handler),
        sleep=lambda s: None,
        **kw,
    )


@pytest.fixture
def chat_with_now(home, monkeypatch):
    """A chat with the fake model, collecting what it shows live (ui.now)."""
    from test_chat import ChatSession
    from ombro.ui import ConsoleUI

    nows: list = []
    monkeypatch.setattr(ConsoleUI, "now", lambda self, e: nows.append(e))

    def run(script, answers):
        s = ChatSession(home)
        s(script, answers)
        return nows, s.output

    return run


# -- OpenAI-compatible endpoints ---------------------------------------------------------------


def test_a_deepseek_stream_comes_back_as_the_same_reply_and_the_watcher_sees_it_arrive():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return sse(
            [
                ": keep-alive",
                chunk(role="assistant", content=""),
                chunk(reasoning_content="Weighing the "),
                chunk(reasoning_content="venues first."),
                chunk(content="Try "),
                chunk(content="the Corner Room.", finish="stop"),
                {
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 50,
                        "completion_tokens": 40,
                        "prompt_cache_hit_tokens": 10,
                        "completion_tokens_details": {"reasoning_tokens": 25},
                    },
                },
            ]
        )

    seen: list[Delta] = []
    reply = openai(handler).complete(HI, tools=None, max_output_tokens=100, timeout=5, on_delta=seen.append)
    assert sent[0]["stream"] is True and sent[0]["stream_options"] == {"include_usage": True}
    assert reply.content == "Try the Corner Room."
    assert (reply.usage.input_tokens, reply.usage.output_tokens, reply.usage.cached_input) == (50, 40, 10)
    assert reply.usage.reasoning == 25 and not reply.usage.estimated
    assert [(d.kind, d.text) for d in seen] == [
        ("thinking", "Weighing the "),
        ("thinking", "venues first."),
        ("text", "Try "),
        ("text", "the Corner Room."),
    ]
    assert seen[-1].out_tokens == len("Weighing the venues first.Try the Corner Room.") // 4


def test_tool_calls_are_put_together_from_their_fragments():
    def handler(request):
        return sse(
            [
                chunk(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "web__search", "arguments": ""}}]),
                chunk(tool_calls=[{"index": 0, "function": {"arguments": '{"query": '}}]),
                chunk(tool_calls=[{"index": 0, "function": {"arguments": '"loaves"}'}}]),
                chunk(tool_calls=[{"index": 1, "id": "c2", "function": {"name": "memory__search", "arguments": "{}"}}]),
                chunk(finish="tool_calls"),
            ],
            done=False,  # some endpoints end with the finish reason alone
        )

    seen: list[Delta] = []
    reply = openai(handler).complete(
        HI, tools=[{"type": "function"}], max_output_tokens=100, timeout=5, on_delta=seen.append
    )
    assert [(c.id, c.name, c.arguments) for c in reply.tool_calls] == [
        ("c1", "web__search", {"query": "loaves"}),
        ("c2", "memory__search", {}),
    ]
    assert reply.content is None and reply.usage.estimated  # no usage in the stream: estimated, as before
    assert {d.name for d in seen if d.kind == "tool"} == {"web__search", "memory__search"}


def test_a_stream_that_stops_short_is_tried_again_and_the_watcher_starts_over():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return sse([chunk(content="Half a")], done=False)
        return sse([chunk(content="Whole reply.", finish="stop")])

    seen: list[Delta] = []
    reply = openai(handler).complete(HI, tools=None, max_output_tokens=100, timeout=5, on_delta=seen.append)
    assert reply.content == "Whole reply." and reply.lost_attempts == 1
    assert [d.kind for d in seen] == ["text", "restart", "text"]


def test_an_error_inside_the_stream_is_tried_again():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return sse([chunk(content="Hel"), {"error": {"message": "provider went away"}}], done=False)
        return sse([chunk(content="Hello.", finish="stop")])

    assert openai(handler).complete(HI, tools=None, max_output_tokens=100, timeout=5).content == "Hello."


def test_an_endpoint_that_refuses_stream_options_then_streaming_is_called_without_them_from_then_on():
    sent = []

    def handler(request):
        body = json.loads(request.content)
        sent.append(body)
        if "stream_options" in body:
            return httpx.Response(400, json={"error": {"message": "Unrecognized request argument: stream_options"}})
        if body.get("stream"):
            return httpx.Response(400, json={"error": {"message": "stream is not supported"}})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Plain."}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2},
            },
        )

    c = openai(handler)
    assert c.complete(HI, tools=None, max_output_tokens=100, timeout=5).content == "Plain."
    assert c.complete(HI, tools=None, max_output_tokens=100, timeout=5).content == "Plain."
    assert len(sent) == 4 and "stream" not in sent[-1]  # learned once: the second call goes straight through


def test_thinking_text_with_no_usage_is_counted_as_thinking():
    def handler(request):
        return sse([chunk(reasoning_content="x" * 300), chunk(content="Done.", finish="stop")])

    reply = openai(handler).complete(HI, tools=None, max_output_tokens=500, timeout=5)
    assert reply.usage.estimated and reply.usage.reasoning_estimated and reply.usage.reasoning == 101


def test_a_watcher_that_fails_never_stops_the_call():
    def handler(request):
        return sse([chunk(content="Fine.", finish="stop")])

    def broken(d):
        raise RuntimeError("the window went away")

    assert openai(handler).complete(HI, tools=None, max_output_tokens=10, timeout=5, on_delta=broken).content == "Fine."


# -- Anthropic ---------------------------------------------------------------------------------


def anthropic_stream(events) -> httpx.Response:
    return sse(events, done=False, named=True)


def test_an_anthropic_stream_keeps_thinking_and_its_signature_exactly():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return anthropic_stream(
            [
                {
                    "type": "message_start",
                    "message": {
                        "id": "msg_1",
                        "content": [],
                        "usage": {"input_tokens": 90, "cache_read_input_tokens": 10, "output_tokens": 1},
                    },
                },
                {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "thinking", "thinking": "", "signature": ""},
                },
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "thinking_delta", "thinking": "Checking the "},
                },
                {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "bakery."}},
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "signature_delta", "signature": "SIG-INVENTED"},
                },
                {"type": "content_block_stop", "index": 0},
                {"type": "ping"},
                {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
                {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Looking it up."}},
                {"type": "content_block_stop", "index": 1},
                {
                    "type": "content_block_start",
                    "index": 2,
                    "content_block": {"type": "tool_use", "id": "tu_1", "name": "web__search", "input": {}},
                },
                {
                    "type": "content_block_delta",
                    "index": 2,
                    "delta": {"type": "input_json_delta", "partial_json": '{"query"'},
                },
                {
                    "type": "content_block_delta",
                    "index": 2,
                    "delta": {"type": "input_json_delta", "partial_json": ': "rye"}'},
                },
                {"type": "content_block_stop", "index": 2},
                {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 60}},
                {"type": "message_stop"},
            ]
        )

    seen: list[Delta] = []
    c = AnthropicClient(
        "https://api.anthropic.com/v1", "claude-opus-5-5", lambda: KEY, transport=httpx.MockTransport(handler)
    )
    reply = c.complete(
        HI,
        tools=[{"type": "function", "function": {"name": "web__search"}}],
        max_output_tokens=500,
        timeout=5,
        on_delta=seen.append,
    )
    assert sent[0]["stream"] is True
    assert reply.content == "Looking it up." and reply.finish_reason == "tool_calls"
    assert [(t.id, t.name, t.arguments) for t in reply.tool_calls] == [("tu_1", "web__search", {"query": "rye"})]
    assert reply.blocks[0] == {"type": "thinking", "thinking": "Checking the bakery.", "signature": "SIG-INVENTED"}
    assert reply.blocks[2]["input"] == {"query": "rye"}
    assert (reply.usage.input_tokens, reply.usage.output_tokens, reply.usage.cached_input) == (100, 60, 10)
    assert [d.kind for d in seen] == ["thinking", "thinking", "text", "tool", "tool", "tool"]


def test_an_anthropic_error_mid_stream_is_tried_again():
    calls = []

    def handler(request):
        calls.append(1)
        start = {"type": "message_start", "message": {"content": [], "usage": {"input_tokens": 5, "output_tokens": 1}}}
        if len(calls) == 1:
            return anthropic_stream(
                [start, {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}]
            )
        return anthropic_stream(
            [
                start,
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": "Hello."}},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 3}},
                {"type": "message_stop"},
            ]
        )

    c = AnthropicClient(
        "https://api.anthropic.com/v1",
        "claude-opus-5-5",
        lambda: KEY,
        transport=httpx.MockTransport(handler),
        sleep=lambda s: None,
    )
    reply = c.complete(HI, tools=None, max_output_tokens=50, timeout=5)
    assert reply.content == "Hello." and reply.lost_attempts == 1 and reply.blocks is None


# -- the live view ---------------------------------------------------------------------------------


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_the_watch_sends_phase_changes_at_once_and_text_a_few_times_a_second():
    sent: list = []
    clock = Clock()
    w = Watch(sent.append, clock=clock, wall=lambda: 1000.0)
    w.call_started()
    w.delta(Delta("thinking", "Hmm", out_tokens=1))
    w.delta(Delta("thinking", " more", out_tokens=2))  # same phase, too soon: kept, not sent
    clock.t = 0.5
    w.delta(Delta("text", "Hello", out_tokens=3))
    assert [e.phase for e in sent] == ["thinking", "writing"]
    assert sent[-1].text == "Hello" and sent[-1].thinking == "Hmm more" and sent[-1].estimated
    n = len(sent)
    w.call_ended(40)  # the reply comes next: nothing sent, the draft stays for it
    assert len(sent) == n
    w.tool_running("web__search", '{"query": "rye"}')
    assert sent[-1].phase == "tool" and sent[-1].text == "" and sent[-1].tokens == 40 and not sent[-1].estimated
    w.end()
    assert sent[-1] is None
    w.delta(Delta("text", "late"))
    assert sent[-1] is None


def test_facts_give_the_timer_and_tokens():
    live = Live(phase="thinking", started=1000.0, tokens=1420, estimated=True)
    assert facts(live, wall=1023.0) == "23s · ~1.4k tokens"
    assert facts(Live(phase="waiting", started=1000.0), wall=1075.0) == "1m 15s"


def test_a_job_step_writes_now_json_and_removes_it(tmp_path):
    send = job_now_writer(tmp_path, "researcher", every=0)
    send(Live(phase="thinking", started=1.0, thinking="Reading the brief"))
    assert job_now(tmp_path)["role"] == "researcher" and job_now(tmp_path)["thinking"] == "Reading the brief"
    send(None)
    assert job_now(tmp_path) is None


def test_the_fake_model_streams_for_a_watcher():
    seen: list[Delta] = []
    ScriptedClient([{"thinking": "Let me see", "content": "Two words"}]).complete(
        HI, tools=None, max_output_tokens=50, timeout=5, on_delta=seen.append
    )
    assert "".join(d.text for d in seen if d.kind == "thinking").strip() == "Let me see"
    assert "".join(d.text for d in seen if d.kind == "text").strip() == "Two words"


def test_serve_sends_the_live_view_to_windows_but_never_logs_it(home):
    from conftest import use_fake_tools
    from ombro.serve.live import Relay, Sessions

    use_fake_tools(home)
    relay = Relay()
    heard: list[dict] = []
    relay.listeners.append(heard.append)
    client = ScriptedClient([{"thinking": "Thinking it over", "content": "Here you are."}])
    sessions = Sessions(home, relay, client_factory=lambda spec: client, titles=False)
    s = sessions.new()
    s.input("Hello")
    for _ in range(200):
        if s.state == "idle" and any(m.get("type") == "event" and m["event"]["type"] == "lead" for m in s.log):
            break
        time.sleep(0.02)
    live = [m for m in heard if m["type"] == "live"]
    assert live and any((m["live"] or {}).get("text", "").startswith("Here") for m in live)
    assert live[-1]["live"] is None  # cleared once the turn is over
    assert not any(m["type"] == "live" for m in s.log) and s.describe()["now"] is None
    assert any(
        m.get("type") == "event" and m["event"] == {"type": "lead", "text": "Here you are.", "asks": False}
        for m in s.log
    )
    sessions.close_all()


def test_a_window_hears_the_live_view_of_the_sessions_it_follows():
    from ombro.serve.live import Client

    c = Client()
    c.seen["s1"] = 5
    c.offer({"type": "live", "session": "s1", "live": None})
    c.offer({"type": "live", "session": "other", "live": None})
    assert c.queue.qsize() == 1 and c.seen["s1"] == 5


def test_a_chat_shows_the_reply_streaming_in(chat_with_now):
    nows, said = chat_with_now([fake.say("Fresh bread is at the corner.")], ["Where is bread?"])
    assert any(n is not None and n.text.startswith("Fresh") for n in nows) and nows[-1] is None
    assert "Fresh bread is at the corner." in said


# -- the line, in words ----------------------------------------------------------------------------


def test_a_few_words_from_the_latest_thinking():
    from ombro.livecall import phrase

    assert phrase("We need answer one sentence: why does bread go stale? Need explain") == "Why does bread go stale"
    assert phrase("**Checking the venue** for groups.") == "Checking the venue for groups"
    assert phrase("Okay, so the user wants a list of bakeries open on Sunday near the river") == (
        "The user wants a list of bakeries open…"
    )
    assert phrase("Hmm") == "" and phrase("") == ""


def test_what_each_tool_does_in_words():
    from ombro.livecall import tool_line

    assert tool_line("web__search", '{"query": "rye bread Lisbon"}') == "Searching the web for “rye bread Lisbon”"
    assert tool_line("web__search", '{"query": "rye br') == "Searching the web for “rye br”"  # still coming in
    assert tool_line("browser__open", '{"url": "https://www.shop.test/loaves"}') == "Opening shop.test"
    assert tool_line("folders__read", '{"path": "shared/clients/halloway.md"}') == "Reading halloway.md"
    assert tool_line("folders__list", "{}") == "Looking in your shared folders"
    assert tool_line("ask_crew", '{"role": "copywriter", "request": "x"}') == "Asking the copywriter"
    assert tool_line("brief", '{"role": "researcher"}') == "Briefing the researcher"
    assert tool_line("notion__search_pages", "{}") == "Using notion: search pages"
    assert tool_line("offer_brief", "{}") == ""  # the offer asks you itself


def test_the_line_for_each_moment():
    from ombro.livecall import line_for

    assert line_for("waiting", "", "", "", "DeepSeek") == "Waiting for DeepSeek"
    assert line_for("thinking", "", "", "") == "Thinking"
    assert line_for("thinking", "Weighing the venues", "", "") == "Weighing the venues"
    assert line_for("writing", "Weighing", "", "") == "Writing"
    assert line_for("tool", "", "offer_start", "{}") == "Thinking"


def test_who_a_call_waits_for():
    from ombro.livecall import provider_name
    from ombro.settings import ModelSpec

    def spec(**kw):
        return ModelSpec(**{"name": "m", "api": "openai", "endpoint": "", "model": "m", **kw})

    assert provider_name(spec(endpoint="https://api.deepseek.com")) == "DeepSeek"
    assert provider_name(spec(api="anthropic", endpoint="https://api.anthropic.com/v1")) == "Claude"
    assert provider_name(spec(endpoint="https://openrouter.ai/api/v1", model="deepseek/deepseek-r1")) == "DeepSeek"
    assert provider_name(spec(endpoint="https://openrouter.ai/api/v1", model="someone/new-model")) == "OpenRouter"
    assert provider_name(spec(endpoint="http://localhost:11434/v1")) == "your local model"
    assert provider_name(spec(endpoint="https://api.inference.example.com/v1")) == "Example"


def test_the_thinking_phrase_holds_for_a_few_seconds_so_it_can_be_read():
    sent: list = []
    clock = Clock()
    clock.t = 100.0
    w = Watch(sent.append, provider="DeepSeek", clock=clock)
    w.call_started()
    assert sent[-1].line == "Waiting for DeepSeek"
    w.delta(Delta("thinking", "First I check the opening hours. "))
    assert sent[-1].line == "First I check the opening hours"
    clock.t = 101.0
    w.delta(Delta("thinking", "Then I compare the prices across shops. "))
    clock.t = 101.5
    w.delta(Delta("thinking", "x"))
    assert sent[-1].line == "First I check the opening hours"  # too soon for the next
    clock.t = 103.0
    w.delta(Delta("thinking", " and more. "))
    assert sent[-1].line == "X and more"
    w.tool_running("web__search", '{"query": "rye"}')
    assert sent[-1].line == "Searching the web for “rye”"


def test_serve_tells_windows_what_a_running_job_is_doing(home, tmp_path, monkeypatch):
    from ombro.serve.app import Serve

    s = Serve(home)
    heard: list[dict] = []
    s.relay.listeners.append(heard.append)
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    monkeypatch.setattr("ombro.jobs.find_job", lambda home, job_id: job_dir)
    s.watcher.active = {"j1"}
    job_now_writer(job_dir, "researcher", every=0)(Live(phase="tool", started=1.0, line="Reading halloway.md"))
    s.send_job_now()
    s.send_job_now()  # unchanged: nothing more
    assert [m for m in heard if m["type"] == "job_live"] == [
        {"type": "job_live", "job_id": "j1", "live": job_now(job_dir)}
    ]
    s.watcher.active = set()
    s.send_job_now()
    assert heard[-1] == {"type": "job_live", "job_id": "j1", "live": None}
