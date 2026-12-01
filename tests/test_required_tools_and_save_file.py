"""Backup checks for local models in squads: `require_tool_call` (a reply without a tool call gets a
correction ending with the agent's own reminder, then one fresh turn, then the task fails and the
reply is discarded), the reminder shown in the member's context snapshot, and the Save to file
Novous step (named automatically, never overwriting, written in code). Models are scripted."""

import json
from datetime import datetime

import pytest
import yaml

from core_engine import logic_core_engine
from core_engine.logic_core_engine import Agent, agent_library
from core_engine.schemas_core_engine import AgentProfile
from file_manager.logic_file_manager import file_backend
from novous_steps import ToolResult
from novous_steps.steps.check_citations import citation_problems
from orchestration import logic_orchestration
from orchestration.logic_orchestration import (
    LeadPattern, RequiredToolNotCalled, subagent_runner, usage_event_data,
)
from scratchpadMemory.logic_scratchpadMemory import squad_scratchpad
from squads.logic_squads import squad_architect
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave
from tests.test_lead_pattern import (  # noqa: F401  (pytest fixtures)
    FINAL, QUERY, FakeModel, delegate, entries, finish, lead, library, members, run, save_squad,
)

CALL = json.dumps({"name": "read_file", "arguments": {"path": "notes.txt"}})


def required_agent(monkeypatch, replies, reminder="Call read_file now.", rounds=None, extra_tools=False):
    model = FakeModel(replies)
    monkeypatch.setattr(logic_core_engine, "serialized_ollama_chat", model)

    def read_file(path: str) -> str:
        """Read a file."""
        return "file text"

    def write_squad_scratchpad(content: str) -> str:
        """Write a note."""
        return "saved"

    extras = {"require_tool_call": True, **({"tool_reminder": reminder} if reminder else {}),
              **({"max_tool_rounds": rounds} if rounds else {})}
    tools = [read_file, write_squad_scratchpad] if extra_tools else [read_file]
    profile = AgentProfile(id="worker", name="Worker", mode="agent", system_prompt="You work.",
                           tools=[t.__name__ for t in tools], extras=extras)
    return Agent(model="any", tools=tools, profile=profile), model


def user_messages(model):
    return [m["content"] for m in model.calls[-1]["messages"] if m.get("role") == "user"]


# --- The check inside one turn ---------------------------------------------------------------

def test_a_reply_without_a_tool_call_gets_one_correction_ending_with_the_agents_reminder(monkeypatch):
    agent, model = required_agent(monkeypatch, ["From memory: five papers.", CALL, "Based on the file."])
    assert agent.think("Find sources.") == "Based on the file."
    correction = user_messages(model)[1]
    assert correction.startswith("You replied without calling any of your tools, so your answer is not based on "
                                 "real data. Your tools are: read_file.")
    assert correction.endswith("[Reminder] Call read_file now."), "the user's own reminder is the last thing it reads"
    assert agent.failures["no_tool_call"] == 1 and not agent.missed_required_tool
    stats = agent.run_stats()
    assert "no_tool_calls" in stats["flags"] and stats["level"] == "warn"
    assert usage_event_data("worker", stats)["fail_no_tool_call"] == 1


def test_a_turn_that_calls_its_tool_is_not_corrected(monkeypatch):
    agent, model = required_agent(monkeypatch, [CALL, "Based on the file."])
    assert agent.think("Find sources.") == "Based on the file."
    assert len(model.calls) == 2 and "no_tool_call" not in agent.failures
    assert agent.run_stats()["flags"] == [] or "no_tool_calls" not in agent.run_stats()["flags"]


def test_a_second_miss_marks_the_turn_and_without_a_reminder_the_correction_is_generic(monkeypatch):
    agent, model = required_agent(monkeypatch, ["From memory.", "Still from memory."], reminder="")
    assert agent.think("Find sources.") == "Still from memory."
    assert agent.missed_required_tool and agent.failures["no_tool_call"] == 2
    assert "[Reminder]" not in user_messages(model)[1]


def test_only_the_agents_own_tools_count(monkeypatch):
    note = json.dumps({"name": "write_squad_scratchpad", "arguments": {"content": "a note"}})
    agent, model = required_agent(monkeypatch, [note, "Done from memory.", CALL, "Based on the file."], extra_tools=True)
    agent.required_tool_names = {"read_file"}
    assert agent.think("Find sources.") == "Based on the file."
    assert agent.failures["no_tool_call"] == 1, "a notepad call does not satisfy the check"


