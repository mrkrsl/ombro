"""The Red team: a standing critic beside Ombro, in no crew. On by default; Ombro calls on it for
serious work, at the plan and at the outcome; it is advisory, so the deliverables always come; the
report says what it caught in a line, with the rest to weigh. All data here is invented."""

from __future__ import annotations

import pytest

from conftest import LEAD_REPORT
from ombro import fake, mdfile, models, prompts, redteam, report, views
from ombro.settings import SetupError
from test_consults import after_consults, lead
from test_chat import ChatSession
from test_serve_sessions import loopback, serve  # noqa: F401 - fixtures

FOUND = [
    "FIX: The fair is on 14 March, not 4 March.",
    "CONSIDER: The prices assume no invented stall fee.",
    "SERIOUS: The list names Harbour Glow, which the user said is a rival.",
]


def check(stage: str, focus: str = "workspace/stalls.md: the prices and the dates") -> dict:
    return {**fake.call("red_team", {"stage": stage, "focus": focus}), "needs": "red_team"}


def red(summary: str = "No serious problems.", found: list[str] | None = None) -> dict:
    return {**fake.result(summary, open_questions=found or []), "needs": "submit_result"}


def finish_with(said: dict | None) -> dict:
    args = {"outcome": "done", "summary": "The invented stall list is ready."}
    if said is not None:
        args["red_team"] = said
    return fake.call("finish", args)


def tools_offered(call: dict) -> set[str]:
    return {t["function"]["name"] for t in call.get("tools") or []}


# -- on, off and its settings -----------------------------------------------------------------------


def test_it_is_on_by_default_with_no_files_and_its_character_is_built_in(home):
    s = redteam.settings(home)
    assert s.enabled and s.model == "default" and not s.notes and not s.introduced
    role = redteam.load(home)
    assert role.title == "Red team" and role.tools == redteam.TOOLS
    assert role.soul.startswith("Find what's wrong with a plan")
    assert not (home.root / "red-team").exists()  # nothing is written until something changes


def test_it_has_no_count_of_model_calls(home):
    # It stopped at 30 calls in a chat check (21 Dec 2026): tokens and time bound it, as they do a brief.
    assert redteam.load(home).max_steps is None


def test_notes_add_to_the_character_and_never_replace_it(home):
    redteam.save(home, notes="Always check prices against the invented price list.")
    text = (home.root / "red-team" / "soul.md").read_text()
    assert text.startswith("<!--") and "invented price list" in text
    soul = redteam.load(home).soul
    assert soul.startswith(redteam.SOUL.strip()) and soul.endswith(
        "Always check prices against the invented price list."
    )
    assert redteam.settings(home).notes == "Always check prices against the invented price list."


def test_switched_off_it_isnt_loaded_and_a_missing_model_falls_back_to_the_default(home):
    redteam.save(home, enabled=False)
    assert redteam.load(home) is None
    redteam.save(home, enabled=True)
    with pytest.raises(SetupError):
        redteam.save(home, model="no-such-model")
    cfg = home.root / "red-team" / "config.md"
    meta, body = mdfile.read(cfg)
    mdfile.write(cfg, {**meta, "model": "gone-model"}, body)
    assert redteam.load(home, models.load_models(home)).model == "default"


def test_its_model_counts_as_in_use(home):
    redteam.save(home, model="default")
    assert "Red team" in models.users(home)["default"]


def test_findings_are_read_by_kind_and_held_to_three():
    got = redteam.findings(["**Fix:** a date", "- consider: a fee", "SERIOUS - a rival", "no kind given", "a fifth"])
    assert [(f.kind, f.text) for f in got] == [("fix", "a date"), ("consider", "a fee"), ("serious", "a rival")]
    assert [f.kind for f in redteam.findings(["Plain words."])] == ["consider"]


# -- in a job ------------------------------------------------------------------------------------------


def test_ombro_is_told_when_to_call_on_it_and_given_the_tool_only_while_it_is_on(job, home):
    job([fake.finish(), fake.keep_notes(), LEAD_REPORT])
    first = job.client.calls[0]
    assert "red_team" in tools_offered(first)
    assert "Have the outcome checked when the work is research" in first["messages"][0]["content"]
    finish = next(t for t in first["tools"] if t["function"]["name"] == "finish")
    assert "red_team" in finish["function"]["parameters"]["properties"]
    assert "## Red team" not in job.report  # not called: not in the report

    redteam.save(home, enabled=False)
    job([fake.finish(), fake.keep_notes(), LEAD_REPORT])
    first = job.client.calls[0]
    assert "red_team" not in tools_offered(first) and "The red team" not in first["messages"][0]["content"]
    assert prompts.lead_tools(False) == prompts.LEAD_TOOLS


