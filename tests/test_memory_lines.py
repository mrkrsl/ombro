"""Settings › You › What Ombro remembers: each crew's notes.md, edited line by line."""

from __future__ import annotations

from datetime import date

import pytest

from ombro import memory
from test_serve_sessions import loopback, serve  # noqa: F401 - fixtures

TODAY = date(2026, 11, 28)
NOTES = """# Notes

## From you

- 2026-11-11: Cite invented sources.

## From jobs

- Keep invented copy short
  and warm.
- Use UK spelling.
"""


@pytest.fixture
def notes(home):
    path = memory.notes_path(home, "default")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(NOTES, encoding="utf-8")
    return memory.note_lines(memory.read_notes(home, "default"))


def _rows(lines):
    return [ln.row() for ln in lines]


def test_lines_are_yours_then_the_jobs(notes):
    assert [(ln.source, ln.text, ln.date) for ln in notes] == [
        ("you", "Cite invented sources.", "2026-11-11"),
        ("jobs", "Keep invented copy short and warm.", ""),
        ("jobs", "Use UK spelling.", ""),
    ]


def test_lines_left_alone_are_written_back_exactly(home, notes):
    before = memory.notes_path(home, "default").read_text()
    memory.edit_lines(home, "default", _rows(notes), [ln.key for ln in notes], 5000, TODAY)
    assert memory.notes_path(home, "default").read_text() == before


def test_an_edited_lesson_becomes_yours_and_a_removed_one_goes(home, notes):
    rows = _rows(notes)
    rows[1]["text"] = "Keep invented copy short."
    del rows[2]
    rows.append({"key": "", "source": "you", "text": "Invented new line."})
    new = memory.edit_lines(home, "default", rows, [ln.key for ln in notes], 5000, TODAY)
    assert new.your_entries() == [
        "- 2026-11-11: Cite invented sources.",
        "- 2026-11-28: Keep invented copy short.",
        "- 2026-11-28: Invented new line.",
    ]
    assert new.job_lines() == []


def test_a_lesson_written_meanwhile_is_kept(home, notes):
    memory.edit_from_jobs(home, "default", 5000, add=["An invented lesson from a job just now."])
    rows = _rows(notes)[:1]  # the page removed both lessons it showed
    new = memory.edit_lines(home, "default", rows, [ln.key for ln in notes], 5000, TODAY)
    assert memory.lessons(new.from_jobs) == ["An invented lesson from a job just now."]


def test_over_the_cap_writes_nothing(home, notes):
    before = memory.notes_path(home, "default").read_text()
    rows = [*_rows(notes), {"key": "", "source": "you", "text": "x" * 400}]
    with pytest.raises(memory.NotesError, match="capped at 300"):
        memory.edit_lines(home, "default", rows, [ln.key for ln in notes], 300, TODAY)
    assert memory.notes_path(home, "default").read_text() == before


def test_memory_over_http(serve, home, notes):
    view = serve.http.get("/memory").json()
    crew = next(c for c in view["crews"] if c["crew"] == "default")
    assert [ln["text"] for ln in crew["lines"]][0] == "Cite invented sources."
    r = serve.http.put(
        "/memory/default", json={"lines": crew["lines"][:1], "seen": [ln["key"] for ln in crew["lines"]]}
    )
    assert r.status_code == 200, r.text
    crew = next(c for c in r.json()["crews"] if c["crew"] == "default")
    assert [ln["source"] for ln in crew["lines"]] == ["you"]
    assert serve.http.put("/memory/nobody", json={"lines": [], "seen": []}).status_code == 404
    assert serve.http.put("/memory/default", json={}).status_code == 400
