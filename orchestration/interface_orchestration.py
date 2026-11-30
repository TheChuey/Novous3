"""Orchestration doorway: FastAPI router for /api/orchestration/* (squads, runs, the
SSE telemetry stream and CodeBuilder run state)."""

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import StreamingResponse

from orchestration.logic_orchestration import (
    CODE_SQUAD_ID,
    EditorBufferTooLargeError,
    RunCapacityError,
    codebuilder_run_state,
    parse_last_event_id,
    pipeline_registry,
    run_results,
    run_service,
    micro_host,
    squad_registry,
    steps_host,
    telemetry_bus,
)
from orchestration.schemas_orchestration import (
    MicroAgentTest,
    MicroAgentText,
    MicroTestCases,
    MicroToolCheckRequest,
    OrchestrationRequest,
    OrchestrationResponse,
    SquadCreateRequest,
    SquadUpdateRequest,
    SubagentCreateRequest,
)

router = APIRouter(prefix="/api/orchestration", tags=["Orchestration"])


@router.get("/squads")
def get_registered_squads():
    return {"squads": squad_registry.list_squads()}


@router.get("/catalog")
def get_agent_catalog():
    return squad_registry.list_agent_catalog()


@router.post("/squads", status_code=201)
def create_registered_squad(request: SquadCreateRequest):
    try:
        squad = squad_registry.create_squad(
            request.name,
            request.description,
            request.primary_agent,
            request.subagents,
            request.default_pattern,
            request.max_parallel,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"squad": squad}