def test_it_checks_the_plan_and_the_outcome_and_the_report_says_what_it_caught(job, home):
    status = job(
        [
            check("plan", "The approach: one researcher lists the stalls and prices."),
            red(),
            fake.brief("researcher", "List the invented stalls with prices in workspace/stalls.md."),
            fake.result("Listed them.", deliverables=[{"name": "Stall list", "path": "workspace/stalls.md"}]),
            check("outcome"),
            red("Mostly sound; three things.", FOUND),
            finish_with(
                {
                    "fixed": 1,
                    "serious": ["It names Harbour Glow, which you said is a rival."],
                    "considerations": ["The prices assume no stall fee."],
                }
            ),
            fake.keep_notes(),
            LEAD_REPORT,
        ]
    )
    assert status == "completed"
    # The red team ran as itself, on read-only tools, and used no delegation round.
    red_call = job.client.calls[1]
    assert "Find what's wrong with a plan" in red_call["messages"][0]["content"]
    assert tools_offered(red_call) <= {
        "workspace__read",
        "workspace__list",
        "web__search",
        "web__fetch",
        "submit_result",
    }
    assert job.meta["usage"]["rounds"] == 1
    checks = [e for e in job.events if e["action"] == "red_team"]
    assert [c["stage"] for c in checks] == ["plan", "outcome"]
    assert [f["kind"] for f in checks[1]["findings"]] == ["fix", "consider", "serious"]
    # Ombro was given the findings, as material, with what to do with them.
    after = job.client.calls[6]["messages"][-1]["content"]
    assert "14 March" in after and "workspace__edit" in after and "⟪material" in after
    # The report: the deliverables come whatever it said; a serious finding tops the summary; its line, then the rest.
    text = job.report
    assert "Stall list" in text
    summary = report.summary_of(text)
    assert summary.startswith("**The Red team flagged something serious")
    section = text.split("## Red team", 1)[1].split("\n## ", 1)[0]
    assert "The Red team checked the plan and the outcome and caught 1 thing; fixed before delivery." in section
    assert "- **Serious:** It names Harbour Glow" in section and "- The prices assume no stall fee." in section
    # Said once what it is, then never again.
    assert redteam.INTRO in section and redteam.settings(home).introduced


def test_a_clean_check_is_one_line_and_the_intro_comes_only_once(job, home):
    script = [
        fake.brief("researcher", "List the invented stalls."),
        fake.result("Listed them."),
        check("outcome"),
        red(),
        finish_with({"fixed": 0, "serious": [], "considerations": []}),
        fake.keep_notes(),
        LEAD_REPORT,
    ]
    job(list(script))
    assert "## Red team\n\nThe Red team checked the outcome: no serious problems.\n\n" + redteam.INTRO in job.report
    assert "flagged something serious" not in job.report
    job(list(script))
    assert "The Red team checked the outcome: no serious problems." in job.report
    assert redteam.INTRO not in job.report


def test_each_stage_is_checked_once_at_most(job):
    job(
        [
            fake.brief("researcher", "List the invented stalls."),
            fake.result("Listed them."),
            check("outcome"),
            red(),
            check("outcome"),
            finish_with({"fixed": 0}),
            fake.keep_notes(),
            LEAD_REPORT,
        ]
    )
    refused = [e for e in job.events if e["action"] == "tool_refused" and "red_team" in e["note"]]
    assert refused and "the outcome has been checked already" in refused[0]["note"]
    assert len([e for e in job.events if e["action"] == "red_team"]) == 1


def test_when_ombro_doesnt_say_what_it_did_every_finding_is_shown(job):
    job(
        [
            fake.brief("researcher", "List the invented stalls."),
            fake.result("Listed them."),
            check("outcome"),
            red("Three things.", FOUND),
            fake.finish(),
            fake.keep_notes(),
            LEAD_REPORT,
        ]
    )
    section = job.report.split("## Red team", 1)[1].split("\n## ", 1)[0]
    assert "- **Serious:** The list names Harbour Glow" in section
    assert "- The fair is on 14 March" in section and "- The prices assume" in section
    assert "fixed before delivery" not in section


def test_report_lines_without_a_check_are_empty():
    assert redteam.report_lines([], None) == []
    assert redteam.summary_line(None, []) == ""


# -- in the chat -----------------------------------------------------------------------------------------


def test_the_chat_can_ask_the_red_team_to_pick_holes(home):
    asked = {
        **fake.call(
            "ask_crew",
            {
                "role": "red-team",
                "request": "Pick holes in this invented pricing plan: £4 a lantern.",
                "why": "checking the plan",
            },
        ),
        "needs": "ask_crew",
    }
    chat = ChatSession(home)
    chat(
        [
            asked,
            lead("I've asked the red team to look it over."),
            {
                **fake.result("No serious problems. **Consider:** £4 is below the invented cost."),
                "needs": "submit_result",
            },
            lead("The red team thinks £4 may be below cost."),
        ],
        ["Red team my lantern pricing.", after_consults(chat, "Go on."), "/quit"],
    )
    (c,) = chat.chat.consults.values()
    assert c.status == "done" and c.title == "the Red team" and "below the invented cost" in c.answer
    system = chat.client.calls[0]["messages"][0]["content"]
    assert "The red team (ask_crew with role `red-team`" in system
    red_call = next(
        call for call in chat.client.calls if "Find what's wrong with a plan" in call["messages"][0]["content"]
    )
    assert "Fix:**, **Consider:** or **Serious:**" in red_call["messages"][-1]["content"]


