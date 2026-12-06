"""Three ways a squad member asks the user something in a window during its own turn (generic: any squad):

- choose_project_folder: a check-and-confirm window; Novous checks the folder again and creates it only then.
- choose_assets_folder: the folder the member's skill commands read (or none); a member that has the tool must
  call it before its skill commands.
- ask_user_choice: one question with fixed answers; the answer must be one of them.

Each answer is written to the squad notepad by Novous, not the model, and a scripted run answers through its
parameters with no window. Lead and member turns are scripted (no Ollama); skill commands really run."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from orchestration import logic_orchestration
from orchestration.logic_orchestration import (
    SkillsHost, ask_user_choice, choose_assets_folder, choose_project_folder, record_live_tool_result, run_skill,
    skills_host, subagent_runner, telemetry_bus,
)
from orchestration.schemas_orchestration import OrchestrationRequest
from orchestration.logic_orchestration import pipeline_registry
from scratchpadMemory.logic_scratchpadMemory import squad_scratchpad
from squad_skills import destination
from squad_skills import interface as sk
from squads.logic_squads import squad_architect
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave
from tests.test_lead_pattern import FakeModel, delegate, entries, finish, library  # noqa: F401  (fixtures)
from tests.test_squad_skills_runtime import assets, no_windows, skills_root, windows  # noqa: F401  (fixtures)

REPO = Path(__file__).resolve().parents[1]
ASSETS = "subagents/files/project-assets/scripts/assets.py"
QUESTION = "What kind of page should the squad build?"
OPTIONS = "dashboard, storybook, landing, admin, magazine, e-commerce"
NO_ASSETS_YET = ("Call choose_assets_folder first: it asks the user which folder this command reads (or none). "
                 "The command did not run.")


# --- check_destination ----------------------------------------------------------------------------------

def test_a_new_folder_passes_and_is_not_made(tmp_path):
    target = tmp_path / "Projects" / "MyWebApp"
    result = sk.check_destination(str(target), [REPO])
    assert result["ok"] and not result["exists"] and result["holds"] == "new folder"
    assert result["folder"] == str(target) and not target.exists() and not target.parent.exists()
    assert result["lines"][0].startswith("✓ a full path") and "can make the folder" in result["lines"][1]


@pytest.mark.parametrize("files, holds", [([], "empty"), (["a.txt", "b/c.txt"], "holds 2 files in 2 folders"),
                                          (["one.md"], "holds 1 file")])
def test_an_existing_folder_says_what_it_holds(tmp_path, files, holds):
    folder = tmp_path / "site"
    folder.mkdir()
    for rel in files:
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text("x", encoding="utf-8")
    result = sk.check_destination(str(folder))
    assert result["ok"] and result["exists"] and result["holds"] == holds
    assert sorted(p.name for p in folder.iterdir()) == sorted({rel.split("/")[0] for rel in files}), "probe removed"


@pytest.mark.parametrize("path, problem", [
    ("", "Type a folder"),
    ("relative\\folder", "is not a full path"),
    ("Q:\\nowhere\\MyWebApp", "The drive Q:\\ does not exist"),
    (str(REPO / "site"), "holds Novous itself"),
    (str(REPO.anchor), "holds Novous itself"),
])
def test_a_bad_destination_is_refused_with_its_reason(path, problem):
    if path.startswith("Q:") and Path("Q:\\").exists():
        pytest.skip("this computer has a Q: drive")
    result = sk.check_destination(path, [REPO])
    assert not result["ok"] and problem in result["problem"] and result["lines"][-1].startswith("✗")


def test_a_file_a_folder_novous_cannot_write_and_a_full_drive_are_refused(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    assert "is a file, not a folder" in sk.check_destination(str(tmp_path / "a.txt"))["problem"]
    with monkeypatch.context() as patch:
        patch.setattr(destination, "_can_write", lambda folder: f"Novous cannot write in {folder}: Access is denied")
        assert "Access is denied" in sk.check_destination(str(tmp_path / "new"))["problem"]
    with monkeypatch.context() as patch:
        patch.setattr(destination.shutil, "disk_usage", lambda path: SimpleNamespace(free=10 * 1024 * 1024))
        assert "Only 10 MB is free" in sk.check_destination(str(tmp_path / "new"))["problem"]


# --- A squad whose member asks ------------------------------------------------------------------------

def save_ask_squad(tools=("choose_project_folder", "choose_assets_folder", "ask_user_choice")):
    squad_architect.save_folder("asksquad", SquadFolderSave(
        name="Ask squad", objective="Ask the user, then work.",
        lead={"agent_id": "ask-lead", "name": "Ask Lead", "prompt": "# Ask Lead\n\n## Role\nYou lead."},
        members=[{"agent_id": "asker", "name": "Asker", "description": "asks the user",
                  "tools": list(tools), "skills": ["subagents/files/project-assets"],
                  "prompt": "# Asker\n\nAsk, then list the assets."}],
        pipeline=PipelineDraft(nodes=[{"agent": "asker", "max_calls": 1}],
                               edges=[["START", "asker"], ["asker", "FINISH"]]),
    ))


TOOLS = {"choose_project_folder": lambda args: choose_project_folder(),
         "choose_assets_folder": lambda args: choose_assets_folder(**args),
         "ask_user_choice": lambda args: ask_user_choice(**args),
         "run_skill": lambda args: run_skill(*args)}


def run_asker(monkeypatch, calls, parameters=None):
    """One Lead run: the asker makes these tool calls for real in its turn. Returns (response, outputs)."""
    seen = []

    def run_agent_turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        with telemetry_bus.agent_context(trace_id, agent_id):
            for tool, args in calls:
                output = TOOLS[tool](args)
                seen.append((tool, json.loads(output)))
                record_live_tool_result(trace_id, agent_id, tool, args if isinstance(args, dict) else
                                        {"script": args[0], "command": args[1]}, output)
        return "DONE: asked."

    monkeypatch.setattr(subagent_runner, "run_agent_turn", run_agent_turn)
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat",
                        FakeModel([delegate("asker", "Ask the user"), finish(), "## Done"]))
    response = pipeline_registry.run_orchestration(OrchestrationRequest(
        squad_id="asksquad", user_query="Ask me", parameters=parameters or {}))
    return response, seen


def notes(trace_id):
    return {entry["title"]: (entry["author"], entry["content"]) for entry in entries(trace_id, "note")}


# --- choose_project_folder: check, confirm, create -----------------------------------------------------

def test_the_confirmed_folder_is_checked_again_and_made_only_then(library, windows, monkeypatch, tmp_path):
    save_ask_squad(("choose_project_folder",))
    target = tmp_path / "Projects" / "MyWebApp"
    windows.project = (str(target), "")
    response, seen = run_asker(monkeypatch, [("choose_project_folder", {})])
    result = seen[0][1]
    assert windows.calls == [("project", "Where should the squad asksquad save this project?", "")]
    assert result["status"] == "chosen" and result["created"] is True and result["holds"] == "new folder"
    assert target.is_dir() and result["project_folder"] == target.resolve().as_posix()
    assert any("can make the folder" in line for line in result["checks"])
    assert notes(response.trace_id)["Project folder"] == ("asker", target.resolve().as_posix())


def test_an_existing_folder_is_used_and_its_files_are_left_alone(library, windows, monkeypatch, tmp_path):
    save_ask_squad(("choose_project_folder",))
    target = tmp_path / "site"
    target.mkdir()
    (target / "keep.txt").write_text("mine", encoding="utf-8")
    windows.project = (str(target), "")
    _, seen = run_asker(monkeypatch, [("choose_project_folder", {})])
    assert seen[0][1]["created"] is False and seen[0][1]["holds"] == "holds 1 file"
    assert (target / "keep.txt").read_text(encoding="utf-8") == "mine"


def test_a_closed_window_makes_nothing(library, windows, monkeypatch, tmp_path):
    save_ask_squad(("choose_project_folder",))
    windows.project = (None, "The project folder window was closed; no folder was chosen or made.")
    _, seen = run_asker(monkeypatch, [("choose_project_folder", {})])
    assert seen[0][1] == {"status": "error", "problem": "The project folder window was closed; no folder was chosen "
                                                        "or made. Reply BLOCKED with this reason."}
    assert not (tmp_path / "out").exists()


def test_a_scripted_folder_gets_the_same_checks(library, monkeypatch, tmp_path):
    save_ask_squad(("choose_project_folder",))
    no_windows(monkeypatch)
    if Path("Q:\\").exists():
        pytest.skip("this computer has a Q: drive")
    _, seen = run_asker(monkeypatch, [("choose_project_folder", {})], {"output_folder": "Q:\\nowhere\\site"})
    assert seen[0][1]["status"] == "error" and "The drive Q:\\ does not exist" in seen[0][1]["problem"]


# --- choose_assets_folder ------------------------------------------------------------------------------

def test_the_chosen_content_folder_is_noted_and_the_next_command_reads_it(library, windows, assets, monkeypatch, tmp_path):
    save_ask_squad()
    (assets / "notes.md").write_text("# Notes", encoding="utf-8")
    response, seen = run_asker(monkeypatch, [
        ("run_skill", (ASSETS, "list_assets", "")), ("choose_project_folder", {}),
        ("run_skill", (ASSETS, "list_assets", "")),
        ("choose_assets_folder", {"question": "Where is the content for the web page?"}),
        ("run_skill", (ASSETS, "list_assets", ""))])
    (_, early), _, (_, before), (_, chosen), (_, listed) = seen
    assert early["status"] == "ERROR" and "choose_project_folder" in early["problem"]
    assert before["status"] == "ERROR" and before["problem"] == NO_ASSETS_YET
    assert chosen == {"status": "chosen", "assets_folder": assets.resolve().as_posix(), "files": 1,
                      "note": 'Saved in the squad notepad as the note "Assets folder". Every later skill command in '
                              "this run reads it."}
    assert windows.calls[1] == ("folder", "Asker asks", "Where is the content for the web page?", "", "No content")
    assert listed["status"] == "PASS" and "1 asset file" in listed["result"] and "notes.md" in listed["output"]
    assert notes(response.trace_id)["Assets folder"] == ("asker", assets.resolve().as_posix())
    assert skills_host.last_paths(SkillsHost.squad_key("asksquad"))["assets"] == str(assets.resolve())


def test_no_content_is_an_answer_too(library, windows, monkeypatch):
    save_ask_squad()
    windows.folder = (True, "", "No assets for this run.")
    response, seen = run_asker(monkeypatch, [("choose_project_folder", {}), ("choose_assets_folder", {}),
                                             ("run_skill", (ASSETS, "list_assets", ""))])
    assert seen[1][1]["status"] == "chosen" and seen[1][1]["assets_folder"] == "" and seen[1][1]["files"] == 0
    assert seen[2][1]["status"] == "BLOCKED" and "this run has no assets" in seen[2][1]["result"]
    assert notes(response.trace_id)["Assets folder"] == ("asker", "none")


def test_the_content_folder_is_asked_only_after_the_project_folder(library, windows, monkeypatch):
    save_ask_squad()
    _, seen = run_asker(monkeypatch, [("choose_assets_folder", {})])
    assert seen[0][1] == {"status": "error", "problem": "No project folder has been chosen in this run yet: asker "
                                                        "chooses it with choose_project_folder first. No window opened."}
    assert [call[0] for call in windows.calls] == []


def test_a_scripted_content_folder_must_exist_and_opens_no_window(library, monkeypatch, tmp_path, assets):
    save_ask_squad()
    no_windows(monkeypatch)
    out = tmp_path / "out"
    _, seen = run_asker(monkeypatch, [("choose_project_folder", {}), ("choose_assets_folder", {})],
                        {"output_folder": str(out), "assets_folder": str(tmp_path / "missing")})
    assert "the assets_folder given with the run must be an existing folder" in seen[0][1]["problem"].lower()
    _, seen = run_asker(monkeypatch, [("choose_project_folder", {}), ("choose_assets_folder", {})],
                        {"output_folder": str(out), "assets_folder": str(assets)})
    assert seen[1][1]["status"] == "chosen" and seen[1][1]["assets_folder"] == assets.resolve().as_posix()


def test_a_member_without_the_tool_is_not_held_back(library, windows, monkeypatch):
    save_ask_squad(("choose_project_folder",))
    _, seen = run_asker(monkeypatch, [("choose_project_folder", {}), ("run_skill", (ASSETS, "list_assets", ""))])
    assert seen[1][1]["status"] in ("PASS", "BLOCKED")


# --- ask_user_choice -------------------------------------------------------------------------------------

def test_the_user_answers_a_question_and_novous_notes_it(library, windows, monkeypatch):
    save_ask_squad()
    windows.choice = ("landing", "")
    response, seen = run_asker(monkeypatch, [("ask_user_choice", {"question": QUESTION, "options": OPTIONS})])
    assert seen[0][1] == {"status": "chosen", "answer": "landing",
                          "note": f'Saved in the squad notepad as your note "{QUESTION}".'}
    assert windows.calls == [("choice", "Asker asks", QUESTION,
                              ["dashboard", "storybook", "landing", "admin", "magazine", "e-commerce"])]
    assert notes(response.trace_id)[QUESTION] == ("asker", "landing")


@pytest.mark.parametrize("answer, problem", [
    (("blog", ""), "The answer 'blog' is not one of the options: dashboard, storybook"),
    ((None, "The question window was closed without an answer."), "The question window was closed without an answer."),
])
def test_an_answer_outside_the_options_or_a_closed_window_is_an_error(library, windows, monkeypatch, answer, problem):
    save_ask_squad()
    windows.choice = answer
    _, seen = run_asker(monkeypatch, [("ask_user_choice", {"question": QUESTION, "options": OPTIONS})])
    assert seen[0][1]["status"] == "error" and problem in seen[0][1]["problem"]
    assert seen[0][1]["problem"].endswith("Reply BLOCKED with this reason.")


def test_a_question_needs_two_options(library, windows, monkeypatch):
    save_ask_squad()
    _, seen = run_asker(monkeypatch, [("ask_user_choice", {"question": QUESTION, "options": "dashboard"})])
    assert seen[0][1]["status"] == "error" and "at least two options" in seen[0][1]["problem"]
    assert windows.calls == []


def test_a_scripted_run_answers_by_agent_and_case_is_forgiven(library, monkeypatch):
    save_ask_squad()
    no_windows(monkeypatch)
    response, seen = run_asker(monkeypatch, [("ask_user_choice", {"question": QUESTION, "options": OPTIONS})],
                               {"choices": {"asker": "E-Commerce"}})
    assert seen[0][1]["answer"] == "e-commerce"
    assert notes(response.trace_id)[QUESTION] == ("asker", "e-commerce")