@router.patch("/squads/{squad_id}")
def update_registered_squad(squad_id: str, request: SquadUpdateRequest):
    try:
        squad = squad_registry.update_squad(squad_id, **request.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if squad is None:
        raise HTTPException(status_code=404, detail="Squad not found.")
    return {"squad": squad}


@router.delete("/squads/{squad_id}")
def delete_registered_squad(squad_id: str):
    try:
        deleted = squad_registry.delete_squad(squad_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Squad not found.")
    return {"deleted": True, "squad_id": squad_id}


@router.post("/subagents", status_code=201)
def create_subagent_definition(request: SubagentCreateRequest):
    try:
        return squad_registry.create_subagent(
            request.subagent_id, request.name, request.description, folder=request.folder or None
        )
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/subagents/{subagent_id}")
def delete_subagent_definition(subagent_id: str):
    try:
        return squad_registry.delete_subagent(subagent_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/squads/{squad_id}/latest")
def get_latest_squad_run(squad_id: str):
    if squad_registry.get_squad(squad_id) is None:
        raise HTTPException(status_code=404, detail="Squad not found.")
    return {"result": run_results.latest_for_squad(squad_id)}


@router.post("/run", response_model=OrchestrationResponse)
def run_orchestration_endpoint(request: OrchestrationRequest):
    if request.workflow_action != "all" and request.squad_id != CODE_SQUAD_ID:
        raise HTTPException(
            status_code=400,
            detail="Plan, Build, Test, and Fix actions require code-squad.",
        )
    try:
        return pipeline_registry.run_orchestration(request)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Orchestration execution failed: {exc}"
        ) from exc


@router.post("/run/start")
def start_orchestration_run(request: OrchestrationRequest):
    try:
        return run_service.start(request)
    except EditorBufferTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RunCapacityError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc


@router.post("/micro/tool-check")
def run_micro_tool_check(request: MicroToolCheckRequest):
    """Development: one micro agent picks a tool, Python checks the call against the tool's docstring
    and the answer against the real result (novous_steps bridge). Returns the verdict and the trace."""
    try:
        expect = request.expect.model_dump(exclude_none=True) if request.expect else None
        return steps_host.micro_tool_check(request.task, request.tools, request.model, expect)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/micro/tool-spec/{tool}")
def get_micro_tool_spec(tool: str):
    """A tool's real docstring and signature, next to what Python reads from them."""
    try:
        return steps_host.spec_detail(tool)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/micro/tests/{tool}")
def get_micro_test_conditions(tool: str):
    try:
        return {"tool": tool, "cases": steps_host.test_conditions(tool)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/micro/tests/{tool}")
def save_micro_test_conditions(tool: str, request: MicroTestCases):
    """Replace a tool's saved test conditions (library/micro_tests/<tool>.json)."""
    try:
        cases = steps_host.save_test_conditions(tool, [case.model_dump(exclude_none=True) for case in request.cases])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"tool": tool, "cases": cases}


# --- Micro agents (micro_agents component): definitions in YAML, validated, previewed and tested ---

@router.get("/micro/agents")
def list_micro_agents(squad_id: str | None = None):
    try:
        return {"micro_agents": micro_host.list(squad_id)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/micro/inventory")
def get_micro_inventory():
    """Every micro agent (tools, where it is attached) and every micro tool, for the Inventory."""
    return micro_host.inventory()


@router.get("/micro/tools/{name}/code")
def get_micro_tool_code(name: str):
    """A micro tool's Python: its own function, then its category module (read-only)."""
    try:
        return micro_host.tool_code(name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/micro/template")
def get_micro_template():
    """The generic micro agent definition (library/micro_agents/_template.yaml) new ones start from."""
    from micro_agents import interface as micro_agents

    return {"yaml": micro_agents.template_text(micro_host.LIBRARY)}


@router.post("/micro/agents/validate")
def validate_micro_agent(request: MicroAgentText):
    """Problems, warnings and the filled prompt for YAML, without saving it."""
    return micro_host.validate(request.yaml)


@router.post("/micro/agents/test")
def test_micro_agent(request: MicroAgentTest):
    try:
        return micro_host.test(request.work, request.task, request.micro_id, request.yaml, request.squad_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/micro/agents/{micro_id}")
def get_micro_agent(micro_id: str, squad_id: str | None = None):
    try:
        defn = micro_host.definitions(squad_id).get(micro_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if defn is None:
        raise HTTPException(status_code=404, detail=f"Unknown micro agent: {micro_id}.")
    return micro_host.detail(defn)


@router.put("/micro/agents/{micro_id}")
def save_micro_agent(micro_id: str, request: MicroAgentText):
    try:
        return micro_host.save(micro_id, request.yaml, request.squad_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/micro/agents/{micro_id}")
def delete_micro_agent(micro_id: str, squad_id: str | None = None):
    try:
        deleted = micro_host.delete(micro_id, squad_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No saved micro agent '{micro_id}' there.")
    return {"deleted": True, "id": micro_id}


@router.get("/runs/{trace_id}")
def get_orchestration_run_result(trace_id: str):
    result = run_results.get(trace_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Workflow result not found yet.")
    return result


@router.post("/runs/{trace_id}/cancel")
def cancel_orchestration_run(trace_id: str):
    if not codebuilder_run_state.cancel(trace_id):
        raise HTTPException(status_code=404, detail="Workflow run not found.")
    return {"cancelled": True, "trace_id": trace_id}


@router.get("/runs/{trace_id}/editor-preview")
def get_orchestration_editor_preview(trace_id: str):
    preview = codebuilder_run_state.get_preview(trace_id)
    if preview is None:
        raise HTTPException(status_code=404, detail="No editor-buffer preview is available yet.")
    return preview


@router.get("/runs/{trace_id}/editor-execution")
def get_orchestration_editor_execution(trace_id: str):
    execution = codebuilder_run_state.get_execution(trace_id)
    if execution is None:
        raise HTTPException(status_code=404, detail="No editor-buffer execution result is available yet.")
    return execution


@router.get("/runs/{trace_id}/scratchpad")
def get_orchestration_run_scratchpad(trace_id: str):
    result = run_results.get(trace_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Workflow result not found yet.")
    snapshot = result.get("scratchpad_snapshot")
    if not snapshot:
        raise HTTPException(
            status_code=404, detail="This workflow did not capture a scratchpad snapshot."
        )
    return snapshot


@router.get("/stream/{trace_id}")
def stream_orchestration_trace(
    trace_id: str,
    after: int = 0,
    last_event_id: str | None = Header(default=None),
):
    if not telemetry_bus.has_trace(trace_id):
        raise HTTPException(status_code=404, detail="Trace not found.")
    if not telemetry_bus.has_listener_capacity(trace_id):
        raise HTTPException(status_code=429, detail="Trace stream capacity is full.")
    return StreamingResponse(
        telemetry_bus.subscribe(trace_id, max(after, parse_last_event_id(last_event_id))),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