def test_the_check_is_off_unless_required_and_needs_a_round_to_correct(monkeypatch):
    agent, model = required_agent(monkeypatch, ["From memory."])
    agent.require_tool_call = False
    assert agent.think("Go.") == "From memory." and len(model.calls) == 1
    agent, model = required_agent(monkeypatch, ["From memory."], rounds=1)
    assert agent.think("Go.") == "From memory." and agent.missed_required_tool, "no room to correct: marked at once"


# --- Squad runs: one fresh turn, then the task fails -----------------------------------------

def require_on(library, agent="researcher", reminder="Call read_file now."):
    path = library / "squads" / "research" / f"{agent}.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "type: subagent", f"type: subagent\nremind_every_turn: true\ntool_reminder: {reminder}\nrequire_tool_call: true", 1),
        encoding="utf-8")


def scripted_turns(monkeypatch, outcomes):
    """Agent.think stand-in: each fresh Agent takes the next (reply, missed) outcome."""
    seen = []

    def think(self, message):
        reply, missed = outcomes[len(seen)]
        seen.append((id(self), message, sorted(self.required_tool_names or [])))
        self.missed_required_tool = missed
        if missed:
            self.note_failure("no_tool_call", "", "missed")
            self.note_failure("no_tool_call", "", "missed again")
        return reply
    monkeypatch.setattr(logic_orchestration.Agent, "think", think)
    return seen


def test_a_squad_member_that_keeps_skipping_its_tool_gets_one_fresh_turn(library, monkeypatch):
    save_squad()
    require_on(library)
    squad_scratchpad.begin("tr_fresh", "research", "q")
    seen = scripted_turns(monkeypatch, [("made up", True), ("from the tool", False)])
    assert subagent_runner.run_agent_turn("researcher", "Find sources.", trace_id="tr_fresh") == "from the tool"
    assert len(seen) == 2 and seen[0][0] != seen[1][0], "the retry is a new agent with a clean conversation"
    assert seen[1][1] == "Find sources.\n\n[Reminder] Call read_file now."
    assert seen[1][2] == ["read_file"], "only the agent's listed tools count"


def test_asking_a_micro_agent_does_not_count_as_calling_a_required_tool(library, monkeypatch):
    save_squad(tools={"researcher": ["read_file", "ask_micro_agent"]})
    require_on(library)
    squad_scratchpad.begin("tr_ask_only", "research", "q")
    seen = scripted_turns(monkeypatch, [("from the tool", False)])
    subagent_runner.run_agent_turn("researcher", "Find sources.", trace_id="tr_ask_only")
    assert seen[0][2] == ["read_file"], "asking a micro agent to check a draft is not doing the work"


def test_a_squad_member_that_misses_twice_more_is_failed_and_its_reply_discarded(library, monkeypatch):
    save_squad()
    require_on(library)
    squad_scratchpad.begin("tr_fail", "research", "q")
    scripted_turns(monkeypatch, [("made up", True), ("made up again", True)])
    with pytest.raises(RequiredToolNotCalled, match=r"researcher replied 4 times without calling its tools \(read_file\); "
                                                    r"its reply was discarded"):
        subagent_runner.run_agent_turn("researcher", "Find sources.", trace_id="tr_fail")


def test_outside_squad_runs_there_is_no_retry(library, monkeypatch):
    save_squad()
    require_on(library)
    seen = scripted_turns(monkeypatch, [("made up", True)])
    assert subagent_runner.run_agent_turn("researcher", "Find sources.") == "made up"
    assert len(seen) == 1


def test_the_lead_sees_the_failure_and_can_send_the_member_again(library, lead, monkeypatch):
    save_squad()
    attempts = []

    def turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        attempts.append(agent_id)
        if agent_id == "researcher" and attempts.count("researcher") == 1:
            raise RequiredToolNotCalled("researcher replied 4 times without calling its tools (read_file); its reply "
                                        "was discarded so nothing made up reaches the next step.")
        return f"{agent_id} done"

    monkeypatch.setattr(subagent_runner, "run_agent_turn", turn)
    lead([delegate("researcher", "Find sources"), delegate("researcher", "Find sources"),
          delegate("writer", "Write it"), finish(), FINAL])
    trace_id = run().trace_id
    results = [entry["content"] for entry in entries(trace_id, "result")]
    assert results[0].startswith("Failed: researcher replied 4 times without calling its tools")
    assert results[1:] == ["researcher done", "writer done"]


