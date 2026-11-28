"""Live squad scratchpad support (Lead orchestration phase 4) and the Prompt Starter's Lead
templates (phase 6): entry versions, fetching only new entries, SCRATCHPAD_ENTRY events on the
run's stream, and the template defaults."""

import json

from fastapi.testclient import TestClient

from orchestration.logic_orchestration import telemetry_bus
from scratchpadMemory.logic_scratchpadMemory import squad_scratchpad
from server import app


def test_entries_carry_the_run_version_and_can_be_fetched_after_one():
    squad_scratchpad.begin("tr_live_versions", "research", "Compare heating systems")
    first = squad_scratchpad.post("tr_live_versions", "lead", "context", "C1 lead context", "{}")
    second = squad_scratchpad.post("tr_live_versions", "lead", "decision", "C1 decision", "{}")
    assert (first["seq"], second["seq"]) == (1, 2)

    client = TestClient(app)
    everything = client.get("/api/agent-memory/squad-scratchpads/tr_live_versions").json()
    assert [entry["id"] for entry in everything["entries"]] == [second["id"], first["id"]]
    assert everything["version"] == 2
    newer = client.get("/api/agent-memory/squad-scratchpads/tr_live_versions?after_version=1").json()
    assert [entry["id"] for entry in newer["entries"]] == [second["id"]]
    assert newer["total"] == 2, "total still counts every entry"
    assert client.get("/api/agent-memory/squad-scratchpads/tr_live_versions?after_version=2").json()["entries"] == []


def test_entries_written_before_versions_count_as_zero():
    squad_scratchpad.begin("tr_live_legacy", "research", "q")
    squad_scratchpad.post("tr_live_legacy", "lead", "note", "old", "x")
    runs = json.loads(squad_scratchpad.PATH.read_text(encoding="utf-8"))
    del runs["tr_live_legacy"]["entries"][0]["seq"]
    squad_scratchpad.PATH.write_text(json.dumps(runs), encoding="utf-8")
    assert len(squad_scratchpad.get("tr_live_legacy", after_version=0)["entries"]) == 0
    assert len(squad_scratchpad.get("tr_live_legacy")["entries"]) == 1


def test_new_entries_are_announced_on_the_run_stream_while_it_runs():
    trace_id = "tr_live_stream"
    telemetry_bus.initialize_trace(trace_id)
    squad_scratchpad.begin(trace_id, "research", "q")
    entry = squad_scratchpad.post(trace_id, "researcher", "result", "T1 result (done)", "secret result text")
    squad_scratchpad.finish(trace_id, "success")
    squad_scratchpad.post(trace_id, "user", "note", "After the run", "a note added later")

    events = [event for event in telemetry_bus.get_trace_history(trace_id) if event["event_type"] == "SCRATCHPAD_ENTRY"]
    assert [event["data"] for event in events] == [
        {"entry_id": entry["id"], "kind": "result", "author": "researcher", "version": 1},
    ], "only entries posted while the run is active are announced"
    assert "secret result text" not in json.dumps(events)


def test_a_failing_listener_never_breaks_a_post():
    def broken(*args):
        raise RuntimeError("listener bug")

    squad_scratchpad.add_listener(broken)
    try:
        squad_scratchpad.begin("tr_live_listener", "research", "q")
        assert squad_scratchpad.post("tr_live_listener", "lead", "note", "t", "c")["seq"] == 1
    finally:
        squad_scratchpad._listeners.remove(broken)


def test_clearing_a_squad_deletes_only_its_saved_scratchpads():
    for run_id, squad in [("tr_cs_a1", "alpha"), ("tr_cs_a2", "alpha"), ("tr_cs_b1", "beta"), ("tr_cs_a3", "alpha")]:
        squad_scratchpad.begin(run_id, squad, "q")
    for run_id in ["tr_cs_a1", "tr_cs_a2", "tr_cs_b1"]:
        squad_scratchpad.finish(run_id, "success")  # tr_cs_a3 is still running
    client = TestClient(app)

    assert client.delete("/api/agent-memory/squad-scratchpads").status_code == 400
    result = client.delete("/api/agent-memory/squad-scratchpads", params={"squad_id": "alpha"}).json()

    assert result == {"squad_id": "alpha", "cleared": 2, "running": 1}
    left = {run["run_id"] for run in client.get("/api/agent-memory/squad-scratchpads").json()["runs"]}
    assert left == {"tr_cs_b1", "tr_cs_a3"}, "other squads and running runs are kept"
    assert client.delete("/api/agent-memory/squad-scratchpads", params={"squad_id": "gamma"}).json()["cleared"] == 0


def test_prompt_starter_defaults_include_the_lead_templates():
    defaults = TestClient(app).get("/api/squad-development/prompt-starter/defaults").json()
    assert {"agent", "subagent", "lead", "lead_subagent"} <= set(defaults)
    lead = defaults["lead"]["prompt"]
    assert lead.startswith("---\n") and "## Squad Agents\n[SQUAD AGENTS]" in lead
    assert "call_subagent" not in lead
    member = defaults["lead_subagent"]["prompt"]
    assert member.startswith("# [SUB-AGENT NAME]")
    assert "Novous saves it to the squad scratchpad" in member
