"""Lead-driven squad runs: the decision cycle, validation and retries, limits, failures,
cancellation, consolidation, scratchpad entries and telemetry. The Lead model and the members
are scripted, so no Ollama server is needed."""

import json
import time
from types import SimpleNamespace

import pytest

from core_engine.logic_core_engine import AgentTurnStopped, agent_library
from orchestration import logic_orchestration
from orchestration.logic_orchestration import (
    LEAD_DECISION_PROTOCOL, codebuilder_run_state, pipeline_registry, run_service, subagent_runner,
    telemetry_bus,
)
from orchestration.schemas_orchestration import OrchestrationRequest
from scratchpadMemory.logic_scratchpadMemory import squad_scratchpad
from squads.logic_squads import squad_architect
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave

QUERY = "Compare home heating systems"
FINAL = "## Answer\nA sourced comparison."


@pytest.fixture
def library(tmp_path, monkeypatch):
    library = tmp_path / "library"
    (library / "squads").mkdir(parents=True)
    monkeypatch.setattr(agent_library, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(agent_library, "LIBRARY_ROOT", library)
    monkeypatch.setattr(agent_library, "SUBAGENT_LIBRARY_ROOT", library)
    return library


def save_squad(pipeline: dict | None = None, tools: dict | None = None) -> None:
    tools = {"researcher": ["read_file"], "writer": [], **(tools or {})}
    squad_architect.save_folder("research", SquadFolderSave(
        name="Research", objective="Answer research questions.",
        lead={"agent_id": "research-lead", "name": "Research Lead", "prompt": "# Research Lead\n\n## Role\nYou lead."},
        members=[
            {"agent_id": "researcher", "name": "Researcher", "description": "gathers sources",
             "tools": tools["researcher"], "prompt": "# Researcher\n\n## Role\nFind sources."},
            {"agent_id": "writer", "name": "Writer", "description": "writes the report",
             "tools": tools["writer"], "prompt": "# Writer\n\n## Role\nWrite the report."},
        ],
        pipeline=PipelineDraft(**pipeline) if pipeline else None,
    ))


REWORK = {
    "nodes": [{"agent": "researcher"}, {"agent": "writer"}],
    "edges": [["START", "researcher"], ["researcher", "writer"], ["writer", "researcher"], ["writer", "FINISH"]],
}


def delegate(agent, task, expected="", note=""):
    return {"assessment": "Looks fine.", "action": "delegate", "agent": agent, "task": task,
            "expected_output": expected, "outcome": "none", "note": note}


def finish(outcome="complete"):
    return {"assessment": "Done.", "action": "finish", "agent": "none", "task": "",
            "expected_output": "", "outcome": outcome, "note": ""}


class FakeModel:
    """Stands in for serialized_ollama_chat: returns the scripted replies in order."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        content = reply if isinstance(reply, str) else json.dumps(reply)
        return {"message": {"content": content}, "prompt_eval_count": 900, "eval_count": 40}


@pytest.fixture
def lead(monkeypatch):
    def install(replies):
        model = FakeModel(replies)
        monkeypatch.setattr(logic_orchestration, "serialized_ollama_chat", model)
        return model
    return install


@pytest.fixture
def members(monkeypatch):
    """Scripted members. ``calls`` holds (agent, prompt); ``hooks`` the should_stop / deadline /
    on_round each turn received; ``failures`` makes an agent fail N times; ``behaviours`` runs a
    function with the hooks before replying (it may raise, as a stopped Agent would)."""
    state = SimpleNamespace(calls=[], hooks=[], failures={}, behaviours={})

    def run_agent_turn(agent_id, prompt, parameters=None, trace_id=None, **hooks):
        state.calls.append((agent_id, prompt))
        state.hooks.append(hooks)
        if hooks.get("on_round"):
            hooks["on_round"]({"round": 1, "estimated_tokens": 1200, "measured": True, "num_ctx": 8192})
        if agent_id in state.behaviours:
            state.behaviours[agent_id](hooks)
        if state.failures.get(agent_id):
            state.failures[agent_id] -= 1
            raise RuntimeError(f"{agent_id} could not reach its tool")
        return f"{agent_id} result #{len(state.calls)}"

    monkeypatch.setattr(subagent_runner, "run_agent_turn", run_agent_turn)
    return state


def once(behaviour):
    """Run ``behaviour`` on the first call only."""
    done = []

    def wrapper(hooks):
        if not done:
            done.append(True)
            behaviour(hooks)
    return wrapper


def run():
    return pipeline_registry.run_orchestration(OrchestrationRequest(squad_id="research", user_query=QUERY))


def entries(trace_id, kind=""):
    return list(reversed(squad_scratchpad.get(trace_id, kind=kind)["entries"]))


def schema_enum(call, field):
    return call["format"]["properties"][field]["enum"]


# --- The cycle -----------------------------------------------------------------------------

def test_lead_delegates_through_the_pipeline_and_consolidates(library, lead, members):
    save_squad()
    model = lead([delegate("researcher", "Find sources on heat pumps", "A source list"),
                  delegate("writer", "Write the comparison"), finish(), FINAL])
    member_calls = members.calls

    response = run()

    assert (response.status, response.pattern, response.final_answer) == ("success", "lead", FINAL)
    payload = response.result_payload
    assert [(task["id"], task["agent"], task["status"]) for task in payload["ledger"]] == \
        [("T1", "researcher", "done"), ("T2", "writer", "done")]
    assert (payload["position"], payload["outcome"], payload["cycles"]) == ("writer", "complete", 3)

    # Each decision call is schema-enforced to the allowed moves; consolidation is plain text.
    assert schema_enum(model.calls[0], "agent") == ["researcher", "none"]
    assert schema_enum(model.calls[0], "outcome") == ["none", "blocked"]
    assert schema_enum(model.calls[1], "agent") == ["writer", "none"]
    assert schema_enum(model.calls[2], "outcome") == ["none", "complete", "blocked"]
    assert "format" not in model.calls[3]
    assert "outcome: complete" in model.calls[3]["messages"][0]["content"]
    system, user = (message["content"] for message in model.calls[0]["messages"])
    assert system.endswith(LEAD_DECISION_PROTOCOL)
    assert user.startswith(f"# Objective\n{QUERY}")
    assert "Finish (complete): not allowed from here." in user
    assert "| researcher | gathers sources | read_file | 0/3 | - |" in user

    # The writer gets the Lead's task plus the researcher's result.
    writer_prompt = member_calls[1][1]
    assert "Your task (T2, assigned by the Lead):\nWrite the comparison" in writer_prompt
    assert "Input from the previous step (T1, researcher):\nresearcher result #1" in writer_prompt

    trace = [(step.phase, step.status) for step in response.execution_trace]
    assert trace == [("LEAD_DECISION", "SUCCESS"), ("SUBAGENT_EXECUTION", "SUCCESS"),
                     ("LEAD_DECISION", "SUCCESS"), ("SUBAGENT_EXECUTION", "SUCCESS"),
                     ("LEAD_DECISION", "SUCCESS"), ("CONSOLIDATION", "SUCCESS")]


def test_every_step_is_recorded_in_the_squad_scratchpad(library, lead, members):
    save_squad()
    lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), finish(), FINAL])
    trace_id = run().trace_id

    assert [entry["title"] for entry in entries(trace_id, "context")] == [
        "C1 lead context", "T1 member context", "C2 lead context", "T2 member context",
        "C3 lead context", "C3 consolidation context",
    ]
    assert [entry["title"] for entry in entries(trace_id, "task")] == ["T1 task -> researcher", "T2 task -> writer"]
    assert [entry["title"] for entry in entries(trace_id, "result")] == ["T1 result (done)", "T2 result (done)"]
    assert [entry["content"] for entry in entries(trace_id, "summary")] == [FINAL]

    decision = json.loads(entries(trace_id, "decision")[0]["content"])
    assert decision["valid"] is True and decision["measured_prompt_tokens"] == 900
    assert decision["decision"]["agent"] == "researcher"

    contexts = [json.loads(entry["content"]) for entry in entries(trace_id, "context")]
    second = {row["name"]: row["changed"] for row in contexts[2]["sections"]}
    assert second["Task ledger"] is True and second["Latest result"] is True
    assert second["Objective"] is False
    assert contexts[0]["segments"]["free"] > 0 and contexts[0]["percent"] > 0
    member = contexts[1]
    assert member["task_id"] == "T1" and member["segments"]["tools"] is None
    assert "## Squad run constraint" in member["system_prompt"]
    assert [row["name"] for row in member["sections"]][:2] == ["Squad objective:", "Your task (T1, assigned by the Lead):"]


def test_squad_notepad_tools_come_with_their_entries_and_no_prompt_text(library, lead, members):
    save_squad(tools={"researcher": ["read_squad_scratchpad"],
                      "writer": ["read_squad_scratchpad", "write_squad_scratchpad"]})
    lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), finish(), FINAL])
    trace_id = run().trace_id
    researcher_prompt, writer_prompt = (prompt for _, prompt in members.calls)

    assert "Squad notepad:\nNovous saves your reply for the Lead; you do not need to write it." in researcher_prompt
    assert "Nothing is in the squad notepad for you to read yet." in researcher_prompt
    assert "write_squad_scratchpad" not in researcher_prompt
    assert '- agent "researcher", title "T1 result (done)"' in writer_prompt
    assert 'use write_squad_scratchpad with agent "writer".' in writer_prompt
    assert writer_prompt.index("Squad notepad:") < writer_prompt.index("Instructions:")
    member = json.loads(entries(trace_id, "context")[3]["content"])
    assert "Squad notepad:" in [row["name"] for row in member["sections"]], "the Context window shows it"


def test_members_without_notepad_tools_get_no_notepad_section(library, lead, members):
    save_squad()
    lead([delegate("researcher", "Find sources"), finish("blocked"), FINAL])
    run()
    assert all("Squad notepad" not in prompt for _, prompt in members.calls)


def test_telemetry_carries_ids_and_counts_but_no_text(library, lead, members):
    save_squad()
    lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), finish(), FINAL])
    history = telemetry_bus.get_trace_history(run().trace_id)

    started = next(event for event in history if event["event_type"] == "RUN_STARTED")
    assert started["data"]["pattern"] == "lead"
    decisions = [event["data"] for event in history if event["event_type"] == "LEAD_DECISION"]
    assert decisions[0] == {"cycle": 1, "action": "delegate", "agent_id": "researcher", "status": "success"}
    tasks = [event["data"]["status"] for event in history if event["event_type"] == "TASK_STATUS"]
    assert tasks == ["running", "done", "running", "done"]
    assert history[-1]["event_type"] == "RUN_COMPLETE" and history[-1]["data"]["status"] == "success"
    assert "Find sources" not in json.dumps(history)


# --- Validation and retries ----------------------------------------------------------------

def test_an_illegal_move_is_explained_and_the_lead_corrects_it(library, lead, members):
    save_squad()
    model = lead([delegate("writer", "Write now"), delegate("researcher", "Find sources"),
                  delegate("writer", "Write it"), finish(), FINAL])
    response = run()

    assert response.status == "success"
    retry = model.calls[1]["messages"]
    assert retry[2] == {"role": "assistant", "content": json.dumps(delegate("writer", "Write now"))}
    assert retry[3]["content"] == (
        'Your decision was rejected: "writer" is not an allowed next step after "START".\n'
        "Allowed next: researcher. Finish (complete) is not allowed here; finish (blocked) is.\n"
        "Reply again with one corrected JSON object."
    )
    titles = [entry["title"] for entry in entries(response.trace_id, "decision")]
    assert titles[:2] == ["C1 decision rejected", "C1 decision"]
    assert ("DECISION_REJECTED", "REJECTED") in [(step.phase, step.status) for step in response.execution_trace]


def test_finish_complete_needs_an_edge_to_finish(library, lead, members):
    save_squad()
    model = lead([finish("complete"), finish("blocked"), FINAL])
    response = run()

    assert (response.status, response.result_payload["outcome"]) == ("incomplete", "blocked")
    assert 'Finish (complete) is not allowed after "START"' in model.calls[1]["messages"][3]["content"]
    assert "outcome: blocked" in model.calls[2]["messages"][0]["content"]


def test_repeated_invalid_decisions_end_the_run(library, lead, members):
    save_squad()
    model = lead(["not json", "{}", {**finish(), "action": "jump"}])
    response = run()

    assert response.status == "error"
    assert "lead_invalid_decisions" in response.final_answer
    assert '"action" must be "delegate" or "finish"' in response.final_answer
    assert len(model.calls) == 3, "no consolidation after the retries run out"
    assert squad_scratchpad.get(response.trace_id)["status"] == "error"


def test_a_done_task_cannot_be_repeated_word_for_word(library, lead, members):
    save_squad(REWORK)
    model = lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"),
                  delegate("researcher", "find   SOURCES"), finish("blocked"), FINAL])
    response = run()

    assert "T1 already gave researcher this exact task" in model.calls[3]["messages"][3]["content"]
    assert response.status == "incomplete"


def test_call_limit_takes_an_agent_out_of_the_allowed_moves(library, lead, members):
    save_squad({**REWORK, "nodes": [{"agent": "researcher", "max_calls": 1}, {"agent": "writer"}]})
    model = lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"),
                  delegate("researcher", "Find more"), finish(), FINAL])
    response = run()

    assert schema_enum(model.calls[2], "agent") == ["none"]
    assert schema_enum(model.calls[2], "action") == ["finish"]
    assert '"researcher" has reached its call limit (1)' in model.calls[3]["messages"][3]["content"]
    assert "At their call limit: researcher." in model.calls[2]["messages"][1]["content"]
    assert response.status == "success"


# --- Failures, limits, cancel ----------------------------------------------------------------

def test_a_failed_member_keeps_the_position_and_the_lead_sees_why(library, lead, members):
    save_squad()
    members.failures["researcher"] = 1
    model = lead([delegate("researcher", "Find sources"), delegate("researcher", "Find sources"),
                  delegate("writer", "Write it"), finish(), FINAL])
    response = run()

    ledger = response.result_payload["ledger"]
    assert [(task["id"], task["status"]) for task in ledger] == [("T1", "failed"), ("T2", "done"), ("T3", "done")]
    assert ledger[0]["error"] == "researcher could not reach its tool"
    second = model.calls[1]["messages"][1]["content"]
    assert "Last completed step: none yet (START)" in second
    assert "T1 researcher (failed):\nFailed: researcher could not reach its tool" in second
    assert schema_enum(model.calls[1], "agent") == ["researcher", "none"]
    assert response.status == "success"


def test_max_cycles_forces_an_honest_consolidation(library, lead, members):
    save_squad({**REWORK, "limits": {"max_cycles": 2}})
    model = lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), FINAL])
    response = run()

    assert (response.status, response.result_payload["outcome"]) == ("incomplete", "limit_reached")
    assert "outcome: limit_reached" in model.calls[2]["messages"][0]["content"]
    assert ("LIMIT_REACHED", "SUCCESS") in [(step.phase, step.status) for step in response.execution_trace]


def test_cancel_stops_the_run_between_steps(library, lead, members, monkeypatch):
    save_squad()
    monkeypatch.setattr(codebuilder_run_state, "is_cancelled", lambda trace_id: len(members.calls) >= 1)
    model = lead([delegate("researcher", "Find sources"), finish(), FINAL])
    response = run()

    assert response.status == "cancelled"
    assert len(model.calls) == 1, "no further decisions and no consolidation after cancel"
    assert response.result_payload["outcome"] == "cancelled"


# --- Timeouts, mid-turn cancel and live context use (phase 3) -------------------------------

LINEAR = [["START", "researcher"], ["researcher", "writer"], ["writer", "FINISH"]]


def test_member_turns_get_a_deadline_a_cancel_check_and_round_reports(library, lead, members):
    save_squad({"nodes": [{"agent": "researcher", "timeout_s": 30}, {"agent": "writer"}], "edges": LINEAR,
                "limits": {"run_timeout_s": 120}})
    lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), finish(), FINAL])
    before = time.monotonic()
    response = run()
    after = time.monotonic()

    researcher, writer = members.hooks
    assert before + 30 <= researcher["deadline"] <= after + 30, "node timeout_s bounds the turn"
    assert writer["deadline"] <= after + 120, "the run deadline caps the default 300 s"
    assert researcher["should_stop"]() is False

    usage = [event["data"] for event in telemetry_bus.get_trace_history(response.trace_id)
             if event["event_type"] == "CONTEXT_USAGE"]
    assert {"agent_id": "researcher", "task_id": "T1", "round": 1, "estimated_tokens": 1200,
            "num_ctx": 8192, "percent": 14.6} in usage
    lead_usage = [data for data in usage if data["agent_id"] == "research-lead"]
    assert len(lead_usage) == 4 and all("task_id" not in data for data in lead_usage)
    assert lead_usage[0]["estimated_tokens"] == 900


def test_a_member_that_runs_out_of_time_is_marked_timed_out(library, lead, members):
    save_squad()

    def slow(hooks):
        raise AgentTurnStopped("timed_out", "The model did not answer within 300 s.", "half a source list")

    members.behaviours["researcher"] = once(slow)
    model = lead([delegate("researcher", "Find sources"), delegate("researcher", "Find sources"),
                  delegate("writer", "Write it"), finish(), FINAL])
    response = run()

    ledger = response.result_payload["ledger"]
    assert [(task["id"], task["status"]) for task in ledger] == [("T1", "timed_out"), ("T2", "done"), ("T3", "done")]
    notes = [entry for entry in entries(response.trace_id, "note") if entry["title"] == "T1 partial output"]
    assert notes and notes[0]["content"] == "half a source list"
    second = model.calls[1]["messages"][1]["content"]
    assert "T1 researcher (timed_out):\nTimed out: The model did not answer within 300 s." in second
    assert "Last completed step: none yet (START)" in second
    statuses = [event["data"]["status"] for event in telemetry_bus.get_trace_history(response.trace_id)
                if event["event_type"] == "TASK_STATUS"]
    assert statuses[:2] == ["running", "timed_out"]


def test_a_decision_that_times_out_counts_as_invalid(library, lead, members):
    save_squad()
    model = lead([TimeoutError("The model did not answer within 120 s."), delegate("researcher", "Find sources"),
                  delegate("writer", "Write it"), finish(), FINAL])
    response = run()

    assert response.status == "success"
    assert model.calls[0]["timeout"] == 120
    first = entries(response.trace_id, "decision")[0]
    assert first["title"] == "C1 decision rejected"
    assert json.loads(first["content"])["decision"] == {"timed_out": True}
    assert ("DECISION_REJECTED", "TIMED_OUT") in [(step.phase, step.status) for step in response.execution_trace]
    decisions = [event["data"]["status"] for event in telemetry_bus.get_trace_history(response.trace_id)
                 if event["event_type"] == "LEAD_DECISION"]
    assert decisions[0] == "timed_out"


def test_cancel_during_a_member_turn_stops_the_run(library, lead, members):
    save_squad()
    trace_id = "tr_lead_cancel_test"
    codebuilder_run_state.begin(trace_id, "", user_query=QUERY)

    def cancel_now(hooks):
        codebuilder_run_state.cancel(trace_id)  # what POST /runs/{trace_id}/cancel does
        if hooks["should_stop"]():
            raise AgentTurnStopped("cancelled", "The run was cancelled.")

    members.behaviours["researcher"] = cancel_now
    model = lead([delegate("researcher", "Find sources"), finish(), FINAL])
    try:
        response = pipeline_registry.run_orchestration(
            OrchestrationRequest(squad_id="research", user_query=QUERY, trace_id=trace_id))
    finally:
        codebuilder_run_state.discard(trace_id)

    assert response.status == "cancelled"
    assert [(task["id"], task["status"]) for task in response.result_payload["ledger"]] == [("T1", "cancelled")]
    assert len(model.calls) == 1


def test_a_consolidation_timeout_still_returns_the_results(library, lead, members):
    save_squad()
    model = lead([delegate("researcher", "Find sources"), delegate("writer", "Write it"), finish(),
                  TimeoutError("The model did not answer within 1800 s.")])
    response = run()

    assert (response.status, response.result_payload["outcome"]) == ("incomplete", "complete")
    assert response.final_answer.startswith("The Lead did not finish the final answer within")
    assert "## T2 writer (done)\nwriter result #2" in response.final_answer
    assert model.calls[3]["timeout"] >= 120
    assert ("CONSOLIDATION", "TIMED_OUT") in [(step.phase, step.status) for step in response.execution_trace]


def test_start_refuses_a_lead_squad_with_a_broken_pipeline(library):
    save_squad()
    path = library / "squads" / "research" / "squad.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["pipeline"]["edges"] = [["START", "researcher"]]
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="pipeline is invalid: .*FINISH is not reachable"):
        run_service.start(OrchestrationRequest(squad_id="research", user_query=QUERY))
