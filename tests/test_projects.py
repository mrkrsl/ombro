"""What the user has on: preferences/projects.md, the You page's list, and the Lead's chat context."""

from __future__ import annotations

import pytest

from ombro import fake, projects
from test_chat import chat  # noqa: F401 - fixture
from test_serve_sessions import loopback, serve  # noqa: F401 - fixtures


def test_the_file_round_trips_with_ids_and_paused(home):
    projects.save(
        home,
        [
            {"name": "Invented Shop", "about": "An invented e-commerce idea."},
            {"name": "Teapot survey", "about": "Research on invented teapots.", "paused": True},
            {"name": "", "about": ""},  # the blank one ready to type in
        ],
    )
    found = projects.load(home)
    assert [(p.id, p.name, p.paused) for p in found] == [
        ("invented-shop", "Invented Shop", False),
        ("teapot-survey", "Teapot survey", True),
    ]
    # A rename keeps the id; a new one gets its own.
    rows = [p.row() for p in found]
    rows[0]["name"] = "Invented Boutique"
    projects.save(home, [*rows, {"name": "Invented Shop", "about": ""}])
    assert [p.id for p in projects.load(home)] == ["invented-shop", "teapot-survey", "invented-shop-2"]


def test_a_heading_written_by_hand_is_read(home):
    path = projects.path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<!-- guidance -->\n\n## Invented Garden\nPlanting invented beans.\n", encoding="utf-8")
    assert [p.row() for p in projects.load(home)] == [
        {"id": "invented-garden", "name": "Invented Garden", "about": "Planting invented beans.", "paused": False}
    ]


@pytest.mark.parametrize(
    "rows, says",
    [
        ([{"name": "", "about": "Something invented."}], "Give each one a name."),
        ([{"name": "A", "about": "x"}, {"name": "a", "about": "y"}], "two called"),
        ([{"name": "A", "about": "## A heading"}], "headings"),
        ([{"name": "A", "about": "x" * (projects.ABOUT_MAX + 1)}], "long"),
    ],
)
def test_what_cant_be_saved_says_why(home, rows, says):
    with pytest.raises(projects.ProjectError, match=says):
        projects.save(home, rows)


def test_the_lead_gets_active_ones_in_full_and_paused_ones_by_name():
    text = projects.prompt_text(
        [
            projects.Project("a", "Invented Shop", "An invented e-commerce idea."),
            projects.Project("b", "Teapot survey", "Secret invented detail.", paused=True),
        ]
    )
    assert "- Invented Shop: An invented e-commerce idea." in text
    assert "Teapot survey" in text and "Secret invented detail" not in text
    assert "Use only the one the conversation is about" in text
    assert projects.prompt_text([]) == ""


def test_projects_over_http(serve, home):
    assert serve.http.get("/projects").json()["projects"] == []
    r = serve.http.put(
        "/projects", json={"projects": [{"name": "Invented Shop", "about": "Invented.", "paused": True}]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["projects"] == [
        {"id": "invented-shop", "name": "Invented Shop", "about": "Invented.", "paused": True}
    ]
    bad = serve.http.put("/projects", json={"projects": [{"name": "", "about": "No name."}]})
    assert bad.status_code == 400 and "Give each one a name" in bad.text
    assert serve.http.put("/projects", json={}).status_code == 400


def test_chat_sends_them_only_when_there_are_some(chat, home):
    chat([fake.say("Hello.")], ["Hello"])
    assert "=== What the user has on" not in chat.client.calls[0]["messages"][0]["content"]
    projects.save(home, [{"name": "Invented Shop", "about": "An invented e-commerce idea."}])
    chat([fake.say("Hello.")], ["Hello"])
    system = chat.client.calls[0]["messages"][0]["content"]
    assert "=== What the user has on" in system and "- Invented Shop: An invented e-commerce idea." in system


def test_the_lead_offers_to_add_one_and_nothing_is_saved_without_a_yes(chat, home):
    offer = fake.call("offer_project", {"name": "Invented party", "about": "Finding a venue for an invented party."})
    chat([offer, fake.say("Fine.")], ["I've taken on finding a party venue.", "n"])
    assert projects.load(home) == []
    chat([offer, fake.say("Added.")], ["I've taken on finding a party venue.", "y"])
    assert [p.row() for p in projects.load(home)] == [
        {
            "id": "invented-party",
            "name": "Invented party",
            "about": "Finding a venue for an invented party.",
            "paused": False,
        }
    ]
    assert chat.tool_replies()[0]["status"] == "saved"


def test_pausing_by_name_keeps_the_wording(chat, home):
    projects.save(home, [{"name": "Invented Shop", "about": "An invented e-commerce idea."}])
    chat(
        [fake.call("offer_project", {"name": "invented shop", "paused": True}), fake.say("Paused.")],
        ["Put the shop on hold.", "y"],
    )
    assert "Pause: Invented Shop" in chat.output
    [p] = projects.load(home)
    assert p.paused and p.about == "An invented e-commerce idea." and p.name == "Invented Shop"