def test_the_reminder_shows_in_the_members_context_snapshot(library, lead, members):
    save_squad()
    require_on(library)
    lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), finish(), FINAL])
    trace_id = run().trace_id
    context = next(json.loads(entry["content"]) for entry in entries(trace_id, "context")
                   if entry["title"] == "T1 member context")
    assert json.dumps(context["sections"]).count("Call read_file now.") == 1
    assert "Reminder (added to the end of the message)" in json.dumps(context["sections"])


# --- Saving the setting ----------------------------------------------------------------------

def test_set_agent_reminder_writes_require_tool_call_and_keeps_the_rest(library):
    save_squad()
    result = agent_library.set_agent_reminder("subagent", "researcher", True, "Call read_file now.", True)
    assert result["require_tool_call"] is True
    data = yaml.safe_load((library / "squads" / "research" / "researcher.yaml").read_text(encoding="utf-8"))
    assert (data["remind_every_turn"], data["tool_reminder"], data["require_tool_call"]) == (True, "Call read_file now.", True)
    assert data["tools"] == ["read_file"] and data["prompt"].startswith("# Researcher")
    agent_library.set_agent_reminder("subagent", "researcher", True, "Call read_file now.")  # None keeps it
    data = yaml.safe_load((library / "squads" / "research" / "researcher.yaml").read_text(encoding="utf-8"))
    assert data["require_tool_call"] is True


def folder_save(members, **lead_extra):
    return SquadFolderSave(
        name="Research", objective="Answer research questions.",
        lead={"agent_id": "research-lead", "name": "Research Lead", "prompt": "# Research Lead\n\n## Role\nYou lead.",
              **lead_extra},
        members=members)


def test_the_squad_builder_saves_and_loads_tool_use_settings(library):
    squad_architect.save_folder("research", folder_save([
        {"agent_id": "researcher", "name": "Researcher", "tools": ["read_file"], "prompt": "# Researcher",
         "remind_every_turn": True, "tool_reminder": "Call read_file now.", "require_tool_call": True},
        {"agent_id": "writer", "name": "Writer", "prompt": "# Writer"},
    ]))
    node = squad_architect.folder_detail("research")["nodes"]["researcher"]
    assert (node["remind_every_turn"], node["tool_reminder"], node["require_tool_call"]) == (True, "Call read_file now.", True)
    writer = yaml.safe_load((library / "squads" / "research" / "writer.yaml").read_text(encoding="utf-8"))
    assert "require_tool_call" not in writer, "an agent saved without the settings gets no keys"
    # A later save that leaves them out keeps them.
    squad_architect.save_folder("research", folder_save([
        {"agent_id": "researcher", "name": "Researcher", "tools": ["read_file"], "prompt": None},
        {"agent_id": "writer", "name": "Writer", "prompt": None},
    ]))
    assert squad_architect.folder_detail("research")["nodes"]["researcher"]["require_tool_call"] is True


@pytest.mark.parametrize("members, lead_extra, message", [
    ([{"agent_id": "save-file", "name": "Save", "require_tool_call": True}], {}, "takes no reminder or tool settings"),
    ([{"agent_id": "writer", "name": "Writer", "prompt": "# W", "require_tool_call": True}], {}, "needs at least one tool"),
    ([{"agent_id": "writer", "name": "Writer", "prompt": "# W"}], {"require_tool_call": True}, "the Lead has no tools"),
])
def test_tool_use_settings_are_refused_where_they_cannot_work(library, members, lead_extra, message):
    with pytest.raises(ValueError, match=message):
        squad_architect.save_folder("research", folder_save(members, **lead_extra))


# --- Save to file ------------------------------------------------------------------------------

@pytest.fixture
def files(tmp_path, monkeypatch):
    root = tmp_path / "files"
    root.mkdir()
    monkeypatch.setattr(file_backend, "workspace_root", lambda: root)
    return root


def save_with_writer_and_save_step():
    squad_architect.save_folder("research", SquadFolderSave(
        name="Research", objective="Answer research questions.",
        lead={"agent_id": "research-lead", "name": "Research Lead", "prompt": "# Research Lead\n\n## Role\nYou lead."},
        members=[{"agent_id": "writer", "name": "Writer", "description": "writes the report", "prompt": "# Writer"},
                 {"agent_id": "save-file", "name": "Save to file", "tools": [], "prompt": None}],
        pipeline=PipelineDraft(nodes=[{"agent": "writer"}, {"agent": "save-file"}],
                               edges=[["START", "writer"], ["START", "save-file"], ["writer", "save-file"],
                                      ["save-file", "FINISH"]]),
    ))


def expected_name():
    return LeadPattern.report_file_name("research", QUERY, datetime.now().strftime("%Y-%m-%d"))


