"""Core-engine doorway for agent, project-state, health, chat and model APIs."""

import json

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from core_engine.logic_core_engine import (
    SessionNotFoundError, agent_library, chat_service, questionnaire,
    set_current_session_id,
)
from core_engine.logic_agent_management import agent_management
from core_engine.logic_system_state import project_state, system_health
from core_engine.schemas_core_engine import (
    AgentDefinitionKind,
    AgentEnvironment,
    AgentReminderRequest,
    AgentToolsRequest,
    AnswerSubmissionRequest,
    ChatRequest,
    CreateAgentRequest,
    ExportSessionRequest,
    ProjectStateRequest,
)

router = APIRouter()


@router.get("/api/project")
def api_get_project():
    return project_state.get_project_state()


@router.post("/api/project")
def api_save_project(req: ProjectStateRequest):
    try:
        return project_state.save_project_state(req.model_dump())
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/api/health")
def api_health():
    return system_health.get_health()


@router.get("/api/agents")
def api_list_agents(environment: AgentEnvironment = "workspace"):
    if environment == "workspace":
        agents = chat_service.list_agents()
    else:
        agents = agent_library.list_agents(environment)
    return {"agents": agents, "errors": agent_library.load_errors}


@router.post("/api/agents/create")
def api_create_agent(req: CreateAgentRequest):
    try:
        result = agent_management.scaffold_agent(
            agent_id=req.agent_id.strip(),
            name=req.name.strip(),
            description=req.description.strip(),
            mode=req.mode if req.mode in ("chat", "agent") else "chat",
            squad=req.squad.strip(),
            environment=getattr(req, "environment", "workspace"),
            environment_name=req.environment_name,
            folder=req.folder or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return result


@router.delete("/api/agents/{agent_id}")
def api_delete_agent(agent_id: str, environment: str = "workspace"):
    try:
        return agent_management.delete_agent(agent_id, environment)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/workspace/agents/scaffold")
def api_scaffold_workspace_agent(req: CreateAgentRequest):
    try:
        return agent_management.scaffold_agent(
            req.agent_id, req.name, req.description, req.mode, req.squad, "workspace",
            folder=req.folder or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/api/workspace/agents/{agent_id}")
def api_update_workspace_agent(agent_id: str, req: dict):
    try:
        return agent_management.save_agent_meta(agent_id, req)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/workspace/agents/{agent_id}/squad")
def api_agents_by_squad(squad: str = ""):
    return {"squad": squad, "agents": agent_management.agents_for_squad(squad)}


@router.get("/api/agent-tools/{kind}/{agent_id}")
def api_get_agent_tools(kind: AgentDefinitionKind, agent_id: str):
    try:
        return agent_library.get_agent_tools(kind, agent_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/api/agent-tools/{kind}/{agent_id}")
def api_set_agent_tools(kind: AgentDefinitionKind, agent_id: str, req: AgentToolsRequest):
    try:
        subagents = None if req.subagents is None else [entry.model_dump() for entry in req.subagents]
        return agent_library.set_agent_tools(kind, agent_id, req.tools, req.mode, subagents)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.put("/api/agent-reminder/{kind}/{agent_id}")
def api_set_agent_reminder(kind: AgentDefinitionKind, agent_id: str, req: AgentReminderRequest):
    try:
        return agent_library.set_agent_reminder(kind, agent_id, req.remind_every_turn, req.tool_reminder,
                                                req.require_tool_call)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/api/agents/{agent_id}/tool-fit")
def api_agent_tool_fit(agent_id: str, environment: str = "workspace"):
    """Installed models that would cut this agent's tools, plus unregistered tools."""
    try:
        return chat_service.tool_fit_report(agent_id, environment)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/chat")
async def api_chat(req: ChatRequest):
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message must not be empty.")
    try:
        result = await run_in_threadpool(
            chat_service.run_single_agent, req.agent_id, req.message.strip(), req.model, req.session_id,
            req.environment,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    for event in result["tool_events"]:
        chat_service.publish_tool_event(event, result["session_id"])
    return result


@router.post("/api/chat/stream")
def api_chat_stream(req: ChatRequest):
    """Server-sent events: token / tool_event / done / error."""
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message must not be empty.")
    try:
        agent, session_key, profile = chat_service.get_agent(
            req.agent_id, req.model, req.session_id, req.environment)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    def sse(payload: dict) -> str:
        return f"data: {json.dumps(payload)}\n\n"

    def events():
        # Starlette iterates a sync generator for StreamingResponse by dispatching each
        # next() call through anyio.to_thread.run_sync, which does not guarantee the same
        # worker thread across calls. A ContextVar set on one thread is invisible once
        # resumption moves to another, so the session id is re-set on every resumption
        # that could trigger a tool call, instead of once at the top.
        agent.tool_events = []
        try:
            set_current_session_id(session_key)
            prepared_message = chat_service.prepare_agent_message(agent, profile, message)
            for event in agent.tool_events:
                chat_service.publish_tool_event(event, session_key)
                yield sse({"type": "tool_event", "event": event})

            stream = agent.think_stream(prepared_message)
            while True:
                set_current_session_id(session_key)
                try:
                    item = next(stream)
                except StopIteration:
                    break
                if item["type"] == "tool_event":
                    chat_service.publish_tool_event(item["event"], session_key)
                elif item["type"] == "done":
                    item.update(agent_id=req.agent_id, session_id=session_key, model=agent.model,
                                context=chat_service.context_summary(agent, profile))
                yield sse(item)
        except Exception as exc:
            if agent.messages and agent.messages[-1].get("role") == "user":
                agent.messages.pop()
            yield sse({"type": "error", "detail": (
                f"[engine] Could not reach the model runtime: {exc}\n"
                f"Start Ollama (e.g. `ollama serve`) and pull the model `{agent.model}`, then retry.")})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/api/chat/reset")
def api_chat_reset(session_id: str):
    return {"reset": chat_service.reset_session(session_id)}


@router.get("/api/chat/context")
def api_chat_context(agent_id: str, session_id: str = "", model: str = "", environment: str = "workspace"):
    """What the model is given for this session: segments, messages, usage and turns remaining."""
    try:
        return chat_service.get_context(agent_id, model or None, session_id or None, environment)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/api/chat/pending-questions")
async def api_get_pending_questions():
    """Return active Human-in-the-Loop questionnaires awaiting user input."""
    return {"pending": questionnaire.list_pending()}


@router.post("/api/chat/submit-answers")
async def api_submit_answers(req: AnswerSubmissionRequest):
    """Store user answers and resume the paused agent tool thread."""
    if not questionnaire.submit_answers(req.request_id, req.answers):
        raise HTTPException(status_code=404, detail="Question request not found or already completed.")
    return {"status": "success", "message": "Answers submitted successfully."}


@router.post("/api/chat/export")
def api_export_chat_session(req: ExportSessionRequest):
    try:
        filename, full_markdown = chat_service.export_session(req.session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return Response(
        content=full_markdown,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/models")
def api_models():
    return chat_service.list_models()
