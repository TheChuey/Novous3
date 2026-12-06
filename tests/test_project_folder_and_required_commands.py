"""Three generic features a skill-driven squad uses (first used by the Skill Software Squad):

- choose_project_folder: a member asks the user for the project folder in its own turn (no window at the run
  start); Novous makes it the run's folder and writes the exact path to the squad notepad.
- works_in: output-folder skills run in that folder itself (real CodeBuilder: a real .venv is made).
- required_commands: a member that replied without running a listed skill command gets one fresh retry that
  names the exact call; a second miss fails the task.
- micro agents that run skill commands, through Novous: their calls run in the run's folder and the Lead sees
  their RESULT lines.

Lead and member turns are scripted (no Ollama); the skill commands really run on a copy of the skills library."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from orchestration import logic_orchestration
from orchestration.logic_orchestration import (
    MicroAgentsHost, RequiredCommandNotRun, SkillsHost, choose_project_folder, micro_host, pipeline_registry,
    record_live_tool_result, run_skill, skills_host, subagent_runner, telemetry_bus,
)
from orchestration.schemas_orchestration import OrchestrationRequest
from scratchpadMemory.logic_scratchpadMemory import squad_scratchpad
from squad_skills import interface as sk
from squads.logic_squads import squad_architect
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave
from tests.test_lead_pattern import FakeModel, delegate, entries, finish, library  # noqa: F401  (fixtures)
from tests.test_squad_skills_runtime import assets, no_windows, skills_root, windows  # noqa: F401  (fixtures)
from tools.logic_tools import read_squad_scratchpad

REPO = Path(__file__).resolve().parents[1]
PROJECT = "squad/project/project-setup/scripts/project.py"
VENV = "squad/python-env/python-venv/scripts/venv.py"
START = {"name": "hello-world", "packages": "pywebview"}
PICK_TITLE = "Where should the squad softsquad save this project?"
NOT_CHOSEN = ("No project folder has been chosen in this run yet: chooser chooses it with choose_project_folder "
              "before any skill command runs. The command did not run.")


def save_soft_squad(micro=None, required=None):
    squad_architect.save_folder("softsquad", SquadFolderSave(
        name="Soft squad", objective="Set up a project.",
        lead={"agent_id": "soft-lead", "name": "Soft Lead", "prompt": "# Soft Lead\n\n## Role\nYou lead."},
        members=[{"agent_id": "chooser", "name": "Chooser", "description": "starts the project",
                  "tools": ["choose_project_folder"], "skills": ["squad/project/project-setup"],
                  **({"required_commands": required} if required is not None else {}),
                  "prompt": "# Chooser\n\nChoose the folder, then start the project."},
                 {"agent_id": "env", "name": "Env", "description": "sets up the environment",
                  "tools": ["read_squad_scratchpad"], "skills": ["squad/python-env/python-venv"],
                  "prompt": "# Env\n\nRead the project folder note."}],
        pipeline=PipelineDraft(nodes=[{"agent": "chooser", "max_calls": 2}, {"agent": "env", "max_calls": 2}],
                               edges=[["START", "chooser"], ["chooser", "env"], ["env", "FINISH"]],
                               micro=micro or {}),
    ))


def run_soft(parameters=None):
    return pipeline_registry.run_orchestration(OrchestrationRequest(
        squad_id="softsquad", user_query="Create a web page that says hello world", parameters=parameters or {}))


def scripted_members(monkeypatch, turns):
    """Each member turn runs its tool calls for real (as Agent.act would, recording the evidence), then
    replies with the scripted text."""
    state = SimpleNamespace(prompts={}, outputs=[])
    tools = {"choose_project_folder": lambda args: choose_project_folder(),
             "read_squad_scratchpad": lambda args: read_squad_scratchpad(**args),
             "run_skill": lambda args: run_skill(*args)}

    def run_agent_turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        state.prompts.setdefault(agent_id, []).append(prompt)
        calls, reply = turns.pop(0)
        with telemetry_bus.agent_context(trace_id, agent_id):
            for tool, args in calls:
                output = tools[tool](args)
                state.outputs.append((agent_id, tool, output))
                record_live_tool_result(trace_id, agent_id, tool, args if isinstance(args, dict) else
                                        {"script": args[0], "command": args[1], "args": args[2]}, output)
        return reply

    monkeypatch.setattr(subagent_runner, "run_agent_turn", run_agent_turn)
    return state


def outputs(state, tool):
    return [json.loads(out) for _, name, out in state.outputs if name == tool]


# --- choose_project_folder ------------------------------------------------------------------------------

def test_a_member_chooses_the_project_folder_in_its_turn_and_novous_notes_the_exact_path(library, windows, monkeypatch, tmp_path):
    save_soft_squad()
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", FakeModel(
        [delegate("chooser", "Start the project hello-world"), delegate("env", "Read the project folder"), finish(), "## Done"]))
    state = scripted_members(monkeypatch, [
        ([("choose_project_folder", {}), ("run_skill", (PROJECT, "start_project", START)), ("choose_project_folder", {})],
         "DONE: the project is started."),
        ([("read_squad_scratchpad", {"agent": "chooser", "title": "Project folder"})], "DONE: read it."),
    ])
    response = run_soft()
    assert response.status == "success", response.final_answer
    out = (tmp_path / "out").resolve()
    assert windows.calls == [("project", PICK_TITLE, "")], "one window, in the member's turn, and no assets window"
    first, again = outputs(state, "choose_project_folder")
    checks = first.pop("checks")
    assert first == {"status": "chosen", "project_folder": out.as_posix(), "created": True, "holds": "new folder",
                     "note": 'Saved in the squad notepad as the note "Project folder". Every skill command in this run '
                             "works in this folder."}
    assert checks[0].startswith("✓ a full path") and any("can make the folder" in line for line in checks)
    assert again["project_folder"] == out.as_posix() and "no window opened" in again["note"]
    assert outputs(state, "run_skill")[0]["status"] == "PASS" and (out / "project.json").is_file()
    note = next(entry for entry in entries(response.trace_id, "note") if entry["title"] == "Project folder")
    assert (note["author"], note["content"]) == ("chooser", out.as_posix()), "Novous writes it, with forward slashes"
    assert out.as_posix() in state.outputs[-1][2], "the next member reads it from the notepad"
    assert "Project folder: not chosen yet. Call choose_project_folder first" in state.prompts["chooser"][0]
    assert f"Output folder (chosen for this run" in state.prompts["env"][0] and str(out) in state.prompts["env"][0]
    assert response.result_payload["output_folder"] == str(out)
    assert skills_host.last_paths(SkillsHost.squad_key("softsquad"))["output"] == str(out), "offered next time"


def test_a_skill_command_before_the_folder_is_chosen_is_refused_and_names_who_chooses(library, windows, monkeypatch):
    save_soft_squad()
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat",
                        FakeModel([delegate("chooser", "Start the project"), finish("blocked"), "## Blocked"]))
    state = scripted_members(monkeypatch, [(
        [("run_skill", (PROJECT, "start_project", START)), ("choose_project_folder", {}),
         ("run_skill", (PROJECT, "start_project", START))], "DONE: started.")])
    run_soft()
    early, late = outputs(state, "run_skill")
    assert early["status"] == "ERROR" and early["problem"] == NOT_CHOSEN
    assert late["status"] == "PASS"


def test_a_scripted_run_gives_the_project_folder_and_no_window_opens(library, monkeypatch, tmp_path):
    save_soft_squad()
    no_windows(monkeypatch)
    given = tmp_path / "given project"
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat",
                        FakeModel([delegate("chooser", "Start the project"), finish("blocked"), "## Blocked"]))
    state = scripted_members(monkeypatch, [([("choose_project_folder", {})], "DONE: chosen.")])
    response = run_soft({"output_folder": str(given)})
    assert outputs(state, "choose_project_folder")[0]["project_folder"] == given.resolve().as_posix()
    assert given.is_dir() and response.result_payload["output_folder"] == str(given.resolve())


@pytest.mark.parametrize("answer, message", [
    ((None, "No output folder was chosen."), "No output folder was chosen. Reply BLOCKED with this reason."),
    ((str(REPO / "my-project"), ""), "holds Novous itself (or is inside it); choose a folder of its own. Reply BLOCKED"),
])
def test_a_closed_window_or_a_folder_inside_novous_is_refused(library, windows, monkeypatch, answer, message):
    windows.output = answer
    squad_scratchpad.begin("tr_choose", "softsquad", "q")
    skills_host.defer_folders("tr_choose", "squad:softsquad", "the squad softsquad", {}, ["chooser"])
    try:
        with telemetry_bus.agent_context("tr_choose", "chooser"):
            result = json.loads(choose_project_folder())
    finally:
        skills_host.end_run("tr_choose")
    assert result["status"] == "error" and message in result["problem"]
    assert not (REPO / "my-project").exists()


# --- works_in: output-folder, for real --------------------------------------------------------------------

def test_create_venv_makes_a_working_venv_in_the_project_folder_itself(tmp_path):
    project = tmp_path / "hello world"
    project.mkdir()
    skill = skills_host.skill("squad/python-env/python-venv")
    call, problems = sk.check_call([skill], VENV, "create_venv", {"project_folder": project.as_posix()})
    assert call is not None, problems
    made = skills_host.run(call, sk.Folders(str(project)))
    assert made.status == "PASS" and made.saved == [".venv/"], made.for_agent()
    python = project / ".venv" / ("Scripts/python.exe" if (project / ".venv" / "Scripts").is_dir() else "bin/python")
    assert python.is_file()
    again = skills_host.run(call, sk.Folders(str(project)))
    assert again.status == "PASS" and ".venv is already there" in again.line
    inside = skills_host.run(call, sk.Folders(str(REPO / "hello")))
    assert inside.status == "ERROR" and "holds Novous itself" in inside.problem and not (REPO / "hello").exists()


# --- required_commands -----------------------------------------------------------------------------------

def ran(command, status="PASS", skill="squad/project/project-setup"):
    return json.dumps({"status": status, "skill": skill, "command": command, "seconds": 0.1,
                       "result": f"RESULT: {status} {command}: done"})


def scripted_thinking(monkeypatch, trace_id, turns):
    """Agent.think stand-in: each fresh agent records its scripted run_skill results, then replies."""
    seen = []

    def think(self, message):
        results, reply = turns[len(seen)]
        seen.append(message)
        for agent, output in results:
            record_live_tool_result(trace_id, agent, "run_skill", {"command": "x"}, output)
        return reply
    monkeypatch.setattr(logic_orchestration.Agent, "think", think)
    return seen


def test_a_member_that_skipped_its_required_command_gets_one_retry_naming_the_exact_call(library, monkeypatch):
    save_soft_squad(required=["start_project"])
    squad_scratchpad.begin("tr_required", "softsquad", "q")
    seen = scripted_thinking(monkeypatch, "tr_required", [
        ([], "DONE: the project is started."),
        ([("chooser", ran("start_project"))], "DONE: started."),
    ])
    assert subagent_runner.run_agent_turn("chooser", "Start the project.", trace_id="tr_required") == "DONE: started."
    assert len(seen) == 2
    assert seen[1].startswith("Start the project.\n\n[Required] Your last reply came before you ran start_project. "
                              "Run it now with run_skill, exactly like this:\nrun_skill ")
    assert f'"script": "{PROJECT}", "command": "start_project"' in seen[1]
    assert seen[1].endswith("Then reply with the RESULT line it printed.")


def test_a_refused_call_or_another_agents_run_does_not_count_and_a_second_miss_fails(library, monkeypatch):
    save_soft_squad(required=["start_project"])
    squad_scratchpad.begin("tr_required_2", "softsquad", "q")
    refused = json.dumps({"status": "ERROR", "skill": "squad/project/project-setup", "command": "start_project",
                          "problem": "No project folder has been chosen in this run yet."})
    scripted_thinking(monkeypatch, "tr_required_2", [
        ([("chooser", refused), ("env", ran("start_project"))], "DONE: started."),
        ([], "DONE: started, really."),
    ])
    with pytest.raises(RequiredCommandNotRun, match=r"chooser replied without running its required skill command "
                                                    r"start_project, even after a retry that named the exact call"):
        subagent_runner.run_agent_turn("chooser", "Start the project.", trace_id="tr_required_2")


def test_a_blocked_reply_and_a_blocked_command_need_no_retry(library, monkeypatch):
    save_soft_squad(required=["squad/project/project-setup:start_project"])
    squad_scratchpad.begin("tr_required_3", "softsquad", "q")
    seen = scripted_thinking(monkeypatch, "tr_required_3", [
        ([], "BLOCKED: No project folder was chosen."),
    ])
    assert subagent_runner.run_agent_turn("chooser", "Start.", trace_id="tr_required_3").startswith("BLOCKED")
    squad_scratchpad.begin("tr_required_4", "softsquad", "q")
    seen = scripted_thinking(monkeypatch, "tr_required_4", [([("chooser", ran("start_project", "BLOCKED"))], "DONE")])
    subagent_runner.run_agent_turn("chooser", "Start.", trace_id="tr_required_4")
    assert len(seen) == 1, "a command that ran and printed BLOCKED was run"


def test_outside_a_squad_run_there_is_no_retry(library, monkeypatch):
    save_soft_squad(required=["start_project"])
    seen = scripted_thinking(monkeypatch, "", [([], "DONE")])
    assert subagent_runner.run_agent_turn("chooser", "Start.") == "DONE" and len(seen) == 1


@pytest.mark.parametrize("member, message", [
    ({"required_commands": ["make_coffee"]}, "required_commands: make_coffee: not a command of these skills "
                                             "(their commands: start_project, check_project)"),
    ({"skills": [], "required_commands": ["start_project"]}, "required_commands lists skill commands, but the agent has no skills"),
])
def test_required_commands_must_be_commands_of_the_agents_skills(library, member, message):
    draft = {"agent_id": "chooser", "name": "Chooser", "tools": ["choose_project_folder"],
             "skills": ["squad/project/project-setup"], "prompt": "# Chooser", **member}
    with pytest.raises(ValueError, match=message.replace("(", r"\(").replace(")", r"\)")):
        squad_architect.save_folder("softsquad", SquadFolderSave(
            name="Soft squad", objective="x",
            lead={"agent_id": "soft-lead", "name": "Soft Lead", "prompt": "# Soft Lead\n\n## Role\nYou lead."},
            members=[draft], pipeline=PipelineDraft(nodes=[{"agent": "chooser"}],
                                                    edges=[["START", "chooser"], ["chooser", "FINISH"]])))


# --- Micro agents that run skill commands, inside a Lead run ------------------------------------------------

@pytest.fixture
def tester_library(tmp_path, monkeypatch):
    root = tmp_path / "micro_lib"
    root.mkdir()
    (root / "project-tester.yaml").write_text(
        "id: project-tester\nname: Project tester\nrole: checker\nfocus: Check the project was started.\nmodel: t\n"
        "tools: []\ninput: work\nexample: x\nskills: [squad/project/project-setup]\ncommands: [check_project]\n",
        encoding="utf-8")
    monkeypatch.setattr(MicroAgentsHost, "LIBRARY", root)
    return root


def test_a_tester_micro_agent_runs_its_command_in_the_project_folder_and_the_lead_sees_it(library, windows, tester_library, monkeypatch):
    save_soft_squad(micro={"chooser": ["project-tester"]})
    line = "RESULT: PASS check_project: project hello-world is set up with 1 requirement"
    asked = []

    def ask_for(model):
        replies = [{"script": PROJECT, "command": "check_project", "args": {}},
                   {"verdict": "pass", "reason": "the project is set up", "quotes": [line]}]

        def ask(messages, schema):
            asked.append(messages)
            return replies[len(asked) - 1]
        return ask
    monkeypatch.setattr(micro_host, "ask_for", ask_for)
    lead_model = FakeModel([delegate("chooser", "Start the project"), finish("blocked"), "## Blocked"])
    monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", lead_model)
    scripted_members(monkeypatch, [([("choose_project_folder", {}), ("run_skill", (PROJECT, "start_project", START))],
                                    "DONE: started.")])
    response = run_soft()
    task = response.result_payload["ledger"][0]
    assert task["status"] == "done", task
    lead_context = lead_model.calls[1]["messages"][-1]["content"]
    assert f"[micro Project tester] check_project -> PASS: {line}" in lead_context
    checks = [entry["title"] for entry in entries(response.trace_id, "check")]
    assert any(title.startswith("T1 Project tester: pass") for title in checks), checks


def test_the_makers_preview_shows_the_prompt_a_worker_and_a_tester_really_get(library, tester_library):
    worker = (tester_library / "project-tester.yaml").read_text(encoding="utf-8").replace(
        "role: checker", "role: worker").replace("tools: []\n", "tools: []\n", 1)
    shown = micro_host.validate(worker)
    assert shown["ok"] and shown["warnings"] == [], "a worker needs no example"
    assert f'run_skill {{"script": "{PROJECT}", "command": "check_project"}}' in shown["prompt"]
    assert "## Your one job" in shown["prompt"] and "judges their output" not in shown["prompt"]
    tester = micro_host.validate((tester_library / "project-tester.yaml").read_text(encoding="utf-8"))
    assert "--- When every command passed, it judges their output with this prompt ---" in tester["prompt"]
