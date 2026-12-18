"""Choosing models: set-up offers what the endpoint lists, models.md keeps one entry
per model, and the default, the Lead and each role can be pointed at any of them.
All invented; no network."""

from __future__ import annotations

import httpx
import pytest

from conftest import write_role
from ombro import mdfile, models
from ombro.client import ModelReply, OpenAICompatibleClient
from ombro.home import Home
from ombro.settings import load_models
from test_ui import ScriptedUI

ENDPOINT = "https://models.invalid/v1"


class Listing:
    def __init__(self, ids):
        self.ids = ids

    def complete(self, *a, **k):
        return ModelReply(content="OK")

    def list_models(self):
        return list(self.ids)


def test_the_client_reads_an_endpoints_model_list():
    def handler(request):
        assert request.url.path == "/v1/models" and request.headers["Authorization"] == "Bearer sk-test-INVENTED"
        return httpx.Response(200, json={"data": [{"id": "invented-pro"}, {"id": "invented-chat"}]})

    c = OpenAICompatibleClient(ENDPOINT, "", lambda: "sk-test-INVENTED", transport=httpx.MockTransport(handler))
    assert c.list_models() == ["invented-chat", "invented-pro"]


def test_refresh_drops_models_the_key_can_no_longer_use(home):
    """A key limited to a shortlist (an OpenRouter guardrail): the list follows it, but nothing in use goes."""
    models.add_models(home, ENDPOINT, "K", ["org/a", "org/b", "org/default", "org/role", "org/tuned"])
    models.add_models(home, "https://other.invalid/v1", "K", ["elsewhere"])
    models.set_default(home, "org-default")
    write_role(home, "researcher")
    models.set_role_model(home, "default/researcher", "org-role")
    meta, body = mdfile.read(home.models)
    meta["models"]["org-tuned"]["thinking"] = "high"
    mdfile.write(home.models, meta, body)
    factory = lambda s, h: Listing(["org/a", "org/new", "org/text-embedding"])  # noqa: E731
    done = models.refresh_provider(home, ENDPOINT, factory)
    assert done["added"] == ["org-new"] and "org-b" in done["removed"]
    assert {"org-default", "org-role", "org-tuned"} <= set(done["kept"])
    specs = load_models(home)
    assert "org-b" not in specs and {"org-a", "org-new", "elsewhere"} <= set(specs)
    assert specs["default"].model == "org/default"


def test_a_retired_model_in_use_is_marked_until_it_is_offered_again(home):
    models.add_models(home, ENDPOINT, "K", ["org/a", "org/b"])
    models.set_default(home, "org-a")

    def gone():
        return {m["name"] for c in models.connections(home) for m in c["models"] if m["missing"]}

    assert gone() == set()
    models.refresh_provider(home, ENDPOINT, lambda s, h: Listing(["org/b"]))
    assert gone() >= {"org-a"} and "org-b" not in gone()
    assert load_models(home)["default"].model == "org/a"  # never switched for you
    assert any("org-a" in line and "no longer offered" in line for line in models.listing_lines(home))
    models.refresh_provider(home, ENDPOINT, lambda s, h: Listing(["org/a", "org/b"]))
    assert "org-a" not in gone()


def test_each_provider_is_asked_once_a_day_and_again_after_a_failure(home, monkeypatch):
    from ombro import model_checks
    from ombro.client import ModelError

    models.add_models(home, "https://down.invalid/v1", "K", ["kept"])
    models.add_models(home, "https://up.invalid/v1", "K", ["old"])
    asked = []

    class Provider(Listing):
        def __init__(self, spec):
            self.endpoint = spec.endpoint

        def list_models(self):
            asked.append(self.endpoint)
            if "down" in self.endpoint:
                raise ModelError("offline")
            return ["new-up" if "up" in self.endpoint else "new"]

    factory = lambda s, h: Provider(s)  # noqa: E731
    models.refresh_due(home, factory)
    assert {"kept", "new-up"} <= set(load_models(home)) and "old" not in load_models(home)
    asked.clear()
    models.refresh_due(home, factory)
    assert asked == ["https://down.invalid/v1"]  # the others answered today
    asked.clear()
    now = model_checks.time.time()
    monkeypatch.setattr(model_checks.time, "time", lambda: now + model_checks.EVERY + 1)
    models.refresh_due(home, factory)
    assert "https://up.invalid/v1" in asked


def test_a_provider_never_vanishes_because_its_names_are_taken(home):
    models.add_models(home, ENDPOINT, "K", ["shared"])
    models.add_models(home, "https://other.invalid/v1", "K", ["old"])
    done = models.refresh_provider(home, "https://other.invalid/v1", lambda s, h: Listing(["shared"]))
    assert done == {"added": [], "removed": [], "kept": ["old"]}
    conn = next(c for c in models.connections(home) if c["endpoint"] == "https://other.invalid/v1")
    assert [(m["name"], m["missing"]) for m in conn["models"]] == [("old", True)]


def test_a_provider_removed_while_it_was_asked_does_not_come_back(home):
    models.add_models(home, "https://other.invalid/v1", "K", ["a"])

    class Slow(Listing):
        def list_models(self):
            models.remove_provider(home, "https://other.invalid/v1")
            return ["a", "b"]

    models.refresh_provider(home, "https://other.invalid/v1", lambda s, h: Slow([]))
    assert not {"a", "b"} & set(load_models(home))


def test_other_names_a_provider_takes_count_as_offered():
    from ombro.model_checks import offered

    assert offered("gemini-x", ["models/gemini-x"])
    assert offered("org/x:nitro", ["org/x"]) and not offered("org/x:free", ["org/x"])
    assert offered("claude-x-1", ["claude-x-1-20260101"]) and offered("claude-x-latest", ["claude-x-20260101"])
    assert not offered("claude-x", ["claude-x-1-20260101"])