@pytest.mark.parametrize("squad, request_text, name", [
    ("literature-review", "Write a literature review on the effects of microplastics on human health.",
     "literature_review_effects_microplastics_human_health_2026-11-29.txt"),
    ("planner", "", "planner_2026-11-29.txt"),
    ("literature-review", "history and global economic consequences of the transatlantic slave trade across centuries",
     "literature_review_history_global_economic_consequences_transatlantic_slave_2026-11-29.txt"),
])
def test_reports_are_named_from_the_request_and_the_date(squad, request_text, name):
    assert LeadPattern.report_file_name(squad, request_text, "2026-11-29") == name


def test_the_save_step_writes_the_writers_own_text_in_code(library, lead, files, monkeypatch):
    save_with_writer_and_save_step()

    def turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        squad_scratchpad.post(trace_id, "writer", "note", "Draft outline", "1. Intro")
        return "TITLE: Heating\n\nINTRODUCTION\nHeat pumps are efficient."

    monkeypatch.setattr(subagent_runner, "run_agent_turn", turn)
    model = lead([delegate("writer", "Write the review"), delegate("save-file", "Save the review"), finish(), FINAL])
    trace_id = run().trace_id
    saved = files / "squad_reports" / expected_name()
    assert saved.read_text(encoding="utf-8") == "TITLE: Heating\n\nINTRODUCTION\nHeat pumps are efficient.", \
        "the notes block a result may carry is not saved"
    result = [entry["content"] for entry in entries(trace_id, "result")][1]
    assert result == (f"Saved 54 characters from T1 (writer) to squad_reports/{expected_name()} "
                      "in the file manager folder.")
    assert "| save-file | Novous step: saves the previous step's full result as a .txt file" in \
        model.calls[0]["messages"][1]["content"]


def test_heading_marks_are_removed_only_when_plain_text_was_asked_for(library, lead, files, monkeypatch):
    assert LeadPattern.plain_text("## TITLE\nHeat\n### Theme 1\nText with # inside\n#hashtag") == \
        "TITLE\nHeat\nTheme 1\nText with # inside\n#hashtag"
    save_with_writer_and_save_step()
    monkeypatch.setattr(subagent_runner, "run_agent_turn", lambda *a, **k: "## TITLE\nHeat pumps.")
    lead([delegate("writer", "Write the review"), delegate("save-file", "Save the review as plain text"), finish(), FINAL])
    run()
    assert (files / "squad_reports" / expected_name()).read_text(encoding="utf-8") == "TITLE\nHeat pumps."
    lead([delegate("writer", "Write the review"), delegate("save-file", "Save the review"), finish(), FINAL])
    run()
    second = files / "squad_reports" / expected_name().replace(".txt", "-2.txt")
    assert second.read_text(encoding="utf-8") == "## TITLE\nHeat pumps.", "otherwise the text is saved word for word"


def test_the_save_step_never_overwrites(library, lead, members, files):
    save_with_writer_and_save_step()
    (files / "squad_reports").mkdir()
    (files / "squad_reports" / expected_name()).write_text("older review", encoding="utf-8")
    lead([delegate("writer", "Write the review"), delegate("save-file", "Save the review"), finish(), FINAL])
    run()
    assert (files / "squad_reports" / expected_name()).read_text(encoding="utf-8") == "older review"
    assert (files / "squad_reports" / expected_name().replace(".txt", "-2.txt")).read_text(encoding="utf-8") == "writer result #1"


def test_the_save_step_refuses_when_there_is_nothing_new_to_save(library, lead, members, files):
    save_with_writer_and_save_step()
    lead([delegate("save-file", "Save the review"), finish("blocked"), FINAL])
    trace_id = run().trace_id
    assert entries(trace_id, "result")[0]["content"] == "Failed: There is nothing to save yet: no step has finished."

    members.failures["writer"] = 1
    lead([delegate("writer", "Write the review"), delegate("save-file", "Save the review"), finish("blocked"), FINAL])
    trace_id = run().trace_id
    assert entries(trace_id, "result")[1]["content"].startswith(
        "Failed: The last step (T1 writer) did not finish, so there is no new result to save.")
    assert not (files / "squad_reports").exists()


# --- Check citations, and the writer -> check -> writer loop ----------------------------------

EVIDENCE = json.dumps({"results": [
    {"title": "Plastics in people", "url": "https://doi.org/10.1007/s13280-021-01589-9"},
    {"url": "https://en.wikipedia.org/wiki/Microplastics", "text": "..."}]})
