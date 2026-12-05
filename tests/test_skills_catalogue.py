"""Ready-made skills by Ombro: the list read from a release, installed by name in the app and the
terminal, checked against its sha256. A fake GitHub with invented skills; no network."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

import httpx
import pytest

from conftest import write_role
from ombro import cli, skills, skills_catalogue
from test_serve_sessions import loopback, serve  # noqa: F401 - fixtures

KETTLE = (
    "---\nname: kettle-survey\ndescription: Surveys invented kettle makers.\nmetadata:\n"
    '  summary: "Finds invented kettle makers."\n  version: "1.2"\n---\n\n# Kettle survey\n\nBoil one.\n'
)


def a_zip(folder: str, files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for rel, text in files.items():
            z.writestr(f"{folder}/{rel}", text)
    return buf.getvalue()


class FakeRelease:
    """The latest release: skills.json and a zip per skill, with what was asked for."""

    def __init__(self):
        self.zips = {"kettle-survey.zip": a_zip("kettle-survey", {"SKILL.md": KETTLE, "references/models.md": "M."})}
        self.index_override: bytes | None = None
        self.asked: list[str] = []
        self.down = False

    def entry(self, name: str, title: str, **kw) -> dict:
        data = self.zips[f"{name}.zip"]
        return {
            "name": name,
            "title": title,
            "summary": f"{title}, in one line.",
            "description": "Long.",
            "version": "1.2",
            "use_case": f"https://ombro.app/use-cases/{name}/",
            "zip": f"{name}.zip",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            **kw,
        }

    def index(self) -> bytes:
        if self.index_override is not None:
            return self.index_override
        return json.dumps({"format": 1, "skills": [self.entry("kettle-survey", "Kettle survey")]}).encode()

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("no network")
        name = request.url.path.rsplit("/", 1)[-1]
        self.asked.append(name)
        assert str(request.url).startswith(skills_catalogue.RELEASE)
        if name == "skills.json":
            return httpx.Response(200, content=self.index())
        if name in self.zips:
            return httpx.Response(200, content=self.zips[name])
        return httpx.Response(404)


@pytest.fixture
def release(monkeypatch):
    r = FakeRelease()
    monkeypatch.delenv("OMBRO_SKILLS_URL", raising=False)
    monkeypatch.setattr(skills_catalogue, "TRANSPORT", httpx.MockTransport(r.handle))
    skills_catalogue.clear_cache()
    yield r
    skills_catalogue.clear_cache()


def test_the_list_leaves_out_skills_already_in_the_library_and_is_read_once_an_hour(home, release):
    seen = skills_catalogue.view(home)
    assert seen["problem"] is None
    assert [(e["name"], e["title"], e["summary"], e["version"]) for e in seen["skills"]] == [
        ("kettle-survey", "Kettle survey", "Kettle survey, in one line.", "1.2")
    ]
    skills_catalogue.view(home)
    assert release.asked == ["skills.json"]  # cached

    (home.skills_dir / "kettle-survey").mkdir(parents=True)
    (home.skills_dir / "kettle-survey" / "SKILL.md").write_text(KETTLE)
    assert skills_catalogue.view(home)["skills"] == []  # added, so no longer offered


def test_a_list_that_cant_be_read_is_a_quiet_problem_and_the_last_good_one_is_kept(home, release):
    release.down = True
    assert skills_catalogue.view(home) == {
        "skills": [],
        "problem": "The skills library couldn't be reached (ConnectError).",
    }
    release.down = False
    assert len(skills_catalogue.view(home)["skills"]) == 1
    release.down = True
    assert len(skills_catalogue.view(home, fresh=True)["skills"]) == 1  # the last good list
    release.down = False
    release.index_override = json.dumps({"format": 2, "skills": []}).encode()
    skills_catalogue.clear_cache()
    assert "newer format" in skills_catalogue.view(home)["problem"]


def test_the_list_is_in_order_of_title_not_of_folder_name(home, release):
    release.zips["away-day.zip"] = release.zips["kettle-survey.zip"]
    release.zips["chase-quotes.zip"] = release.zips["kettle-survey.zip"]
    release.index_override = json.dumps(
        {
            "format": 1,
            "skills": [
                release.entry("away-day", "Team away day"),
                release.entry("chase-quotes", "chase quotes"),
                release.entry("kettle-survey", "Kettle survey"),
            ],
        }
    ).encode()
    assert [e["title"] for e in skills_catalogue.view(home)["skills"]] == [
        "chase quotes",
        "Kettle survey",
        "Team away day",
    ]


def test_entries_with_odd_names_paths_or_no_checksum_are_left_out(home, release):
    good = release.entry("kettle-survey", "Kettle survey")
    release.index_override = json.dumps(
        {
            "format": 1,
            "skills": [
                {**good, "name": "../escape"},
                {**good, "zip": "../other.zip"},
                {**good, "sha256": ""},
                good,
            ],
        }
    ).encode()
    assert [e["name"] for e in skills_catalogue.view(home)["skills"]] == ["kettle-survey"]


def test_the_app_checks_then_installs_a_ready_made_skill(serve, home, release):
    write_role(home, "surveyor", skills=["other"])
    listed = serve.http.get("/skill-catalogue").json()
    assert [e["name"] for e in listed["skills"]] == ["kettle-survey"]

    seen = serve.post("/skill-catalogue/kettle-survey", {"add": False})
    assert seen["name"] == "kettle-survey" and not seen["replaces"] and seen["flags"] == []
    assert seen["references"] == ["references/models.md"]
    assert skills.load(home, "kettle-survey") is None  # only looked at

    added = serve.post("/skill-catalogue/kettle-survey", {"add": True})
    assert added["added"] == "kettle-survey" and "default/surveyor" in added["not_given"]
    sk = skills.load(home, "kettle-survey")
    assert sk.source == "imported from Ombro's ready-made skills, version 1.2"
    assert sk.meta["metadata"]["version"] == "1.2"
    assert (home.skills_dir / "kettle-survey" / "references" / "models.md").read_text() == "M."
    assert serve.http.get("/skill-catalogue").json()["skills"] == []

    missing = serve.http.post("/skill-catalogue/teapot-survey", json={"add": True})
    assert missing.status_code == 400 and "no ready-made skill called teapot-survey" in missing.json()["error"]


def test_a_zip_that_doesnt_match_its_checksum_is_never_added(home, release):
    published = release.entry("kettle-survey", "Kettle survey")
    release.index_override = json.dumps({"format": 1, "skills": [published]}).encode()
    release.zips["kettle-survey.zip"] = a_zip("kettle-survey", {"SKILL.md": KETTLE.replace("Boil one.", "Changed.")})
    with pytest.raises(skills_catalogue.CatalogueError, match="doesn't match"):
        skills_catalogue.install(home, "kettle-survey", add=True)
    assert skills.load(home, "kettle-survey") is None
    assert release.asked.count("skills.json") == 2  # read again once, in case a release came out since


def test_a_zip_holding_another_skill_is_refused(home, release):
    release.zips["kettle-survey.zip"] = a_zip(
        "teapot-survey", {"SKILL.md": KETTLE.replace("kettle-survey", "teapot-survey")}
    )
    with pytest.raises(skills_catalogue.CatalogueError, match="holds teapot-survey"):
        skills_catalogue.install(home, "kettle-survey", add=True)


def test_the_terminal_lists_and_adds_ready_made_skills_by_name(home, release, capsys):
    assert cli.main(["skills", "available"]) == 0
    out = capsys.readouterr().out
    assert "kettle-survey  Kettle survey" in out and "Kettle survey, in one line." in out
    assert cli.main(["skills", "add", "kettle-survey", "--yes"]) == 0
    assert "Added kettle-survey" in capsys.readouterr().out
    assert skills.load(home, "kettle-survey").source == "imported from Ombro's ready-made skills, version 1.2"
    assert cli.main(["skills", "available"]) == 0
    assert "every ready-made skill" in capsys.readouterr().out