def test_a_refresh_that_fails_removes_nothing(home):
    from ombro.client import ModelError
    from ombro.settings import SetupError

    class Down(Listing):
        def list_models(self):
            raise ModelError("HTTP 500")

    models.add_models(home, ENDPOINT, "K", ["org/a"])
    before = home.models.read_text()
    with pytest.raises(SetupError, match="didn't list its models"):
        models.refresh_provider(home, ENDPOINT, lambda s, h: Down([]))
    assert home.models.read_text() == before


def test_set_up_offers_every_listed_model_and_writes_each(tmp_path):
    from ombro.init_cmd import connected_model, run_init

    home = Home(tmp_path / "fresh")
    from ombro.init_cmd import ENDPOINTS  # the last is "another endpoint"

    ui = ScriptedUI(
        ["", str(len(ENDPOINTS)), ENDPOINT, "INVENTED_API_KEY", "sk-test-INVENTED-0123456789", "2", "", False]
    )
    assert run_init(home, ui=ui, client_factory=lambda s, h: Listing(["invented-chat", "invented-pro"]))
    pick = next(f for f in ui.fields if f.name == "model")
    assert pick.kind == "choice" and [o.label for o in pick.options] == ["invented-chat", "invented-pro"]
    assert connected_model(home).model == "invented-pro"
    raw = mdfile.read(home.models)[0]["models"]
    assert raw["default"] == "invented-pro" and set(raw) >= {"invented-chat", "invented-pro", "cheap"}


def test_a_full_default_is_kept_when_another_becomes_the_default(home):
    models.add_models(home, ENDPOINT, "INVENTED_API_KEY", ["invented-chat", "invented-pro"])
    old = load_models(home)["default"]
    models.set_default(home, "invented-pro")
    specs = load_models(home)
    assert specs["default"].model == "invented-pro"
    assert any(s.model == old.model and n not in ("default", "cheap") for n, s in specs.items())


def test_connections_group_models_and_say_who_uses_them(home):
    models.add_models(home, ENDPOINT, "INVENTED_API_KEY", ["invented-chat", "invented-pro"])
    models.set_default(home, "invented-chat")
    write_role(home, "researcher")
    models.set_role_model(home, "default/researcher", "invented-pro")
    conn = next(c for c in models.connections(home) if c["endpoint"] == ENDPOINT)
    by = {m["name"]: m for m in conn["models"]}
    assert by["invented-chat"]["default"] and "Ombro" in by["invented-chat"]["used_by"]
    assert any(u.startswith("Researcher") or "researcher" in u.lower() for u in by["invented-pro"]["used_by"])
    assert models.current_model(home, "default/researcher") == "invented-pro"


def test_a_new_role_is_asked_its_model_only_when_there_is_a_choice(home):
    write_role(home, "researcher")
    quiet = ScriptedUI([])
    models.offer_role_model(home, quiet, "default/researcher", "Researcher")
    assert not quiet.fields  # one model: nothing to ask
    models.add_models(home, ENDPOINT, "INVENTED_API_KEY", ["invented-chat", "invented-pro"])
    ui = ScriptedUI([lambda f: next(o.key for o in f.options if o.label.startswith("invented-pro"))])
    models.offer_role_model(home, ui, "default/researcher", "Researcher")
    assert mdfile.read(home.roles_dir("default") / "researcher" / "config.md")[0]["model"] == "invented-pro"


def test_the_command_line_lists_and_sets_models(home, capsys, monkeypatch):
    from ombro.cli import main

    write_role(home, "researcher")
    models.add_models(home, ENDPOINT, "TEST_MODEL_KEY", ["invented-chat", "invented-pro"])
    assert main(["models"]) == 0
    out = capsys.readouterr().out
    assert "invented-pro" in out and "(the default)" in out
    assert main(["model", "default/researcher", "invented-pro"]) == 0
    assert models.current_model(home, "default/researcher") == "invented-pro"
    assert main(["models", "default", "invented-chat"]) == 0
    assert load_models(home)["default"].model == "invented-chat"
    assert main(["model", "nobody/here", "invented-pro"]) == 1


def test_presets_name_their_keys_and_chat_models_leave_out_the_rest():
    from ombro.init_cmd import ENDPOINTS, model_form
    from ombro.models import PRESETS, chat_models

    labels = [p["label"] for p in PRESETS]
    assert "OpenAI API (key)" in labels and "Anthropic" in labels
    assert all(p["endpoint"].startswith("http") for p in PRESETS)
    local = next(p for p in PRESETS if p["key"] == "")
    assert model_form(local).fields == []  # a provider on this computer: no URL, no key name asked
    assert ENDPOINTS[-1]["endpoint"] is None  # "another" stays last in set-up
    ids = ["gpt-x", "text-embedding-3-small", "whisper-1", "tts-1", "gpt-x-realtime", "dall-e-3", "o9-mini"]
    assert chat_models(ids) == ["gpt-x", "o9-mini"]
    assert chat_models(["whisper-1"]) == ["whisper-1"]  # nothing looks like chat: keep the list


def test_connections_stand_up_to_models_being_added_as_they_are_read(home, monkeypatch):
    """Signing in or the daily refresh can write models.md while Settings is listing it."""
    real = mdfile.read

    def read(path):
        out = real(path)
        if path == home.models:
            monkeypatch.setattr(mdfile, "read", real)
            models.add_models(home, ENDPOINT, "TEST_MODEL_KEY", ["invented-late"])
        return out

    monkeypatch.setattr(mdfile, "read", read)
    models.connections(home)
    assert "invented-late" in [m["name"] for c in models.connections(home) for m in c["models"]]
