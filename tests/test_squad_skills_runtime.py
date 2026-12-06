"""Skills for agents inside Novous: run_skill through real CodeBuilder, the agent files and prompts, the save
rules, the routes, the two run windows (output folder, assets path), and Lead squad runs whose members run
skills (the Lead model and the members' turns are scripted, so no Ollama server is needed; the skill
commands themselves really run).

Every test works on a copy of library/skills-for-agents and its own remembered-paths file, so a skill call
never leaves run data in the repository's skill folders."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

import server
from conftest import ignore_skill_runtime
from core_engine.logic_core_engine import agent_library
from orchestration import logic_orchestration
from orchestration.logic_orchestration import (
    RUN_STOPPED_NO_FOLDERS, SkillsHost, record_live_tool_result, run_skill, skills_host, subagent_runner,
    telemetry_bus,
)
from scratchpadMemory.logic_scratchpadMemory import squad_scratchpad
from squad_skills import interface as sk
from squads.logic_squads import squad_architect
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave
from tests.test_lead_pattern import FakeModel, delegate, entries, finish, library  # noqa: F401  (fixtures)
from orchestration.schemas_orchestration import OrchestrationRequest
from orchestration.logic_orchestration import pipeline_registry

REPO_SKILLS = Path(__file__).resolve().parents[1] / "library" / "skills-for-agents"
ASSETS_SKILL = "subagents/files/project-assets/scripts/assets.py"
CHECKS_SKILL = "subagents/code-checks/python-project/scripts/python_checks.py"
REPORT_SKILL = "squad/documents/markdown-report/scripts/report.py"
SKILLS = ("subagents/files/project-assets", "subagents/code-checks/python-project")
QUERY = "Copy the run's assets and check them"
OUTPUT_TITLE = "Where should the squad skillsquad save this run's output?"
ASSETS_TITLE = "Assets for the squad skillsquad"


# --- Fixtures --------------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def skills_root(tmp_path, monkeypatch):
    """A copy of library/skills-for-agents (plus one Markdown-agent skill in agents/), and a fresh file of
    remembered paths."""
    root = tmp_path / "skills"
    shutil.copytree(REPO_SKILLS, root, ignore=ignore_skill_runtime)
    shutil.copytree(root / "squad" / "documents" / "markdown-report", root / "agents" / "documents" / "chat-report")
    monkeypatch.setattr(SkillsHost, "root", root)
    monkeypatch.setattr(SkillsHost, "paths_file", tmp_path / "data" / "skill_paths.json")
    monkeypatch.setattr(squad_scratchpad, "PATH", tmp_path / "data" / "squad_scratchpad.json")
    return root


@pytest.fixture
def assets(tmp_path):
    """The folder the user types in the assets window."""
    folder = tmp_path / "my assets"
    folder.mkdir()
    return folder


@pytest.fixture
def windows(tmp_path, assets, monkeypatch):
    """The two run windows: the output folder (answers tmp/out) and the assets path (answers the assets
    folder). Each question is recorded as (window, title, prefilled)."""
    state = SimpleNamespace(calls=[], output=(str(tmp_path / "out"), ""), assets=(True, str(assets), ""),
                            project=None, folder=(True, str(assets), ""), choice=("dashboard", ""))

    def pick(title, initial=""):
        state.calls.append(("output", title, initial))
        return state.output

    def ask(title, initial=""):
        state.calls.append(("assets", title, initial))
        return state.assets

    def confirm(title, initial=""):  # the project folder window a member opens (choose_project_folder)
        state.calls.append(("project", title, initial))
        return state.project if state.project is not None else state.output

    def folder(title, prompt, initial="", none_label=""):  # choose_assets_folder
        state.calls.append(("folder", title, prompt.split("\n")[0], initial, none_label))
        return state.folder

    def choice(title, question, options, initial=""):  # ask_user_choice
        state.calls.append(("choice", title, question, list(options)))
        return state.choice

    monkeypatch.setattr(SkillsHost, "pick_folder", staticmethod(pick))
    monkeypatch.setattr(SkillsHost, "ask_assets", staticmethod(ask))
    monkeypatch.setattr(SkillsHost, "confirm_destination", staticmethod(confirm))
    monkeypatch.setattr(SkillsHost, "ask_folder", staticmethod(folder))
    monkeypatch.setattr(SkillsHost, "ask_choice", staticmethod(choice))
    return state


def no_windows(monkeypatch):
    monkeypatch.setattr(SkillsHost, "pick_folder", staticmethod(lambda *a: pytest.fail("no output window expected")))
    monkeypatch.setattr(SkillsHost, "ask_assets", staticmethod(lambda *a: pytest.fail("no assets window expected")))
    monkeypatch.setattr(SkillsHost, "confirm_destination",
                        staticmethod(lambda *a: pytest.fail("no project folder window expected")))
    monkeypatch.setattr(SkillsHost, "ask_folder", staticmethod(lambda *a: pytest.fail("no folder window expected")))
    monkeypatch.setattr(SkillsHost, "ask_choice", staticmethod(lambda *a: pytest.fail("no question window expected")))


def save_skill_squad(skills=SKILLS, lead_skills=None):
    squad_architect.save_folder("skillsquad", SquadFolderSave(
        name="Skill squad", objective="Run skills.",
        lead={"agent_id": "skill-lead", "name": "Skill Lead", "prompt": "# Skill Lead\n\n## Role\nYou lead.",
              **({"skills": list(lead_skills)} if lead_skills else {})},
        members=[{"agent_id": "builder", "name": "Builder", "description": "runs the skills", "tools": [],
                  "require_tool_call": False, "skills": list(skills), "prompt": "# Builder\n\nDo the task with your skills."}],
        pipeline=PipelineDraft(nodes=[{"agent": "builder", "max_calls": 2}],
                               edges=[["START", "builder"], ["builder", "FINISH"]]),
    ))


def scripted_builder(monkeypatch, turns):
    """The builder's turns: each runs its run_skill calls for real (as Agent.act would, recording the
    evidence), then replies with the scripted text."""
    state = SimpleNamespace(prompts=[], outputs=[])

    def run_agent_turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        state.prompts.append(prompt)
        calls, reply = turns.pop(0)
        with telemetry_bus.agent_context(trace_id, agent_id):
            for script, command, args in calls:
                output = run_skill(script, command, args)
                state.outputs.append(json.loads(output))
                record_live_tool_result(trace_id, agent_id, "run_skill",
                                        {"script": script, "command": command, "args": args}, output)
        return reply

    monkeypatch.setattr(subagent_runner, "run_agent_turn", run_agent_turn)
    return state


def run_squad(parameters=None):
    return pipeline_registry.run_orchestration(OrchestrationRequest(squad_id="skillsquad", user_query=QUERY,
                                                                    parameters=parameters or {}))


def put_asset(folder: Path, rel: str, text: str) -> None:
    path = folder / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))   # exact bytes: no Windows line-ending change


# --- Every skill's own cases, through real CodeBuilder ------------------------------------------------

@pytest.mark.parametrize("skill_id", sorted(sk.all_skills(REPO_SKILLS)))
def test_every_built_in_skill_passes_its_own_cases_in_codebuilder(skill_id, skills_root):
    cases, problems = skills_host.run_cases(skills_host.skill(skill_id))
    assert not problems and cases
    failed = [(case["name"], case["line"], case["problems"]) for case in cases if not case["ok"]]
    assert not failed, failed
    assert all(not Path(skills_host.skill(skill_id).folder, name).exists() for name in ("input", "output")), \
        "test cases do not use the skill's working folders"


def test_the_template_passes_its_cases_once_copied(tmp_path):
    target = tmp_path / "copy" / "subagents" / "examples" / "hello-skill"
    shutil.copytree(REPO_SKILLS / "_template", target)
    cases, problems = sk.run_cases(sk.load_skill(target, "examples", "subagents"), SkillsHost.execute)
    assert not problems and cases and all(case["ok"] for case in cases), cases


# --- Agent files, prompts and the save rules -------------------------------------------------------------

def test_the_builder_saves_skills_and_the_member_gets_run_skill_and_its_calls(library):
    save_skill_squad()
    data = yaml.safe_load((library / "squads" / "skillsquad" / "builder.yaml").read_text(encoding="utf-8"))
    assert data["skills"] == list(SKILLS)
    assert data["tools"] == [], "run_skill is added when the agent is loaded, not written into the file"
    node = squad_architect.folder_detail("skillsquad")["nodes"]["builder"]
    assert node["skills"] == list(SKILLS)
    meta, body = subagent_runner.load_agent("builder")
    profile = subagent_runner._build_profile("builder", meta, body)
    assert profile.tools == ["run_skill"] and profile.extras["pinned_tools"] == ["run_skill"]
    assert profile.system_prompt.count("## Skills") == 1
    assert f'run_skill {{"script": "{CHECKS_SKILL}", "command": "run_tests"}}' in profile.system_prompt
    assert f'"command": "check_required", "args": {{"files": "<files>"}}' in profile.system_prompt
    # A later save that leaves skills out keeps them; [] removes them.
    squad_architect.save_folder("skillsquad", SquadFolderSave(
        name="Skill squad", lead={"agent_id": "skill-lead", "name": "Skill Lead", "prompt": None},
        members=[{"agent_id": "builder", "name": "Builder", "prompt": None}]))
    assert squad_architect.folder_detail("skillsquad")["nodes"]["builder"]["skills"]
    squad_architect.save_folder("skillsquad", SquadFolderSave(
        name="Skill squad", lead={"agent_id": "skill-lead", "name": "Skill Lead", "prompt": None},
        members=[{"agent_id": "builder", "name": "Builder", "prompt": None, "skills": []}]))
    assert "skills" not in yaml.safe_load((library / "squads" / "skillsquad" / "builder.yaml").read_text(encoding="utf-8"))


def test_a_sub_agent_may_take_skills_from_squad_and_subagents(library):
    save_skill_squad(skills=("squad/documents/markdown-report", "subagents/files/project-assets"))
    meta, body = subagent_runner.load_agent("builder")
    assert REPORT_SKILL in subagent_runner._build_profile("builder", meta, body).system_prompt


@pytest.mark.parametrize("skills, lead_skills, message", [
    (("nope/none",), None, "there is no skill nope/none in library/skills-for-agents"),
    (("files/project-assets",), None, "there is no skill files/project-assets"),   # the old id, without the kind
    (("agents/documents/chat-report",), None, "is not for sub-agents; a sub-agent takes skills from squad/ or subagents/"),
    (("subagents/files/project-assets",), ("subagents/files/project-assets",), "the Lead decides the steps"),
])
def test_skills_are_refused_where_they_cannot_work(library, skills, lead_skills, message):
    with pytest.raises(ValueError, match=message):
        save_skill_squad(skills, lead_skills)


def test_a_markdown_agent_takes_skills_from_squad_and_agents_only(tmp_path):
    path = tmp_path / "helper.md"
    path.write_text("---\nid: helper\nname: Helper\nmode: agent\ntools: []\nskills:\n"
                    "  - squad/documents/markdown-report\n  - agents/documents/chat-report\n"
                    "  - subagents/files/project-assets\n"
                    "---\n# Helper\n\n## Role\nBuild reports.\n", encoding="utf-8")
    profile = agent_library.load_agent_definition_from_md(path)
    assert profile.tools == ["run_skill"]
    assert profile.extras["skills"] == ["squad/documents/markdown-report", "agents/documents/chat-report"]
    assert profile.extras["skills_refused"] == ["subagents/files/project-assets"]
    assert "NO TOOLS" not in profile.system_prompt and "## Skills" in profile.system_prompt
    assert REPORT_SKILL in profile.system_prompt and ASSETS_SKILL not in profile.system_prompt


# --- run_skill itself ------------------------------------------------------------------------------------

def test_run_skill_runs_only_the_agents_own_skills_through_its_working_folders(library, assets, skills_root, tmp_path):
    save_skill_squad()
    put_asset(assets, "notes/a.md", "# A\n")
    out = tmp_path / "out"
    skills_host.start_run("tr_direct", sk.Folders(str(out), str(assets)))
    try:
        with telemetry_bus.agent_context("tr_direct", "builder"):
            listed = json.loads(run_skill(ASSETS_SKILL, "list_assets"))
            copied = json.loads(run_skill(ASSETS_SKILL, "copy_assets", '{"files": "notes/a.md"}'))
            other = json.loads(run_skill(REPORT_SKILL, "build_report", {"title": "x"}))
            bad = json.loads(run_skill(ASSETS_SKILL, "check_required", {"files": "<files>"}))
        with telemetry_bus.agent_context("tr_direct", "skill-lead"):
            lead = json.loads(run_skill(ASSETS_SKILL, "list_assets"))
    finally:
        skills_host.end_run("tr_direct")
    assert listed["status"] == "PASS" and listed["result"] == "RESULT: PASS list_assets: 1 asset file"
    assert copied["status"] == "PASS" and copied["saved"] == ["notes/a.md"] and (out / "notes" / "a.md").is_file()
    skill = skills_root / "subagents" / "files" / "project-assets"
    assert (skill / "input" / "notes" / "a.md").is_file() and (skill / "output" / "notes" / "a.md").is_file(), \
        "the call ran in the skill's own input/ and output/ folders"
    assert other["status"] == "ERROR" and "is not a script of your skills" in other["problem"]
    assert bad["status"] == "ERROR" and "placeholder" in bad["problem"]
    assert lead["status"] == "ERROR" and "has none" in lead["problem"]


def test_outside_a_run_that_chose_its_folders_the_user_is_asked_once(library, windows, assets, tmp_path):
    save_skill_squad()
    with telemetry_bus.agent_context("tr_chat", "builder"):
        first = json.loads(run_skill(ASSETS_SKILL, "copy_templates", {"name": "readme"}))
        again = json.loads(run_skill(ASSETS_SKILL, "check_required", {"files": "README.md"}))
    skills_host.end_run("tr_chat")
    assert first["status"] == again["status"] == "PASS"
    assert [call[0] for call in windows.calls] == ["output", "assets"], "both windows, once"
    assert skills_host.last_paths("agent:builder") == {"output": str(tmp_path / "out"), "assets": str(assets)}
    windows.output = (None, "No output folder was chosen.")
    with telemetry_bus.agent_context("tr_chat_2", "builder"):
        refused = json.loads(run_skill(ASSETS_SKILL, "list_assets"))
    assert refused["status"] == "ERROR" and refused["problem"] == "No output folder was chosen. The command did not run."
    assert windows.calls[-1] == ("output", "Where should builder save this run's output?", str(tmp_path)), \
        "the window opens next to the last output folder"


# --- Lead squad runs ------------------------------------------------------------------------------------

def test_a_lead_run_asks_for_both_folders_and_the_lead_sees_the_real_result_lines(library, windows, assets, monkeypatch, tmp_path):
    save_skill_squad()
    put_asset(assets, "data.csv", "a,b\n1,2\n")
    model = FakeModel([delegate("builder", "Copy the assets, then check data.csv is there"), finish(), "## Done\nCopied."])
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", model)
    builder = scripted_builder(monkeypatch, [(
        [(ASSETS_SKILL, "copy_assets", ""), (ASSETS_SKILL, "check_required", {"files": "data.csv"})],
        "DONE: RESULT: PASS check_required: the required file is present",
    )])
    response = run_squad()
    assert response.status == "success", response.final_answer
    assert windows.calls == [("output", OUTPUT_TITLE, ""), ("assets", ASSETS_TITLE, "")]
    assert response.result_payload["output_folder"] == str(tmp_path / "out")
    assert response.result_payload["assets_folder"] == str(assets)
    assert (tmp_path / "out" / "data.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
    prompt = builder.prompts[0]
    assert "Skill folders:" in prompt and str(tmp_path / "out") in prompt
    assert f"Assets for this run (1 file, from {assets}; every skill command gets a copy in its input/ folder):" in prompt
    assert "- data.csv (8 bytes)" in prompt
    lead_context = model.calls[1]["messages"][-1]["content"]
    assert "Skill results (run by Novous; each command's own RESULT line):" in lead_context
    assert "copy_assets -> PASS: RESULT: PASS copy_assets: copied 1 asset file into the output folder" in lead_context
    assert "Run folders" in [entry["title"] for entry in entries(response.trace_id, "note")]


def test_the_next_run_offers_the_paths_the_last_one_used(library, windows, assets, monkeypatch, tmp_path):
    save_skill_squad()
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", FakeModel([finish("blocked"), "## Blocked"] * 2))
    run_squad()
    run_squad()
    assert windows.calls[2:] == [("output", OUTPUT_TITLE, str(tmp_path)), ("assets", ASSETS_TITLE, str(assets))]
    paths = TestClient(server.app).get("/api/skill-paths/skillsquad").json()
    assert paths["output"] == str(tmp_path / "out") and paths["assets"] == str(assets) and paths["assets_exists"]


def test_a_member_that_quotes_a_result_no_command_printed_fails_its_task(library, windows, monkeypatch):
    save_skill_squad()
    model = FakeModel([delegate("builder", "Check the project compiles"), finish("blocked"), "## Blocked"])
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", model)
    scripted_builder(monkeypatch, [([(CHECKS_SKILL, "compile_all", "")], "DONE: RESULT: PASS compile_all: 3 files compile")])
    response = run_squad()
    task = response.result_payload["ledger"][0]
    assert task["status"] == "failed" and "but compile_all printed" in task["error"]
    assert "RESULT: BLOCKED compile_all: there is no .py file in the output folder" in task["error"]
    lead_context = model.calls[1]["messages"][-1]["content"]
    assert "Failed: Your reply says" in lead_context and "compile_all -> BLOCKED" in lead_context


def test_a_blocked_reply_quoting_a_line_no_command_printed_fails_as_a_misreport(library, windows, assets, monkeypatch):
    """Seen live: both commands said PASS, and the member replied "BLOCKED: RESULT: BLOCKED: No assets to copy."."""
    save_skill_squad()
    put_asset(assets, "data.csv", "a,b\n")
    model = FakeModel([delegate("builder", "Copy the assets"), finish("blocked"), "## Blocked"])
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", model)
    scripted_builder(monkeypatch, [([(ASSETS_SKILL, "list_assets", ""), (ASSETS_SKILL, "copy_assets", "")],
                                    "BLOCKED: RESULT: BLOCKED: No assets to copy.")])
    task = run_squad().result_payload["ledger"][0]
    assert task["status"] == "failed" and "but no command printed that" in task["error"]
    assert "RESULT: PASS copy_assets: copied 1 asset file into the output folder" in task["error"]


def test_an_honest_blocked_reply_fails_the_task_with_its_own_words_and_the_real_lines(library, windows, monkeypatch):
    save_skill_squad()
    model = FakeModel([delegate("builder", "Run the tests"), finish("blocked"), "## Blocked"])
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", model)
    scripted_builder(monkeypatch, [([(CHECKS_SKILL, "run_tests", "")], "BLOCKED: RESULT: BLOCKED run_tests: zero tests ran")])
    response = run_squad()
    task = response.result_payload["ledger"][0]
    assert task["status"] == "failed" and task["error"].startswith("BLOCKED: RESULT: BLOCKED run_tests")
    assert "run_tests -> BLOCKED: RESULT: BLOCKED run_tests: zero tests ran" in model.calls[1]["messages"][-1]["content"]


def test_no_output_folder_stops_the_run_before_any_agent_works(library, windows, monkeypatch):
    save_skill_squad()
    windows.output = (None, "No output folder was chosen.")
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", FakeModel([]))
    builder = scripted_builder(monkeypatch, [])
    response = run_squad()
    assert response.status == "cancelled" and response.final_answer.startswith(RUN_STOPPED_NO_FOLDERS)
    assert "No output folder was chosen." in response.final_answer
    assert [call[0] for call in windows.calls] == ["output"], "the assets window is not asked after a cancel"
    assert builder.prompts == [] and response.result_payload["ledger"] == []
    assert [entry["title"] for entry in entries(response.trace_id, "note")] == ["No run folders"]


def test_closing_the_assets_window_stops_the_run_and_no_assets_is_allowed(library, windows, monkeypatch):
    save_skill_squad()
    windows.assets = (False, "", "The assets window was closed without an answer.")
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", FakeModel([]))
    stopped = run_squad()
    assert stopped.status == "cancelled" and "Choose No assets to run without them." in stopped.final_answer
    windows.assets = (True, "", "No assets for this run.")
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat",
                        FakeModel([delegate("builder", "List the assets"), finish("blocked"), "## Blocked"]))
    builder = scripted_builder(monkeypatch, [([(ASSETS_SKILL, "list_assets", "")], "BLOCKED: RESULT: BLOCKED list_assets: x")])
    response = run_squad()
    assert response.result_payload["assets_folder"] == ""
    assert "Assets for this run: none." in builder.prompts[0]
    assert builder.outputs[0]["status"] == "BLOCKED", "the skill itself says there are no assets"


def test_a_scripted_run_can_give_its_folders_instead_of_the_windows(library, assets, monkeypatch, tmp_path):
    save_skill_squad()
    no_windows(monkeypatch)
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", FakeModel([finish("blocked"), "## Blocked"] * 2))
    given = tmp_path / "given out"
    response = run_squad({"output_folder": str(given), "assets_folder": str(assets)})
    assert response.result_payload["output_folder"] == str(given)
    assert response.result_payload["assets_folder"] == str(assets)
    without = run_squad({"output_folder": str(given), "assets_folder": ""})
    assert without.result_payload["assets_folder"] == ""
    for parameters, message in (({"output_folder": "out", "assets_folder": ""}, "must be a full path"),
                                ({"output_folder": str(given), "assets_folder": str(tmp_path / "nope")},
                                 "must be an existing folder")):
        stopped = run_squad(parameters)
        assert stopped.status == "cancelled" and message in entries(stopped.trace_id, "note")[0]["content"]


def test_a_squad_without_skills_never_opens_a_window(library, monkeypatch):
    from tests.test_lead_pattern import save_squad
    save_squad()
    no_windows(monkeypatch)
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat",
                        FakeModel([delegate("researcher", "Find sources"), finish("blocked"), "## Blocked"]))
    monkeypatch.setattr(subagent_runner, "run_agent_turn", lambda *a, **k: "sources")
    response = pipeline_registry.run_orchestration(OrchestrationRequest(squad_id="research", user_query="q"))
    assert "output_folder" not in response.result_payload


# --- Routes -------------------------------------------------------------------------------------------

def test_the_skills_routes(library, assets):
    client = TestClient(server.app)
    catalog = client.get("/api/skills-for-agents").json()
    assert catalog["root"] == "library/skills-for-agents"
    assert [kind["id"] for kind in catalog["kinds"]] == ["squad", "agents", "subagents", "micro-agents"]
    assert [kind["runnable"] for kind in catalog["kinds"]] == [True, True, True, True], "micro agents run skills too"
    subagents = next(kind for kind in catalog["kinds"] if kind["id"] == "subagents")
    assert [c["id"] for c in subagents["categories"]] == ["code-checks", "files"]
    detail = client.get("/api/skills-for-agents/squad/documents/markdown-report").json()
    assert detail["ok"] and detail["has_cases"] and detail["kind"] == "squad"
    assert detail["prompt_section"].startswith("## Skills")
    code = client.get("/api/skills-for-agents/squad/documents/markdown-report/code").json()
    assert [f["path"] for f in code["files"]] == ["squad/documents/markdown-report/SKILL.md",
                                                 "squad/documents/markdown-report/tests/cases.json",
                                                 "squad/documents/markdown-report/scripts/report.py"]
    tested = client.post("/api/skills-for-agents/squad/documents/markdown-report/test").json()
    assert tested["total"] and tested["passed"] == tested["total"], tested
    assert client.get("/api/skills-for-agents/squad/nope/none").status_code == 404
    assert client.post("/api/skills-for-agents/squad/nope/none/test").status_code == 404
    assert client.get("/api/skill-paths/nosquad").status_code == 404
    save_skill_squad()
    assert client.get("/api/skill-paths/skillsquad").json() == {
        "squad_id": "skillsquad", "output": "", "assets": "", "assets_exists": False, "files": []}
    put_asset(assets, "x.txt", "x")
    skills_host.remember(SkillsHost.squad_key("skillsquad"), "E:\\out", str(assets))
    paths = client.get("/api/skill-paths/skillsquad").json()
    assert paths["assets"] == str(assets) and paths["files"] == [{"path": "x.txt", "bytes": 1}]
