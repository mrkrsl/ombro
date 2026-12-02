"""How much a model reads at once: asked of the provider, or learned from its refusal. All invented."""

from __future__ import annotations

import json

import httpx

from ombro import context
from ombro.client import OpenAICompatibleClient


def test_a_too_long_refusal_names_the_models_limit():
    anthropic = "prompt is too long: 215000 tokens > 200000 maximum"
    openai = (
        "This model's maximum context length is 128000 tokens. However, your messages resulted in "
        "131,072 tokens. Please reduce the length of the messages."
    )
    other = "Input validation error: context length of 32,768 tokens exceeded"
    assert all(context.is_overflow(t) for t in (anthropic, openai, other))
    assert context.named_limit(anthropic) == 200_000
    assert context.named_limit(openai) == 128_000
    assert context.named_limit(other) == 32_768
    assert not context.is_overflow("Rate limit reached for requests")
    assert not context.is_overflow("max_tokens: 64000 > 32000, which is the maximum allowed")


def test_a_limit_is_learned_once_and_kept(home):
    ep, model = "https://models.invalid/v1", "invented-model"
    assert context.learn(home, ep, model, "Rate limit reached", 50_000) is None
    assert context.learn(home, ep, model, "maximum context length is 64000 tokens", 70_000) == 64_000
    assert context.known(home, ep, model) == 64_000
    kept = json.loads((home.root / context.FILE).read_text())
    assert kept[f"{ep}|{model}"]["how"] == "learned"
    # A refusal that names no number: a little less than what was sent, never more than known.
    assert context.learn(home, ep, "other-model", "prompt is too long", 40_000) == 30_000
    assert context.learn(home, ep, model, "prompt is too long", 200_000) == 64_000


def test_the_window_leaves_room_for_the_instructions_and_the_reply():
    assert context.window_chars(None, 10_000, 32_000) is None
    w = context.window_chars(200_000, 60_000, 32_000)
    assert w == (180_000 - 32_000) * 3 - 60_000
    assert context.window_chars(8_000, 60_000, 32_000) == 20_000  # a small model: the floor


def test_a_providers_model_list_says_how_much_each_model_reads():
    models = {
        "data": [
            {"id": "invented/one", "context_length": 131_072},
            {"id": "invented-two", "context_window": 8_192},
            {"id": "invented-three", "max_context_length": 32_768},
            {"id": "invented-four"},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json=models)

    def size(model: str):
        c = OpenAICompatibleClient(
            "https://models.invalid/v1", model, lambda: "k", transport=httpx.MockTransport(handler)
        )
        return c.context_tokens()

    assert size("invented/one") == 131_072
    assert size("invented-two") == 8_192
    assert size("invented-three") == 32_768
    assert size("invented-four") is None
    assert size("not-listed") is None


def test_anthropic_says_max_input_tokens():
    from ombro.anthropic_client import AnthropicClient

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models/claude-invented"
        return httpx.Response(200, json={"id": "claude-invented", "max_input_tokens": 1_000_000})

    c = AnthropicClient(
        "https://api.anthropic.invalid/v1", "claude-invented", lambda: "k", transport=httpx.MockTransport(handler)
    )
    assert c.context_tokens() == 1_000_000


def test_discover_asks_once_and_keeps_the_answer(home):
    from types import SimpleNamespace

    asked = []

    class Client:
        def context_tokens(self, timeout=10.0):
            asked.append(timeout)
            return 256_000

    spec = SimpleNamespace(api="openai", endpoint="https://models.invalid/v1", model="invented")
    assert context.discover(home, spec, Client()) == 256_000
    assert context.discover(home, spec, Client()) == 256_000
    assert len(asked) == 1


def test_gemini_is_asked_in_its_own_api_and_only_at_googles_address():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.host == "generativelanguage.googleapis.com":
            assert request.headers["x-goog-api-key"] == "k" and "key=" not in str(request.url)
            return httpx.Response(200, json={"name": "models/gemini-invented", "inputTokenLimit": 1_048_576})
        return httpx.Response(200, json={"data": [{"id": "gemini-invented"}]})

    def size(endpoint: str):
        c = OpenAICompatibleClient(endpoint, "gemini-invented", lambda: "k", transport=httpx.MockTransport(handler))
        return c.context_tokens()

    assert size("https://generativelanguage.googleapis.com/v1beta/openai") == 1_048_576
    assert seen[-1] == "https://generativelanguage.googleapis.com/v1beta/models/gemini-invented"
    # An address that only contains Google's name is asked as any other provider.
    assert size("https://generativelanguage.googleapis.com.invalid/v1") is None
    assert seen[-1] == "https://generativelanguage.googleapis.com.invalid/v1/models"