def _review(home, monkeypatch, writes: list[dict], answer: str = "Sound. The report is saved."):
    """A full review asked for in a chat, with `notes` shared for writing: (the consult, what the red team was sent)."""
    from ombro import folders

    folder = home.root.parent / "Invented notes"
    folder.mkdir()
    monkeypatch.setenv("HOME", str(home.root.parent))
    (folder / "plan.md").write_text("Lanterns at £4.\n")
    folders.add(home, folder, "notes", "write")
    asked = {
        **fake.call(
            "ask_crew", {"role": "red-team", "request": "A full review of shared/notes/plan.md.", "why": "checking"}
        ),
        "needs": "ask_crew",
    }
    chat = ChatSession(home)
    chat(
        [
            asked,
            lead("I've asked the Red team."),
            *[{**fake.call("workspace__write", w), "needs": "submit_result"} for w in writes],
            {**fake.result(answer), "needs": "submit_result"},
            lead("It's done."),
        ],
        ["Red team my plan and save a report.", after_consults(chat, "Go on."), "/quit"],
    )
    (c,) = chat.chat.consults.values()
    sent = [x for x in chat.client.calls if "Find what's wrong with a plan" in x["messages"][0]["content"]]
    return folder, c, sent


def test_it_can_save_a_report_of_its_own_in_a_shared_folder(home, monkeypatch):
    folder, c, sent = _review(
        home,
        monkeypatch,
        [
            {"path": "shared/notes/Red team review.md", "content": "# Review\n\nEight invented findings.\n"},
            {"path": "shared/notes/Red team review.md", "content": "One more.\n", "mode": "append"},
        ],
    )
    assert c.status == "done" and c.changed == ["shared/notes/Red team review.md"]
    assert (folder / "Red team review.md").read_text().endswith("One more.\n")
    assert "workspace__write" in tools_offered(sent[0]) and not tools_offered(sent[0]) & {
        "workspace__edit",
        "workspace__set_aside",
        "code__run",
    }
    asked = sent[0]["messages"][-1]["content"]
    assert "every finding that matters" in asked and "usually under 300 words" not in asked


def test_it_never_changes_the_work_it_checks(home, monkeypatch):
    folder, c, sent = _review(home, monkeypatch, [{"path": "shared/notes/plan.md", "content": "Lanterns at £9.\n"}])
    assert c.status == "done" and (folder / "plan.md").read_text() == "Lanterns at £4.\n" and not c.changed
    assert "never changes a file it didn't make" in sent[-1]["messages"][-1]["content"]


def test_in_a_job_it_still_only_reads(home):
    assert "workspace.write" not in redteam.load(home).tools


def test_ombro_knows_what_it_can_do_and_when_to_offer_it(home):
    chat = ChatSession(home)
    chat([], ["/quit"])
    said = " ".join(chat.chat._crews_text().split())
    assert "save a new report of its own" in said and "cannot change, replace or delete" in said
    assert "Want the Red team to check this" in said
    assert "research the user will rely on" in " ".join(prompts.RED_TEAM_RULES.split())


def test_switched_off_the_chat_isnt_told_of_it_and_cant_ask_it(home):
    redteam.save(home, enabled=False)
    chat = ChatSession(home)
    chat([], ["/quit"])
    out = chat.chat._ask_crew({"role": "red team", "request": "Pick holes.", "why": "checking"})
    assert "switched off" in out["error"]
    assert "red-team" not in chat.chat._crews_text()


# -- settings ----------------------------------------------------------------------------------------------


def test_settings_show_and_change_it_over_http(serve, home):
    shown = serve.get("/crews")["red_team"]
    assert shown["enabled"] is True and shown["model"] == "default" and shown["character"].startswith("Find what")
    after = serve.http.put("/red-team", json={"enabled": False, "notes": "Leave the tone alone."}).json()
    assert after["red_team"]["enabled"] is False and after["red_team"]["notes"] == "Leave the tone alone."
    assert serve.http.put("/red-team", json={"enabled": "no"}).status_code == 400
    assert serve.http.put("/red-team", json={}).status_code == 400
    assert serve.http.put("/red-team", json={"model": "no-such-model"}).status_code == 400
    assert views.red_team(home)["enabled"] is False