REAL = ("TITLE: Microplastics\n\nINTRODUCTION\nText (Blackburn & Green, 2021).\n\nREFERENCES\n"
        "Blackburn, K. J., & Green, D. (2021). The potential effects. AMBIO. https://doi.org/10.1007/s13280-021-01589-9\n\n"
        "Microplastics. (n.d.). In Wikipedia. https://en.wikipedia.org/wiki/Microplastics")
FAKE_REFS = REAL + ("\n\nAronne, L. J. (2017). Time-restricted feeding. Nutrition. https://doi.org/10.1016/j.nut.2017.03.012"
                    "\n\nVarady, K. A. (2011). Intermittent fasting and human health.")


def test_the_citation_check_finds_references_no_tool_returned():
    assert citation_problems(REAL, EVIDENCE) == ([], 2)
    problems, checked = citation_problems(FAKE_REFS, EVIDENCE)
    assert checked == 4 and len(problems) == 2
    assert "10.1016/j.nut.2017.03.012 was not returned by any tool" in problems[0]
    assert problems[1].startswith("- Varady, K. A. (2011)") and "has no DOI or URL" in problems[1]
    assert citation_problems("No list here.", EVIDENCE) == (["There is no REFERENCES section to check."], 0)
    one_per_line = REAL.replace("\n\nMicroplastics.", "\nMicroplastics.")
    assert citation_problems(one_per_line, EVIDENCE) == ([], 2)


def test_a_failed_check_sends_the_writer_back_with_the_problems_then_the_review_is_saved(library, lead, files, monkeypatch):
    squad_architect.save_folder("research", SquadFolderSave(
        name="Research", objective="Answer research questions.",
        lead={"agent_id": "research-lead", "name": "Research Lead", "prompt": "# Research Lead\n\n## Role\nYou lead."},
        members=[{"agent_id": "writer", "name": "Writer", "prompt": "# Writer"},
                 {"agent_id": "check-citations", "name": "Check citations", "tools": [], "prompt": None},
                 {"agent_id": "save-file", "name": "Save to file", "tools": [], "prompt": None}],
        pipeline=PipelineDraft(nodes=[{"agent": "writer"}, {"agent": "check-citations"}, {"agent": "save-file"}],
                               edges=[["START", "writer"], ["writer", "check-citations"], ["check-citations", "writer"],
                                      ["check-citations", "save-file"], ["save-file", "FINISH"]]),
    ))
    monkeypatch.setattr(logic_orchestration, "tool_results",
                        lambda trace_id: (ToolResult("factual_lookup", EVIDENCE),))
    prompts, replies = [], [FAKE_REFS, REAL]
    monkeypatch.setattr(subagent_runner, "run_agent_turn",
                        lambda agent_id, prompt, *a, **k: prompts.append(prompt) or replies.pop(0))
    model = lead([delegate("writer", "Write the review"), delegate("check-citations", "Check the references"),
                  delegate("writer", "Fix the references the check listed"), delegate("check-citations", "Check again"),
                  delegate("save-file", "Save the review"), finish(), FINAL])
    trace_id = run().trace_id
    results = [entry["content"] for entry in entries(trace_id, "result")]
    assert results[1].startswith("Failed: The citation check found 2 problems in T1 (writer) (4 references checked):")
    assert "Problems the citation check found in your last result (T2)" in prompts[1]
    assert "10.1016/j.nut.2017.03.012 was not returned by any tool" in prompts[1], "the writer is shown the problems"
    assert results[3] == ("Citation check passed: all 2 references in T3 (writer) carry a DOI or URL that a tool "
                          "returned in this run, none is listed twice, and every in-text citation has a reference.")
    assert (files / "squad_reports" / expected_name()).read_text(encoding="utf-8") == REAL, "the fixed review is saved"
    # After the failed check, the loop edge back to the writer was open to the Lead.
    assert "writer" in json.dumps(model.calls[2]["format"]["properties"]["agent"]["enum"])


def test_tool_results_are_recorded_per_run():
    logic_orchestration.record_tool_evidence("tr_evidence", ["first result", "", "second result"])
    assert logic_orchestration.tool_evidence("tr_evidence") == "first result\nsecond result"
    logic_orchestration.record_tool_evidence(None, ["ignored"])
    # With the tool's name; notepad reads hold what models wrote, so they are not evidence.
    logic_orchestration.record_tool_evidence("tr_named", [("factual_lookup", "{}"), ("read_squad_scratchpad", "10.1/x")])
    assert logic_orchestration.tool_results("tr_named") == (ToolResult("factual_lookup", "{}"),
                                                            ToolResult("read_squad_scratchpad", "10.1/x"))
    assert logic_orchestration.tool_evidence("tr_named") == "{}"
