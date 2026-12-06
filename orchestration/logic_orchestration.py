"""Orchestration domain logic: live telemetry, run results and CodeBuilder run state,
the squad registry with persistent health metrics, the sub-agent runner, the
deterministic RAG retriever worker, the ordered squad workflow, the Code Development
Squad pipeline, the pipeline registry and the serialized background run service.

Module singletons (bottom of file): ``telemetry_bus``, ``run_results``,
``codebuilder_run_state``, ``squad_registry``, ``code_handoffs``, ``subagent_runner``,
``rag_retriever``, ``code_squad_pipeline``, ``pipeline_registry`` and ``run_service``.
"""

import json
import os
import queue
import re
import shutil
import tempfile
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from threading import BoundedSemaphore
from typing import Any, Callable, Dict, Iterator, Tuple, Type

import yaml

from core_engine import logic_library_sources as library_sources
from core_engine import logic_context_window as context_window
from core_engine.logic_core_engine import (
    PROFILE_HOOKS,
    ROUNDS_EXHAUSTED_REPLY,
    TOOL_RESULT_HOOKS,
    Agent,
    AgentTurnStopped,
    agent_library,
    apply_model_limits,
    current_agent_id,
    reset_current_session_id,
    serialized_ollama_chat,
    set_current_session_id,
    tool_catalog,
)
from novous_steps import interface as novous_steps
from micro_agents import interface as micro_agents
from squad_skills import interface as squad_skills
from modelProfiles.logic_modelProfiles import model_profiles
from core_engine.schemas_core_engine import AgentProfile
from orchestration.schemas_orchestration import (
    CodeSquadRunContext,
    OrchestrationRequest,
    OrchestrationResponse,
    TraceStep,
)
from ragMemory import interface_ragMemory as rag
from scratchpadMemory.logic_scratchpadMemory import code_scratchpad, scratchpad, squad_scratchpad

RAG_RETRIEVER_ID = "rag-retriever"
CODE_SQUAD_ID = "code-squad"
DEFAULT_MAX_PARALLEL = 1
COMPONENT_ROOT = Path(__file__).resolve().parent
LEGACY_DATA_DIR = COMPONENT_ROOT.parent / "agentMemory" / "data"
MAX_EDITOR_CONTENT_BYTES = 1_000_000
PROGRAMMATIC_SQUAD_STEPS: dict[str, str] = {
    "questionnaire": "_run_questionnaire_step",
}
THINKER_PIPELINE_STEPS = (
    "problem-statement-builder",
    "inquisitive",
    "questionnaire",
    "problem-analyst",
    "problem-report-builder",
)


class EditorBufferTooLargeError(ValueError):
    """Raised when a CodeBuilder editor buffer exceeds the workflow limit."""


class RunCapacityError(RuntimeError):
    """Raised when no more background orchestration runs can be accepted."""


class AgentTurnCancelled(Exception):
    """Raised when a streamed agent turn is stopped by the user."""


class AgentOutputValidationError(RuntimeError):
    """Raised when a squad agent omits a required scratchpad handoff."""


class RequiredToolNotCalled(RuntimeError):
    """Raised when a squad member with ``require_tool_call`` kept replying without calling its tools,
    after its in-turn correction and one fresh retry; the reply is discarded and the task fails."""


class RequiredCommandNotRun(RuntimeError):
    """Raised when a squad member with ``required_commands`` replied without running one of them, after
    one fresh retry that named the exact call; the reply is discarded and the task fails."""


class MemberBlocked(RuntimeError):
    """A Lead squad member's reply starts with BLOCKED: it says it could not do its task. The task
    fails with the member's own words as the reason, and its micro agents do not run."""


class MemberOutOfRounds(RuntimeError):
    """A Lead squad member used every tool round without writing a result; the task fails."""


# A member reply that opens with BLOCKED (after optional Markdown marks such as ** or #).
MEMBER_BLOCKED_RE = re.compile(r"\A[\s#>*_`\"'-]{0,6}BLOCKED\b")


class PipelineCancelled(Exception):
    """Raised inside the code-squad pipeline when the user stops the run."""


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.stem}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


# --- Telemetry -----------------------------------------------------------------------

_EVENT_DATA_KEYS = {
    "AGENT_MESSAGE": {"summary", "status"},
    "TOOL_CALL_START": {"tool_name"},
    "TOOL_CALL_END": {"tool_name", "status", "duration_ms", "error_kind"},
    # Counts and codes only: no prompt, reply or error text crosses the telemetry boundary.
    "AGENT_USAGE": {
        "agent_id", "model", "num_ctx", "prompt_tokens", "peak_prompt_tokens", "completion_tokens",
        "calls", "tool_calls", "tool_errors", "tools_active", "tools_total", "fail_unknown_tool",
        "fail_bad_arguments", "fail_tool_error", "fail_model_error", "fail_no_tool_call", "rounds_exhausted",
        "level", "flags",
    },
    "SCRATCHPAD_HANDOFF": {"status", "subagent_id", "result_count", "direction"},
    "ERROR": {"error", "status"},
    "RUN_STARTED": {"squad_id", "pattern"},
    "RUN_COMPLETE": {"status", "duration_ms"},
    "CODE_CHANGE_PREVIEW": {"path", "changed_lines", "file_exists"},
    "CODE_CHANGE_APPLIED": {"path", "changed_lines", "file_exists"},
    "EDITOR_CODE_PREVIEW": {"changed_lines"},
    "EDITOR_CODE_EXECUTION": {"status", "diagnostic_lines"},
    "EDITOR_CODE_UPDATE": {"content", "changed_lines"},
    "AGENT_STARTED": {"agent_id", "step", "attempt"},
    "AGENT_TOKEN": {"agent_id", "text"},
    "AGENT_DONE": {"agent_id", "step", "text"},
    "STEP_STATUS": {"step", "status", "attempt", "summary"},
    # Lead-driven squads: ids and counts only, never the assessment, task or result text.
    "LEAD_DECISION": {"cycle", "action", "agent_id", "status"},
    "TASK_STATUS": {"task_id", "agent_id", "status", "cycle"},
    # One per model call of a Lead run (each member tool round, each Lead call): the live gauge.
    "CONTEXT_USAGE": {"agent_id", "task_id", "round", "estimated_tokens", "num_ctx", "percent"},
    # A new squad scratchpad entry during a run: the live viewer fetches it by version. The
    # entry's text stays in the local scratchpad and never crosses the stream.
    "SCRATCHPAD_ENTRY": {"entry_id", "kind", "author", "version"},
}
_EVENT_TYPES = frozenset(_EVENT_DATA_KEYS)
# Streamed token chunks are delivered to live listeners only; AGENT_DONE carries
# the full text, so keeping them out of history stops them evicting real events.
_LIVE_ONLY_EVENTS = frozenset({"AGENT_TOKEN"})
_SAFE_STATUSES = {
    "running", "success", "nothing_found", "error", "no_context_found",
    "healthy", "degraded", "failing", "skipped", "cancelled",
    # Lead-driven squads: rejected decisions, task outcomes and the incomplete run status.
    "rejected", "done", "failed", "timed_out", "incomplete",
}
_MULTILINE_LIMITS = {
    "text": 20_000,
    "content": 1_000_000,
}
_COUNT_KEYS = {
    "duration_ms", "result_count", "attempt", "num_ctx", "prompt_tokens", "peak_prompt_tokens",
    "completion_tokens", "calls", "tool_calls", "tool_errors", "tools_active", "tools_total",
    "fail_unknown_tool", "fail_bad_arguments", "fail_tool_error", "fail_model_error", "fail_no_tool_call",
    "rounds_exhausted", "cycle", "round", "estimated_tokens", "version",
}
_ERROR_KINDS = {"unknown_tool", "bad_arguments", "tool_error", "model_error"}
# Handoff tools a squad agent always keeps, however small its model's tool limit is.
SQUAD_PINNED_TOOLS = ("read_squad_scratchpad", "write_squad_scratchpad")
# Appended to every squad member's system prompt during a squad run.
SQUAD_RUN_CONSTRAINT = (
    "\n\n## Squad run constraint\n"
    "Do not call or delegate to other agents. The orchestrator controls the "
    "workflow order; complete only your assigned step using the supplied handoff."
)
_TRACE_CONTEXT: ContextVar[tuple[str, str] | None] = ContextVar(
    "orchestration_trace_context", default=None
)


def _bounded_text(value: Any, limit: int = 300) -> str:
    return str(value or "").replace("\r", " ").replace("\n", " ")[:limit]


def _safe_identifier(value: Any, limit: int = 80) -> str:
    text = _bounded_text(value, limit)
    return text if re.fullmatch(r"[A-Za-z0-9_.-]+", text) else "unknown"


def _sse_frame(trace_id: str, event: dict[str, Any]) -> str:
    payload = f"event: telemetry\ndata: {json.dumps(event)}\n\n"
    if event["event_type"] in _LIVE_ONLY_EVENTS:
        return payload
    return f"id: {trace_id}:{event['sequence']}\n{payload}"


def parse_last_event_id(value: str | None) -> int:
    """Read the sequence number from an SSE Last-Event-ID such as 'tr_x:12'."""
    try:
        return max(0, int(str(value or "").rsplit(":", 1)[-1]))
    except ValueError:
        return 0


class TelemetryBus:
    """Bounded, thread-safe telemetry history and live trace subscriptions."""

    def __init__(
        self,
        max_traces: int = 100,
        max_events_per_trace: int = 500,
        max_listeners_per_trace: int = 8,
        max_listeners: int = 32,
    ):
        self._max_traces = max_traces
        self._max_events_per_trace = max_events_per_trace
        self._max_listeners_per_trace = max_listeners_per_trace
        self._max_listeners = max_listeners
        self._traces: OrderedDict[str, deque[dict[str, Any]]] = OrderedDict()
        self._listeners: dict[str, set[queue.Queue]] = {}
        self._sequence: dict[str, int] = {}
        self._finished: set[str] = set()
        self._lock = threading.RLock()

    def _evict_old_traces(self) -> None:
        while len(self._traces) > self._max_traces:
            old_trace_id, _ = self._traces.popitem(last=False)
            if old_trace_id not in self._listeners:
                self._sequence.pop(old_trace_id, None)
                self._finished.discard(old_trace_id)

    @staticmethod
    def _offer(listener: queue.Queue, item: Any) -> None:
        """Queue an item, dropping the oldest one when the listener is full."""
        try:
            listener.put_nowait(item)
        except queue.Full:
            try:
                listener.get_nowait()
            except queue.Empty:
                pass
            listener.put_nowait(item)

    def initialize_trace(self, trace_id: str) -> None:
        with self._lock:
            if trace_id in self._traces:
                raise ValueError(f"Trace ID already exists: {trace_id}")
            self._traces[trace_id] = deque(maxlen=self._max_events_per_trace)
            self._sequence[trace_id] = 0
            self._evict_old_traces()

    @staticmethod
    def _sanitize(key: str, value: Any) -> Any:
        if key in _COUNT_KEYS:
            try:
                return max(0, int(value))
            except (TypeError, ValueError):
                return 0
        if key == "level":
            return value if value in {"ok", "warn", "crit"} else "unknown"
        if key == "error_kind":
            return value if value in _ERROR_KINDS else ""
        if key == "flags":
            return ",".join(_safe_identifier(flag) for flag in value[:12]) if isinstance(value, list) else ""
        if key in {"tool_name", "subagent_id", "squad_id", "agent_id", "step", "task_id", "entry_id", "author"}:
            return _safe_identifier(value)
        if key == "kind":
            return value if value in squad_scratchpad.KINDS else "unknown"
        if key == "action":
            return value if value in {"delegate", "finish"} else "unknown"
        if key == "percent":
            try:
                return round(min(1000.0, max(0.0, float(value))), 1)
            except (TypeError, ValueError):
                return 0.0
        if key == "path":
            path = _bounded_text(value, 512).replace("\\", "/")
            parts = path.split("/")
            return (
                path
                if path
                and not path.startswith("/")
                and not (len(path) > 1 and path[1] == ":")
                and all(part not in {".", ".."} for part in parts)
                else ""
            )
        if key in {"changed_lines", "diagnostic_lines"}:
            return [
                max(1, int(line))
                for line in value[:120]
                if isinstance(line, int) and not isinstance(line, bool) and line > 0
            ] if isinstance(value, list) else []
        if key == "file_exists":
            return bool(value)
        if key == "status":
            status = _bounded_text(value, 40)
            return status if status in _SAFE_STATUSES else "unknown"
        if key in {"summary", "error"}:
            return _bounded_text(value, 500)
        if key in _MULTILINE_LIMITS:
            return str(value or "")[: _MULTILINE_LIMITS[key]]
        if key == "pattern":
            pattern = _bounded_text(value, 40)
            return pattern if pattern in {"sequential", "fanout", "router", "lead"} else "unknown"
        if key == "direction":
            direction = _bounded_text(value, 20)
            return direction if direction in {"read", "write"} else "unknown"
        return _bounded_text(value)

    def log_event(
        self,
        trace_id: str,
        event_type: str,
        sender: str,
        receiver: str,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if event_type not in _EVENT_TYPES:
            raise ValueError(f"Unknown telemetry event type: {event_type}")
        allowed = _EVENT_DATA_KEYS.get(event_type, {"status"})
        safe_data = {
            key: self._sanitize(key, data[key])
            for key in allowed
            if data and key in data
        }
        live_only = event_type in _LIVE_ONLY_EVENTS
        with self._lock:
            events = self._traces.get(trace_id)
            if events is None:
                events = deque(maxlen=self._max_events_per_trace)
                self._traces[trace_id] = events
                self._sequence[trace_id] = 0
            self._traces.move_to_end(trace_id)
            if not live_only:
                self._sequence[trace_id] += 1
            event = {
                "trace_id": trace_id,
                "sequence": self._sequence[trace_id],
                "event_type": event_type,
                "sender": _safe_identifier(sender),
                "receiver": _safe_identifier(receiver),
                "data": safe_data,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            if not live_only:
                events.append(event)
            listeners = tuple(self._listeners.get(trace_id, ()))
            self._evict_old_traces()
            for listener in listeners:
                self._offer(listener, event)
            return event

    def has_trace(self, trace_id: str) -> bool:
        with self._lock:
            return trace_id in self._traces

    def has_listener_capacity(self, trace_id: str) -> bool:
        with self._lock:
            listeners = self._listeners.get(trace_id, set())
            total_listeners = sum(len(items) for items in self._listeners.values())
            return (
                len(listeners) < self._max_listeners_per_trace
                and total_listeners < self._max_listeners
            )

    def get_trace_history(self, trace_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._traces.get(trace_id, ()))

    def finish_trace(self, trace_id: str) -> None:
        with self._lock:
            self._finished.add(trace_id)
            for listener in tuple(self._listeners.get(trace_id, ())):
                self._offer(listener, None)

    def subscribe(self, trace_id: str, after: int = 0) -> Iterator[str]:
        """Stream events newer than ``after`` so a reconnect does not replay history."""
        listener: queue.Queue = queue.Queue(maxsize=100)
        with self._lock:
            if trace_id not in self._traces:
                raise KeyError(trace_id)
            listeners = self._listeners.setdefault(trace_id, set())
            total_listeners = sum(len(items) for items in self._listeners.values())
            if (
                len(listeners) >= self._max_listeners_per_trace
                or total_listeners >= self._max_listeners
            ):
                raise RuntimeError(f"Trace listener limit reached: {trace_id}")
            listeners.add(listener)
            history = list(self._traces[trace_id])
            finished = trace_id in self._finished

        sequence = max(0, int(after or 0))
        try:
            for event in history:
                if event["sequence"] <= sequence:
                    if event["event_type"] == "RUN_COMPLETE":
                        return
                    continue
                sequence = event["sequence"]
                yield _sse_frame(trace_id, event)
                if event["event_type"] == "RUN_COMPLETE":
                    return
            if finished:
                return

            keep_alive_count = 0
            while True:
                try:
                    event = listener.get(timeout=15)
                except queue.Empty:
                    yield ": keep-alive\n\n"
                    keep_alive_count += 1
                    if keep_alive_count >= 40:
                        return
                    continue
                keep_alive_count = 0
                if event is None:
                    with self._lock:
                        if trace_id in self._finished:
                            return
                    continue
                if event["event_type"] in _LIVE_ONLY_EVENTS:
                    yield _sse_frame(trace_id, event)
                    continue
                if event["sequence"] <= sequence:
                    continue
                sequence = event["sequence"]
                yield _sse_frame(trace_id, event)
                if event["event_type"] == "RUN_COMPLETE":
                    return
        finally:
            with self._lock:
                listeners = self._listeners.get(trace_id)
                if listeners:
                    listeners.discard(listener)
                    if not listeners:
                        self._listeners.pop(trace_id, None)

    @contextmanager
    def agent_context(self, trace_id: str, agent_id: str) -> Iterator[None]:
        token = _TRACE_CONTEXT.set((trace_id, agent_id))
        try:
            yield
        finally:
            _TRACE_CONTEXT.reset(token)

    def current_context(self) -> tuple[str, str] | None:
        return _TRACE_CONTEXT.get()


_LEVEL_RANK = {"ok": 0, "warn": 1, "crit": 2}
_FAILURE_KEYS = ("unknown_tool", "bad_arguments", "tool_error", "model_error", "no_tool_call")


def usage_event_data(agent_id: str, stats: dict[str, Any]) -> dict[str, Any]:
    """The AGENT_USAGE payload for one agent turn, from Agent.run_stats()."""
    failures = stats["failures"]
    data = {
        "agent_id": agent_id,
        "model": stats["model"],
        "num_ctx": stats["num_ctx"],
        "prompt_tokens": stats["prompt_tokens_last"] or 0,
        "peak_prompt_tokens": stats["peak_prompt_tokens"],
        "completion_tokens": stats["completion_tokens"],
        "calls": stats["llm_calls"],
        "tool_calls": stats["tool_calls"],
        "tool_errors": stats["tool_errors"],
        "tools_active": stats["tools_active"],
        "tools_total": stats["tools_total"],
        "rounds_exhausted": failures.get("rounds_exhausted", 0),
        "level": stats["level"],
        "flags": stats["flags"],
    }
    for kind in _FAILURE_KEYS:
        data[f"fail_{kind}"] = failures.get(kind, 0)
    return data


def stream_usage_data(agent_id: str, model: str, num_ctx: int, prompt: int | None,
                      completion: int | None) -> dict[str, Any]:
    """AGENT_USAGE for a text-only streamed turn, which has no Agent object to ask."""
    percent = round(prompt / num_ctx * 100, 1) if prompt and num_ctx else 0.0
    level, flags = context_window.window_status(percent)
    return usage_event_data(agent_id, {
        "model": model, "num_ctx": num_ctx, "prompt_tokens_last": prompt,
        "peak_prompt_tokens": prompt or 0, "completion_tokens": completion or 0, "llm_calls": 1,
        "tool_calls": 0, "tool_errors": 0, "tools_active": 0, "tools_total": 0,
        "failures": {}, "level": level, "flags": flags,
    })


def summarize_agent_usage(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-agent and whole-run figures from one trace's AGENT_USAGE and handoff events."""
    agents: dict[str, dict[str, Any]] = {}
    scratchpad = {"read": 0, "write": 0}
    for event in events:
        event_type = event.get("event_type")
        data = event.get("data") or {}
        if event_type == "SCRATCHPAD_HANDOFF" and data.get("direction") in scratchpad:
            scratchpad[data["direction"]] += 1
        if event_type != "AGENT_USAGE":
            continue
        agent_id = str(data.get("agent_id") or event.get("sender") or "unknown")
        entry = agents.setdefault(agent_id, {
            "agent_id": agent_id, "model": "", "num_ctx": 0, "turns": 0, "llm_calls": 0,
            "prompt_tokens": 0, "peak_prompt_tokens": 0, "completion_tokens": 0,
            "tool_calls": 0, "tool_errors": 0, "failures": {kind: 0 for kind in _FAILURE_KEYS},
            "rounds_exhausted": 0, "level": "ok", "flags": [], "tools_active": 0, "tools_total": 0,
        })
        entry["turns"] += 1
        entry["tools_active"] = int(data.get("tools_active") or 0)
        entry["tools_total"] = int(data.get("tools_total") or 0)
        entry["model"] = str(data.get("model") or entry["model"])
        entry["num_ctx"] = int(data.get("num_ctx") or entry["num_ctx"])
        entry["llm_calls"] += int(data.get("calls") or 0)
        entry["prompt_tokens"] += int(data.get("prompt_tokens") or 0)
        entry["peak_prompt_tokens"] = max(entry["peak_prompt_tokens"], int(data.get("peak_prompt_tokens") or 0))
        entry["completion_tokens"] += int(data.get("completion_tokens") or 0)
        entry["tool_calls"] += int(data.get("tool_calls") or 0)
        entry["tool_errors"] += int(data.get("tool_errors") or 0)
        for kind in _FAILURE_KEYS:
            entry["failures"][kind] += int(data.get(f"fail_{kind}") or 0)
        entry["rounds_exhausted"] += int(data.get("rounds_exhausted") or 0)
        if _LEVEL_RANK.get(data.get("level"), 0) > _LEVEL_RANK[entry["level"]]:
            entry["level"] = data["level"]
        entry["flags"] = sorted(set(entry["flags"]) | {f for f in str(data.get("flags") or "").split(",") if f})
    for entry in agents.values():
        entry["percent_peak"] = (
            round(entry["peak_prompt_tokens"] / entry["num_ctx"] * 100, 1) if entry["num_ctx"] else 0.0
        )
    values = list(agents.values())
    worst = max(values, key=lambda entry: _LEVEL_RANK[entry["level"]], default=None)
    return {
        "agents": values,
        "summary": {
            "level": worst["level"] if worst else "ok",
            "percent_peak": max((entry["percent_peak"] for entry in values), default=0.0),
            "tool_calls": sum(entry["tool_calls"] for entry in values),
            "tool_errors": sum(entry["tool_errors"] for entry in values),
            "scratchpad_reads": scratchpad["read"],
            "scratchpad_writes": scratchpad["write"],
        },
    }


# --- Run results ---------------------------------------------------------------------

class OrchestrationRunResults:
    """Bounded in-memory storage for completed workflow results."""

    def __init__(self, max_results: int = 100):
        self._max_results = max_results
        self._results: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.RLock()

    def save(self, trace_id: str, result: dict[str, Any]) -> None:
        with self._lock:
            self._results[trace_id] = result
            self._results.move_to_end(trace_id)
            while len(self._results) > self._max_results:
                self._results.popitem(last=False)

    def get(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            result = self._results.get(trace_id)
            return dict(result) if result is not None else None

    def latest_for_squad(self, squad_id: str) -> dict[str, Any] | None:
        with self._lock:
            return next(
                (
                    dict(result)
                    for result in reversed(self._results.values())
                    if result.get("squad_id") == squad_id
                ),
                None,
            )


# --- CodeBuilder run state -----------------------------------------------------------

class CodeBuilderRunState:
    """Bounded, trace-scoped CodeBuilder editor buffers, previews, execution results,
    handoff history and cancellation flags."""

    def __init__(self, max_traces: int = 100):
        self._max_traces = max_traces
        self._states: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._lock = threading.RLock()

    def begin(
        self,
        trace_id: str,
        editor_code: str,
        user_query: str = "",
        workflow_action: str = "all",
        editor_path: str = "",
    ) -> None:
        if not isinstance(editor_code, str):
            raise ValueError("The CodeBuilder editor buffer must be text.")
        if len(editor_code.encode("utf-8")) > MAX_EDITOR_CONTENT_BYTES:
            raise EditorBufferTooLargeError("The CodeBuilder editor buffer exceeds the 1 MB limit.")
        with self._lock:
            self._states[trace_id] = {
                "editor_code": editor_code,
                "user_query": user_query,
                "workflow_action": workflow_action,
                "editor_path": editor_path,
                "workspace_source": None,
                "preview": None,
                "execution": None,
                "handoff": None,
                "handoffs": [],
                "cancelled": False,
            }
            self._states.move_to_end(trace_id)
            while len(self._states) > self._max_traces:
                self._states.popitem(last=False)

    def save_preview(self, trace_id: str, content: str, changed_lines: list[int]) -> bool:
        if not isinstance(content, str):
            raise ValueError("The editor preview must be text.")
        if len(content.encode("utf-8")) > MAX_EDITOR_CONTENT_BYTES:
            raise ValueError("The editor preview exceeds the 1 MB limit.")
        with self._lock:
            state = self._states.get(trace_id)
            if state is None:
                return False
            state["preview"] = {"content": content, "changed_lines": list(changed_lines)}
            self._states.move_to_end(trace_id)
            return True

    def _matches_source(self, state: dict[str, Any], code: str) -> bool:
        preview = state.get("preview")
        return (
            code == state["editor_code"]
            or (preview is not None and code == preview["content"])
            or code == state.get("workspace_source")
        )

    def save_execution(
        self,
        trace_id: str,
        code: str,
        result: dict[str, Any],
        allow_non_editor_source: bool = False,
    ) -> bool:
        with self._lock:
            state = self._states.get(trace_id)
            if state is None:
                return False
            source_matches_editor = self._matches_source(state, code)
            if not source_matches_editor and not allow_non_editor_source:
                return False
            state["execution"] = {**result, "source_matches_editor": source_matches_editor}
            self._states.move_to_end(trace_id)
            return True

    def save_workspace_source(self, trace_id: str, path: str, content: str) -> bool:
        def normalize(value: str) -> str:
            return value.replace("\\", "/").removeprefix("./").casefold()

        with self._lock:
            state = self._states.get(trace_id)
            if (
                state is None
                or not state.get("editor_path")
                or normalize(path) != normalize(str(state["editor_path"]))
            ):
                return False
            state["workspace_source"] = content
            self._states.move_to_end(trace_id)
            return True

    def matches_editor_source(self, trace_id: str, code: str) -> bool:
        with self._lock:
            state = self._states.get(trace_id)
            return state is not None and self._matches_source(state, code)

    def save_handoff(
        self, trace_id: str, subagent_id: str, task_type: str, status: str, payload: Any
    ) -> None:
        with self._lock:
            state = self._states.setdefault(
                trace_id,
                {"editor_code": "", "preview": None, "execution": None, "handoff": None, "handoffs": []},
            )
            handoff = {
                "subagent_id": subagent_id,
                "task_type": task_type,
                "status": status,
                "payload": payload,
            }
            handoffs = state.setdefault("handoffs", [])
            if handoffs and handoffs[-1] == handoff:
                state["handoff"] = handoffs[-1]
                return
            handoffs.append(handoff)
            state["handoff"] = handoff
            self._states.move_to_end(trace_id)

    def _get_copy(self, trace_id: str, key: str) -> dict[str, Any] | None:
        with self._lock:
            state = self._states.get(trace_id)
            value = state.get(key) if state else None
            return dict(value) if value is not None else None

    def get_handoff(self, trace_id: str) -> dict[str, Any] | None:
        return self._get_copy(trace_id, "handoff")

    def get_handoffs(self, trace_id: str) -> list[dict[str, Any]]:
        with self._lock:
            state = self._states.get(trace_id)
            handoffs = state.get("handoffs", []) if state else []
            return [dict(handoff) for handoff in handoffs]

    def get_preview(self, trace_id: str) -> dict[str, Any] | None:
        return self._get_copy(trace_id, "preview")

    def get_execution(self, trace_id: str) -> dict[str, Any] | None:
        return self._get_copy(trace_id, "execution")

    def get_editor_code(self, trace_id: str) -> str | None:
        with self._lock:
            state = self._states.get(trace_id)
            return state.get("editor_code") if state else None

    def cancel(self, trace_id: str) -> bool:
        with self._lock:
            state = self._states.get(trace_id)
            if state is None:
                return False
            state["cancelled"] = True
            return True

    def is_cancelled(self, trace_id: str) -> bool:
        with self._lock:
            state = self._states.get(trace_id)
            return bool(state and state.get("cancelled"))

    def discard(self, trace_id: str) -> None:
        with self._lock:
            self._states.pop(trace_id, None)


# --- Squad registry --------------------------------------------------------------------

class SquadRegistry:
    """Registered agent squads and persistent aggregate health metrics."""

    DATA_DIR = COMPONENT_ROOT / "data"
    METRICS_PATH = DATA_DIR / "orchestration_squad_metrics.json"
    SQUADS_PATH = DATA_DIR / "orchestration_squads.json"
    DEFAULT_DEFINITIONS = {
        "rag-squad": {
            "squad_id": "rag-squad",
            "name": "RAG Knowledge Squad",
            "description": "Retrieves evidence from knowledge branches and prepares grounded answers.",
            "primary_agent": "rag-presenter",
            "subagents": ["rag-retriever"],
            "default_pattern": "sequential",
        },
        CODE_SQUAD_ID: {
            "squad_id": CODE_SQUAD_ID,
            "name": "Code Development Squad",
            "description": "Plans code work, builds requested changes, and troubleshoots results.",
            "primary_agent": "code-planer",
            "subagents": ["code-builder", "tester", "code-troubleshooter"],
            "default_pattern": "sequential",
        },
    }

    def __init__(self):
        self._lock = threading.RLock()

    def migrate_legacy(self) -> list[str]:
        """Move squad files left by the former ``agentMemory`` package, once each."""
        moved = []
        for target in (self.SQUADS_PATH, self.METRICS_PATH):
            legacy = LEGACY_DATA_DIR / target.name
            if target.exists() or not legacy.is_file():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(legacy), str(target))
            moved.append(target.name)
        return moved

    def _read_json(self, path: Path, label: str) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Could not read {label} '{path}': {exc}") from exc
        if not isinstance(data, dict):
            raise RuntimeError(f"{label} must contain a JSON object: {path}")
        return data

    def _read_metrics(self) -> dict[str, dict[str, Any]]:
        return self._read_json(self.METRICS_PATH, "Squad metrics")

    @staticmethod
    def _squad_folders():
        """The squad-folder service, imported lazily: the ``squads`` package imports this module."""
        from squads.logic_squad_folders import squad_manager

        return squad_manager

    def _folder_definition(self, squad_id: str, data: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
        """A registry-shaped definition built from a folder's ``squad.json``."""
        from squads.logic_squad_folders import normalize_pipeline

        pipeline = data.get("pipeline")
        return {
            **(saved or {}),
            "squad_id": squad_id,
            "name": str(data.get("name") or (saved or {}).get("name") or squad_id),
            "description": str(data.get("description") or ""),
            "objective": str(data.get("objective") or ""),
            "primary_agent": str(data.get("lead") or ""),
            "subagents": [str(member) for member in data.get("members") or []],
            "default_pattern": self.normalize_pattern(str(data.get("pattern"))),
            "max_parallel": 1,
            "pipeline": normalize_pipeline(pipeline) if isinstance(pipeline, dict) else None,
            "definition": "folder",
            # The squad's own knowledge branch: its members search it when they name none.
            "knowledge_branch": str(data.get("knowledge_branch") or ""),
        }

    def _read_definitions(self) -> dict[str, dict[str, Any]]:
        """Every squad: registry entries, overlaid by their squad folder's ``squad.json``, plus
        folder-only squads. A folder ``squad.json`` with a ``pattern`` is the squad's definition;
        one with only labels just renames the registry entry. Write paths use ``_read_saved``
        so folder data is never copied into the registry file."""
        definitions = {key: {**value, "definition": "registry"} for key, value in self._read_saved().items()}
        folders = self._squad_folders()
        full = folders.definitions()
        for squad_id, data in full.items():
            try:
                definitions[squad_id] = self._folder_definition(squad_id, data, definitions.get(squad_id))
            except ValueError:
                continue  # an unknown pattern in squad.json; the Squad folders page reports it
        for squad_id, definition in definitions.items():
            if squad_id in full:
                continue
            try:
                labels = folders.read_definition(squad_id)
            except ValueError:
                labels = None
            if labels:
                definition["name"] = str(labels.get("name") or definition.get("name") or squad_id)
                if "description" in labels:
                    definition["description"] = str(labels.get("description") or "")
        return definitions

    def has_folder_definition(self, squad_id: str) -> bool:
        """True when the squad is defined by ``library/squads/<id>/squad.json``."""
        return squad_id in self._squad_folders().definitions()

    def _read_saved(self) -> dict[str, dict[str, Any]]:
        """The registry file as stored (the built-in defaults when it does not exist yet)."""
        if not self.SQUADS_PATH.is_file():
            return {key: dict(value) for key, value in self.DEFAULT_DEFINITIONS.items()}
        saved = self._read_json(self.SQUADS_PATH, "Squad definitions")
        definitions = {}
        for squad_id, definition in saved.items():
            if not isinstance(definition, dict):
                raise RuntimeError(f"Invalid squad definition for '{squad_id}'.")
            definitions[squad_id] = dict(definition)
            definitions[squad_id]["default_pattern"] = self.normalize_pattern(
                definitions[squad_id].get("default_pattern", "sequential")
            )
            definitions[squad_id]["max_parallel"] = 1
            if squad_id == "thinker":
                self._migrate_thinker_topology(definitions[squad_id])
            if definitions[squad_id].get("primary_agent"):
                definitions[squad_id]["subagents"] = [
                    member_id for member_id in definitions[squad_id].get("subagents", [])
                    if member_id != definitions[squad_id]["primary_agent"]
                ]
        self._migrate_code_squad_topology(definitions.get(CODE_SQUAD_ID))
        return definitions

    @staticmethod
    def _migrate_thinker_topology(thinker: dict[str, Any]) -> None:
        """Normalize the legacy Thinker squad to its complete ordered workflow."""
        if thinker.get("primary_agent") != "problem-orchestrator":
            return
        subagents = thinker.get("subagents")
        if not isinstance(subagents, list):
            subagents = []
        pipeline_steps = set(THINKER_PIPELINE_STEPS)
        extras = [
            member_id for member_id in subagents
            if member_id != "problem-orchestrator" and member_id not in pipeline_steps
        ]
        thinker["subagents"] = [*THINKER_PIPELINE_STEPS, *extras]

    @staticmethod
    def _migrate_code_squad_topology(code_squad: dict[str, Any] | None) -> None:
        """Rewrite a saved pre-tester code squad to builder -> tester -> troubleshooter."""
        subagents = code_squad.get("subagents") if code_squad else None
        if not isinstance(subagents, list):
            return
        if not {"code-builder", "code-troubleshooter"} <= set(subagents):
            return
        if "code-error-triager" not in subagents and "tester" in subagents:
            return
        legacy_ids = {"code-builder", "code-troubleshooter", "code-error-triager", "tester"}
        extras = [agent_id for agent_id in subagents if agent_id not in legacy_ids]
        code_squad["subagents"] = ["code-builder", "tester", "code-troubleshooter", *extras]

    def list_agent_catalog(self) -> dict[str, list[dict[str, str]]]:
        agents = [
            {
                "id": str(agent["id"]),
                "name": str(agent.get("name") or agent["id"]),
                "description": str(agent.get("description") or ""),
            }
            for agent in agent_library.list_agents()
        ]
        root = agent_library.LIBRARY_ROOT
        if not root.is_dir():
            raise RuntimeError(f"Agent library folder does not exist: {root}")
        subagents = []
        for path in sorted(agent_library.subagent_files().values(), key=lambda item: item.name.lower()):
            # A bad file in the built-in library is a hard error; one in an extra source folder is
            # skipped so a stray file elsewhere cannot take the whole catalog down.
            external = not agent_library.is_builtin(path)
            try:
                try:
                    definition = yaml.safe_load(path.read_text(encoding="utf-8"))
                except (OSError, yaml.YAMLError) as exc:
                    raise RuntimeError(f"Could not load sub-agent definition '{path}': {exc}") from exc
                if not isinstance(definition, dict):
                    raise RuntimeError(f"Sub-agent definition must be a YAML object: {path}")
                agent_id = path.stem
                declared_id = str(definition.get("id") or agent_id)
                if declared_id != agent_id:
                    raise RuntimeError(
                        f"Sub-agent id '{declared_id}' does not match definition filename '{path.name}'."
                    )
            except RuntimeError:
                if external:
                    continue
                raise
            subagents.append(
                {
                    "id": agent_id,
                    "name": str(definition.get("name") or agent_id),
                    "description": str(definition.get("description") or ""),
                    "path": agent_library.display_path(path),
                    "external": external,
                    "folder": agent_library.definition_folder(path),
                    "source": agent_library.definition_source(path),
                }
            )
        return {"agents": agents, "subagents": subagents}

    def list_squads(self) -> list[dict[str, Any]]:
        with self._lock:
            definitions = self._read_definitions()
            metrics = self._read_metrics()
        squads = []
        for squad_id, definition in definitions.items():
            values = metrics.get(squad_id, {})
            squads.append(
                {
                    "default_pattern": "sequential",
                    "max_parallel": DEFAULT_MAX_PARALLEL,
                    **definition,
                    "metrics": {
                        "total_runs": int(values.get("total_runs", 0)),
                        "successful_runs": int(values.get("successful_runs", 0)),
                        "failed_runs": int(values.get("failed_runs", 0)),
                        "average_duration_ms": float(values.get("average_duration_ms", 0)),
                        "last_duration_ms": int(values.get("last_duration_ms", 0)),
                        "last_status": str(values.get("last_status", "healthy")),
                    },
                }
            )
        return squads

    def get_squad(self, squad_id: str) -> dict[str, Any] | None:
        return next((squad for squad in self.list_squads() if squad["squad_id"] == squad_id), None)

    def get_squad_id_for_primary_agent(self, agent_id: str) -> str | None:
        if not agent_id:
            return None
        return next(
            (squad["squad_id"] for squad in self.list_squads()
             if squad.get("primary_agent") and squad["primary_agent"] == agent_id),
            None,
        )

    SQUAD_PATTERNS = ("sequential", "lead")

    @classmethod
    def normalize_pattern(cls, pattern: str | None) -> str:
        if pattern in {"sequential", "fanout", "router"}:
            return "sequential"
        if pattern == "lead":
            return "lead"
        raise ValueError(f"Pattern must be one of: {', '.join(cls.SQUAD_PATTERNS)}")

    @staticmethod
    def _refuse_registry_lead(pattern: str) -> None:
        """Lead squads keep their pipeline in a squad folder, so the registry cannot hold one."""
        if pattern == "lead":
            raise ValueError(
                "Lead-pattern squads are defined in a squad folder (library/squads/<id>/squad.json); "
                "create or change them in Squad folders."
            )

    def _validate_definition(self, name: str, primary_agent: str, subagents: list[str]) -> None:
        """Members must be sub-agents or known orchestrator-owned steps."""
        if not name.strip():
            raise ValueError("Squad name is required.")
        if not primary_agent and not subagents:
            raise ValueError("A squad must have at least a primary agent or sub-agent members.")
        catalog = self.list_agent_catalog()
        if primary_agent:
            agent_ids = {agent["id"] for agent in catalog["agents"]}
            if primary_agent not in agent_ids:
                raise ValueError(f"Primary agent is not available: {primary_agent}")
            if primary_agent in subagents:
                raise ValueError("The primary agent cannot also be a squad member.")
        subagent_ids = {agent["id"] for agent in catalog["subagents"]}
        if len(set(subagents)) != len(subagents):
            raise ValueError("Sub-agent selections must not contain duplicates.")
        unknown = [
            agent_id for agent_id in subagents
            if agent_id not in subagent_ids and agent_id not in PROGRAMMATIC_SQUAD_STEPS
            and agent_id not in LEAD_NOVOUS_STEPS  # steps Novous runs itself need no agent file
        ]
        if unknown:
            raise ValueError(
                "Squad members must be sub-agents or supported programmatic steps; "
                f"members not available to the orchestrator: {', '.join(unknown)}"
            )

    def _validate_runtime(self, pattern: str, max_parallel: int) -> None:
        self.normalize_pattern(pattern)
        if int(max_parallel) < 1:
            raise ValueError("max_parallel must be at least 1.")

    def create_squad(
        self,
        name: str,
        description: str,
        primary_agent: str,
        subagents: list[str],
        default_pattern: str = "sequential",
        max_parallel: int = DEFAULT_MAX_PARALLEL,
    ) -> dict[str, Any]:
        clean_name = name.strip()
        default_pattern = self.normalize_pattern(default_pattern)
        self._refuse_registry_lead(default_pattern)
        self._validate_definition(clean_name, primary_agent, subagents)
        self._validate_runtime(default_pattern, max_parallel)
        base_id = re.sub(r"[^a-z0-9]+", "-", clean_name.lower()).strip("-")
        if not base_id:
            raise ValueError("Squad name must contain letters or numbers.")
        with self._lock:
            taken = set(self._read_definitions())
            definitions = self._read_saved()
            squad_id = base_id
            suffix = 2
            while squad_id in taken or squad_id in definitions:
                squad_id = f"{base_id}-{suffix}"
                suffix += 1
            definitions[squad_id] = {
                "squad_id": squad_id,
                "name": clean_name,
                "description": description.strip(),
                "primary_agent": primary_agent,
                "subagents": list(subagents),
                "default_pattern": default_pattern,
                "max_parallel": 1,
            }
            _write_json_atomic(self.SQUADS_PATH, definitions)
        return self.get_squad(squad_id)

    UPDATABLE_FIELDS = ("name", "description", "primary_agent", "subagents", "default_pattern", "max_parallel")

    def update_squad(self, squad_id: str, **fields: Any) -> dict[str, Any] | None:
        """Change a registered squad's members, pattern or labels; ``None`` when it does not exist."""
        unknown = set(fields) - set(self.UPDATABLE_FIELDS)
        if unknown:
            raise ValueError(f"Squad fields cannot be updated: {', '.join(sorted(unknown))}")
        if self.has_folder_definition(squad_id):
            return self._update_folder_labels(squad_id, fields)
        with self._lock:
            definitions = self._read_saved()
            if squad_id not in definitions:
                return None
            updated = {**definitions[squad_id], **{k: v for k, v in fields.items() if v is not None}}
            updated["subagents"] = list(updated.get("subagents") or [])
            updated["default_pattern"] = self.normalize_pattern(updated.get("default_pattern", "sequential"))
            self._refuse_registry_lead(updated["default_pattern"])
            self._validate_definition(
                str(updated.get("name") or ""), str(updated.get("primary_agent") or ""), updated["subagents"]
            )
            updated["name"] = str(updated["name"]).strip()
            updated["description"] = str(updated.get("description") or "").strip()
            updated["max_parallel"] = 1
            self._validate_runtime(updated.get("default_pattern", "sequential"), updated["max_parallel"])
            definitions[squad_id] = updated
            _write_json_atomic(self.SQUADS_PATH, definitions)
        return self.get_squad(squad_id)

    def _update_folder_labels(self, squad_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
        """A folder-defined squad: only its name and description change here, written to squad.json.
        Its lead, members and pattern belong to the squad folder builder."""
        current = self.get_squad(squad_id) or {}
        changes = {
            "primary_agent": fields.get("primary_agent"),
            "subagents": fields.get("subagents"),
            "default_pattern": (
                self.normalize_pattern(fields["default_pattern"]) if fields.get("default_pattern") else None
            ),
        }
        changed = [key for key, value in changes.items() if value is not None and value != current.get(key)]
        if changed:
            raise ValueError(
                f"'{squad_id}' is defined in library/squads/{squad_id}/squad.json; change its lead, "
                "members or pattern in Squad folders."
            )
        folders = self._squad_folders()
        with self._lock:
            data = folders.read_definition(squad_id) or {}
            if fields.get("name") is not None:
                if not str(fields["name"]).strip():
                    raise ValueError("Squad name is required.")
                data["name"] = str(fields["name"]).strip()
            if fields.get("description") is not None:
                data["description"] = str(fields["description"]).strip()
            folders.write_definition(squad_id, data)
        return self.get_squad(squad_id)

    def delete_squad(self, squad_id: str) -> bool:
        """Remove a registration and its metrics; agent definitions are never touched.
        A folder-defined squad is deleted from Squad folders instead."""
        if self.has_folder_definition(squad_id):
            raise ValueError(
                f"'{squad_id}' is defined in library/squads/{squad_id}/squad.json; delete it from Squad folders."
            )
        with self._lock:
            definitions = self._read_saved()
            if squad_id not in definitions:
                return False
        return self.forget(squad_id)

    def forget(self, squad_id: str) -> bool:
        """Drop a squad's registry entry and metrics, if any. Used once its folder is removed."""
        with self._lock:
            definitions = self._read_saved()
            found = squad_id in definitions
            if found:
                del definitions[squad_id]
                _write_json_atomic(self.SQUADS_PATH, definitions)
            metrics = self._read_metrics()
            if squad_id in metrics:
                metrics.pop(squad_id)
                _write_json_atomic(self.METRICS_PATH, metrics)
                found = True
        return found

    SUBAGENT_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
    SUBAGENT_DEFAULT_TOOLS = ("read_squad_scratchpad", "write_squad_scratchpad")

    def render_subagent_definition(self, subagent_id: str, name: str, description: str = "") -> str:
        """Render the standard sub-agent YAML definition without writing a file."""
        clean = str(subagent_id or "").strip().lower()
        if not self.SUBAGENT_ID_PATTERN.match(clean):
            raise ValueError("Sub-agent file name must be lowercase letters, digits, '-' or '_' (max 64).")
        clean_name = " ".join(str(name or "").split())
        clean_description = " ".join(str(description or "").split())
        if not clean_name:
            raise ValueError("Sub-agent name must not be empty.")
        role = clean_description or f"Complete the background tasks assigned to the {clean_name}."
        lines = [
            f"id: {clean}",
            f"name: {json.dumps(clean_name)}",
            f"description: {json.dumps(clean_description)}",
            "type: subagent",
            "mode: agent",
            "model: qwen2.5-coder:14b",
            "environment: workspace",
            "version: 1",
            "tools:",
            *(f"  - {tool}" for tool in self.SUBAGENT_DEFAULT_TOOLS),
            "prompt: |",
            f"  # {clean_name} Prompt",
            "",
            "  ## role",
            f"  You are the {clean_name}. {role}",
            "",
            "  ## purpose",
            "  Carry out the task you are given with the tools listed above and post the result to the shared scratchpad.",
            "",
            "  ## boundaries",
            "  - Only use the tools listed above.",
            "  - Never claim to have read, written or changed anything unless a tool result confirms it.",
            "  - Output clean, structured results without conversational chitchat.",
            "",
            "  ## output format & scratchpad handoff",
            "  Always call `write_squad_scratchpad` with these three values:",
            f'  agent: "{clean}"',
            '  title: "result"',
            "  content: your result as text or JSON",
        ]
        text = "\n".join(lines) + "\n"
        definition = yaml.safe_load(text)
        if definition.get("id") != clean or definition.get("name") != clean_name:
            raise ValueError("Could not build a valid sub-agent definition from that name.")
        return text

    def default_subagent_template(self) -> dict[str, str]:
        """Return the generated YAML scaffold, plus an editable prompt body whose sections are
        all [VARIABLE] placeholders — same pattern as the agent template — for the Prompt
        Starter wizard's chain-fill to write. ``render_subagent_definition`` itself is
        untouched, so sub-agents created outside the wizard still get fully-written text."""
        definition = self.render_subagent_definition(
            "novous-subagent", "[SUB-AGENT NAME]"
        )
        placeholder_prompt = "\n".join([
            "# [SUB-AGENT NAME] Prompt",
            "",
            "## Role",
            "[ROLE]",
            "",
            "## Purpose",
            "[PURPOSE]",
            "",
            "## Boundaries",
            "[BOUNDARIES]",
            "",
            "## Output Format",
            "[OUTPUT FORMAT]",
        ])
        return {
            "yaml": definition,
            "prompt": placeholder_prompt,
        }

    def create_subagent(self, subagent_id: str, name: str, description: str = "",
                        folder: str | None = None) -> dict[str, Any]:
        """Scaffold ``library/<folder>/<id>.yaml`` (default folder ``uncategorized``) with the
        standard role/purpose/handoff prompt."""
        clean = str(subagent_id or "").strip().lower()
        text = self.render_subagent_definition(clean, name, description)
        target = agent_library.folder_path(folder)
        path = target / f"{clean}.yaml"
        existing = agent_library.find_subagent_file(clean) if clean else None
        if path.exists() or existing is not None:
            where = agent_library.display_path(existing if existing else path)
            raise FileExistsError(f"Sub-agent already exists: {where}")
        target.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as handle:
            handle.write(text)
        return {"created": True, "subagent_id": clean, "path": agent_library.display_path(path),
                "folder": agent_library.definition_folder(path)}

    def delete_subagent(self, subagent_id: str) -> dict[str, Any]:
        """Delete a sub-agent YAML definition unless a registered squad still uses it."""
        clean = agent_library.normalize_agent_id(subagent_id)
        path = agent_library.find_subagent_file(clean)
        if path is None:
            raise FileNotFoundError(f"Sub-agent definition not found: {clean}.yaml in library/")
        if not agent_library.is_builtin(path):
            raise ValueError(
                f"Sub-agent '{clean}' lives in an extra folder ({agent_library.display_path(path)}). "
                "Delete the file there, or remove its folder from library/library_paths.json."
            )
        with self._lock:
            users = [squad["name"] for squad in self.list_squads() if clean in squad.get("subagents", [])]
            if users:
                raise ValueError(
                    f"Sub-agent '{clean}' is used by squad(s): {', '.join(users)}. "
                    "Remove it from those squads first."
                )
            path.unlink()
        return {"deleted": True, "subagent_id": clean, "path": agent_library.display_path(path)}

    def record_squad_run(self, squad_id: str, success: bool, duration_ms: int) -> None:
        if self.get_squad(squad_id) is None:
            raise ValueError(f"Unknown registered squad: {squad_id}")
        with self._lock:
            metrics = self._read_metrics()
            values = metrics.setdefault(
                squad_id,
                {
                    "total_runs": 0,
                    "successful_runs": 0,
                    "failed_runs": 0,
                    "average_duration_ms": 0,
                    "last_duration_ms": 0,
                    "last_status": "healthy",
                },
            )
            total = int(values.get("total_runs", 0)) + 1
            successful = int(values.get("successful_runs", 0)) + int(success)
            failed = int(values.get("failed_runs", 0)) + int(not success)
            duration = max(0, int(duration_ms))
            previous_average = float(values.get("average_duration_ms", 0))
            values.update(
                total_runs=total,
                successful_runs=successful,
                failed_runs=failed,
                average_duration_ms=round(((previous_average * (total - 1)) + duration) / total, 2),
                last_duration_ms=duration,
                last_status=(
                    "failing" if failed / total > 0.3
                    else "degraded" if failed / total > 0.1
                    else "healthy"
                ),
            )
            _write_json_atomic(self.METRICS_PATH, metrics)


# --- Code handoffs -----------------------------------------------------------------------

CODE_SUBAGENT_IDS = {"code-builder", "tester", "code-troubleshooter"}
TASK_TYPE_BY_AGENT = {
    "code-builder": "code_build",
    "tester": "code_test",
    "code-troubleshooter": "code_troubleshooting",
}


class CodeHandoffNormalizer:
    """Normalization and evidence helpers for Code Development handoffs.

    The local models used by the code squad do not always follow the handoff
    contract exactly. These helpers keep the stored audit payload intact while
    giving orchestration a predictable, evidence-aware view of each handoff.
    """

    REQUIRED_FIELDS = {
        "code_build": ("summary", "files_changed", "checks_run"),
        "code_test": ("summary", "checks_run", "observed_output"),
        "code_troubleshooting": (
            "observed_problem",
            "evidence_inspected",
            "root_cause",
            "files_changed",
            "checks_run",
        ),
    }
    ALIASES = {
        "files_changed": ("changed_files", "files_modified", "files"),
        "checks_run": ("tests_run", "checks", "tests"),
        "observed_output": ("output", "stdout", "result"),
        "evidence_inspected": ("evidence", "inspected"),
        "root_cause": ("cause",),
        "remaining_issues": ("issues",),
        "remaining_questions": ("questions",),
        "error": ("failure", "error_message"),
    }
    FAILURE_TEXT_FIELDS = ("error", "stderr", "traceback")
    FAILURE_LIST_FIELDS = ("diagnostics",)

    @staticmethod
    def _non_empty(value: Any) -> bool:
        if value is None:
            return False
        if isinstance(value, str):
            return bool(value.strip())
        if isinstance(value, (list, tuple, dict, set)):
            return bool(value)
        return True

    def normalize_payload(self, payload: Any) -> dict[str, Any]:
        """Return a structured payload without discarding prose responses."""
        if isinstance(payload, dict):
            normalized = dict(payload)
        elif isinstance(payload, list):
            normalized = {"items": payload}
        elif isinstance(payload, str):
            text = payload.strip()
            if not text:
                normalized = {}
            elif text.startswith(("{", "[")):
                try:
                    decoded = json.loads(text)
                except (TypeError, ValueError):
                    normalized = {"summary": text, "raw_payload": text}
                else:
                    normalized = (
                        dict(decoded) if isinstance(decoded, dict)
                        else {"items": decoded} if isinstance(decoded, list)
                        else {"summary": str(decoded)}
                    )
            else:
                normalized = {"summary": text, "raw_payload": text}
        elif payload is None:
            normalized = {}
        else:
            normalized = {"summary": str(payload)}

        for target, aliases in self.ALIASES.items():
            if self._non_empty(normalized.get(target)):
                continue
            for alias in aliases:
                if self._non_empty(normalized.get(alias)):
                    normalized[target] = normalized[alias]
                    break

        if not self._non_empty(normalized.get("summary")):
            for candidate in ("message", "reason", "root_cause", "observed_problem"):
                if self._non_empty(normalized.get(candidate)):
                    normalized["summary"] = str(normalized[candidate])
                    break
        return normalized

    @staticmethod
    def execution_status(execution: dict[str, Any] | None) -> str:
        return str((execution or {}).get("status") or "").upper()

    def execution_failed(self, execution: dict[str, Any] | None) -> bool:
        if not execution:
            return False
        if self.execution_status(execution) == "ERROR":
            return True
        if execution.get("timed_out") or execution.get("stuck"):
            return True
        return_code = execution.get("return_code")
        return return_code is not None and return_code != 0

    def has_failure_evidence(
        self, handoff: dict[str, Any] | None, execution: dict[str, Any] | None = None
    ) -> bool:
        """Return True only for concrete failures, not speculative prose."""
        if self.execution_failed(execution):
            return True
        payload = self.normalize_payload((handoff or {}).get("payload"))
        if any(self._non_empty(payload.get(key)) for key in self.FAILURE_TEXT_FIELDS + self.FAILURE_LIST_FIELDS):
            return True
        if payload.get("timed_out") or payload.get("stuck"):
            return True
        return_code = payload.get("return_code")
        if return_code is not None and return_code != 0:
            return True
        status = str((handoff or {}).get("status") or "").lower()
        if status == "error" and self._non_empty(payload.get("observed_output")):
            return True
        return status == "error" and payload.get("handoff_source") == "orchestrator_fallback"

    def effective_status(
        self, handoff: dict[str, Any] | None, execution: dict[str, Any] | None = None
    ) -> str:
        """Return the status orchestration should use for routing decisions."""
        entry = handoff or {}
        status = str(entry.get("status") or "error")
        if (
            entry.get("subagent_id") == "tester"
            and status == "error"
            and not self.has_failure_evidence(entry, execution)
        ):
            return "nothing_found"
        return status

    def normalize_handoff(
        self, handoff: dict[str, Any] | None, execution: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Return a copy with normalized payload, validation, and effective status."""
        entry = dict(handoff or {})
        payload = self.normalize_payload(entry.get("payload"))
        task_type = str(entry.get("task_type") or "")
        entry["payload"] = payload
        entry["missing_fields"] = [
            name
            for name in self.REQUIRED_FIELDS.get(task_type, ())
            if not self._non_empty(payload.get(name))
        ]
        entry["has_failure_evidence"] = self.has_failure_evidence(entry, execution)
        entry["effective_status"] = self.effective_status(entry, execution)
        return entry

    def normalize_handoffs(
        self, handoffs: list[dict[str, Any]], execution: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        return [self.normalize_handoff(handoff, execution) for handoff in handoffs or []]

    @staticmethod
    def _tail(value: Any, limit: int) -> tuple[str, bool]:
        text = str(value or "")
        if len(text) <= limit:
            return text, False
        return text[-limit:], True

    def execution_evidence(
        self,
        execution: dict[str, Any] | None,
        text_limit: int = 8_000,
        diagnostic_limit: int = 20,
    ) -> dict[str, Any]:
        """Return a bounded, prompt-safe view of the latest execution result."""
        if not execution:
            return {}
        evidence: dict[str, Any] = {}
        for key in ("run_id", "status", "return_code", "timed_out", "duration_seconds", "source_matches_editor"):
            if key in execution:
                evidence[key] = execution[key]
        for key in ("stdout", "stderr", "error"):
            text, truncated = self._tail(execution.get(key), text_limit)
            if text:
                evidence[key] = text
                if truncated:
                    evidence[f"{key}_truncated"] = True
        diagnostics = execution.get("diagnostics")
        if isinstance(diagnostics, list) and diagnostics:
            evidence["diagnostics"] = diagnostics[:diagnostic_limit]
            if len(diagnostics) > diagnostic_limit:
                evidence["diagnostics_truncated"] = True
        if execution.get("stuck"):
            evidence["stuck"] = execution["stuck"]
        return evidence


# --- Sub-agent runner ------------------------------------------------------------------

# What every tool returned in each squad run (a few recent runs), with the tool's name: the evidence
# the Novous steps (novous_steps/) build references from and check them against, since a member's
# reply can misquote what its tool said.
TOOL_EVIDENCE: "OrderedDict[str, list[novous_steps.ToolResult]]" = OrderedDict()
TOOL_EVIDENCE_RUNS = 20
_tool_evidence_lock = threading.Lock()


def record_tool_evidence(trace_id: str | None, results: list) -> None:
    """Keep a run's tool results: (tool name, content) pairs, or plain texts (no tool name)."""
    if not trace_id:
        return
    with _tool_evidence_lock:
        found = TOOL_EVIDENCE.setdefault(trace_id, [])
        for item in results:
            tool, content = item if isinstance(item, (tuple, list)) else ("", item)
            if str(content or "").strip():
                found.append(novous_steps.ToolResult(str(tool or ""), str(content)))
        TOOL_EVIDENCE.move_to_end(trace_id)
        while len(TOOL_EVIDENCE) > TOOL_EVIDENCE_RUNS:
            TOOL_EVIDENCE.popitem(last=False)


NOT_EVIDENCE_TOOLS = frozenset({"ask_micro_agent"})


def record_live_tool_result(trace_id: str, agent: str, tool: str, args: Any, content: str) -> None:
    """Agent.act's hook: keep each tool result as it happens, with its arguments and the agent."""
    if not trace_id or not str(content or "").strip() or tool in NOT_EVIDENCE_TOOLS:
        return
    try:
        args_text = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        args_text = str(args)
    with _tool_evidence_lock:
        TOOL_EVIDENCE.setdefault(trace_id, []).append(
            novous_steps.ToolResult(str(tool or ""), str(content), args_text, str(agent or "")))
        TOOL_EVIDENCE.move_to_end(trace_id)
        while len(TOOL_EVIDENCE) > TOOL_EVIDENCE_RUNS:
            TOOL_EVIDENCE.popitem(last=False)


TOOL_RESULT_HOOKS.append(record_live_tool_result)


def tool_results(trace_id: str) -> tuple[novous_steps.ToolResult, ...]:
    with _tool_evidence_lock:
        return tuple(TOOL_EVIDENCE.get(trace_id, []))


def tool_evidence(trace_id: str) -> str:
    """The tools' raw text in a run, without squad notepad reads (models wrote those)."""
    return "\n".join(result.content for result in tool_results(trace_id) if "scratchpad" not in result.tool)


class StepsHost:
    """Novous's side of the novous_steps component: it gives the component a model call (ask), a
    tool call (call_tool) and each tool's docstring and signature. The component never imports Novous."""

    DEFAULT_MODEL = "qwen2.5-coder:14b"
    NUM_CTX = 4096
    TIMEOUT_S = 120

    @staticmethod
    def tool_function(name: str) -> Callable | None:
        found = tool_catalog.get_tools([name]) if name else []
        return found[0] if found else None

    def spec(self, name: str) -> "novous_steps.ToolSpec | None":
        import inspect

        func = self.tool_function(name)
        if func is None:
            return None
        params = [(param, info.default is inspect.Parameter.empty)
                  for param, info in inspect.signature(func).parameters.items()]
        return novous_steps.tool_spec(name, inspect.getdoc(func) or "", params)

    def ask_with(self, model: str) -> Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]]:
        def ask(messages: list[dict[str, str]], schema: dict[str, Any]) -> dict[str, Any]:
            result = serialized_ollama_chat(model=model, messages=messages, format=schema, timeout=self.TIMEOUT_S,
                                            options={"num_ctx": self.NUM_CTX, "temperature": 0})
            text = str(context_window.read_field(context_window.read_field(result, "message"), "content") or "")
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(str(exc)) from exc
            if not isinstance(data, dict):
                raise ValueError("the reply is not a JSON object")
            return data
        return ask

    def call_tool(self, name: str, args: dict[str, Any]) -> str:
        func = self.tool_function(name)
        if func is None:
            raise RuntimeError(f"Tool '{name}' is not registered.")
        return str(func(**args))

    def spec_detail(self, name: str) -> dict[str, Any]:
        """A tool's real docstring and signature next to what the component read from them."""
        import inspect
        from dataclasses import asdict

        func = self.tool_function(name)
        spec = self.spec(name)
        if func is None or spec is None:
            raise ValueError(f"Unknown tool: {name}.")
        return {"name": name, "signature": f"{name}{inspect.signature(func)}", "docstring": inspect.getdoc(func) or "",
                "summary": spec.summary, "params": spec.params,
                "returns": {key: asdict(field) for key, field in spec.returns.items()} if spec.returns else None}

    def micro_tool_check(self, task: str, tools: list[str], model: str | None = None,
                         expect: dict[str, Any] | None = None) -> dict[str, Any]:
        """One micro agent run through the bridge: its verdict, answer, tool call, step-by-step trace,
        and (with ``expect``, a test condition) how the run compares with what was expected."""
        from dataclasses import asdict

        specs = {name: self.spec(name) for name in dict.fromkeys(tools)}
        missing = [name for name, spec in specs.items() if spec is None]
        if missing:
            raise ValueError(f"Unknown tool{'s' if len(missing) != 1 else ''}: {', '.join(missing)}.")
        model = (model or "").strip() or self.DEFAULT_MODEL
        started = time.perf_counter()
        run = novous_steps.run_micro_tool(task, specs, self.ask_with(model), self.call_tool)
        result = {"task": task, "tools": list(specs), "model": model, "policy": dict(novous_steps.POLICY),
                  "status": run.verdict.status, "problems": run.verdict.problems, "attempts": run.verdict.attempts,
                  "answer": run.answer, "quotes": run.quotes, "call": asdict(run.call) if run.call else None,
                  "trace": run.trace, "seconds": round(time.perf_counter() - started, 1), "expect": expect or None,
                  "expectation": None}
        if expect:
            verdict = novous_steps.check_expectations(expect, run.verdict.status, run.call.tool if run.call else "",
                                                      run.call.args if run.call else None, run.answer)
            result["expectation"] = {"status": verdict.status, "problems": verdict.problems}
        return result

    # --- Test conditions: saved tasks with their expected input and output, one file per tool ---
    TESTS_DIR = Path(__file__).resolve().parent.parent / "library" / "micro_tests"
    TOOL_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,79}$")

    def _tests_path(self, tool: str) -> Path:
        if not self.TOOL_NAME_RE.match(str(tool or "")):
            raise ValueError("A tool name has letters, digits and underscores only.")
        return self.TESTS_DIR / f"{tool}.json"

    def test_conditions(self, tool: str) -> list[dict[str, Any]]:
        path = self._tests_path(tool)
        if not path.is_file():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return data.get("cases", []) if isinstance(data, dict) else []

    def save_test_conditions(self, tool: str, cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
        path = self._tests_path(tool)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"tool": tool, "cases": cases}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return cases


steps_host = StepsHost()


class MicroAgentsHost:
    """Novous's side of the micro_agents component: model calls, tools and tool specs (through
    steps_host), and where definitions live: library/micro_agents/ (shared) and
    library/squads/<id>/micro/ (one squad's own, which win over shared ones with the same id)."""

    LIBRARY = Path(__file__).resolve().parent.parent / "library" / "micro_agents"
    SQUADS = Path(__file__).resolve().parent.parent / "library" / "squads"
    SQUAD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

    @property
    def default_model(self) -> str:
        return StepsHost.DEFAULT_MODEL

    def ask_for(self, model: str):
        return steps_host.ask_with(model)

    def call_tool(self, name: str, args: dict[str, Any]) -> str:
        if name in micro_agents.MICRO_TOOLS:  # outside a run (a test): no evidence yet
            return micro_agents.call_micro_tool(name, args, self.context([], []))
        return steps_host.call_tool(name, args)

    def context(self, turn: list, run: list) -> Any:
        """What a micro tool may look at: this turn's and the run's tool results, specs, tool names."""
        return micro_agents.ToolContext(turn=list(turn), run=list(run), tool_spec=steps_host.spec,
                                        known_tools=self.known_tools())

    def tool_spec(self, name: str):
        return micro_agents.micro_tool_spec(name) if name in micro_agents.MICRO_TOOLS else steps_host.spec(name)

    def tool_exists(self, name: str) -> bool:
        return name in micro_agents.MICRO_TOOLS or steps_host.tool_function(name) is not None

    # --- Skills (a worker's or a tester's commands, through skills_host) ---

    @staticmethod
    def skill_check(skills: list[str], commands: list[str]) -> list[str]:
        return skills_host.micro_skill_problems(skills, commands)

    @staticmethod
    def skill_prompt(skills: list[str], commands: list[str]) -> str:
        return skills_host.micro_skill_prompt(skills, commands)

    @staticmethod
    def run_skill(micro_id: str, skills: list[str], commands: list[str], script: str, command: str, args: Any) -> str:
        """Outside a run (the Test panel): the folders are asked for once, as for an agent in a chat."""
        return skills_host.run_for_micro("", micro_id, skills, commands, script, command, args)

    def for_run(self, trace_id: str, agent: str, turn: list) -> "_RunMicroHost":
        """A host bound to one sub-agent's turn: its micro tools see that turn and the whole run."""
        return _RunMicroHost(self, trace_id, agent, list(turn))

    def for_micro(self, definition: micro_agents.MicroAgentDef) -> "_FlatMicroHost":
        return _FlatMicroHost(self, definition, "", [])

    @staticmethod
    def known_tools() -> list[str]:
        return [tool["name"] for tool in tool_catalog.list_tools()]

    def root(self, squad_id: str | None = None) -> Path:
        if not squad_id:
            return self.LIBRARY
        if not self.SQUAD_ID_RE.match(squad_id):
            raise ValueError("Unknown squad id.")
        return self.SQUADS / squad_id / "micro"

    def roots(self, squad_id: str | None = None) -> list[Path]:
        return [self.LIBRARY] + ([self.root(squad_id)] if squad_id else [])

    def definitions(self, squad_id: str | None = None) -> dict[str, Any]:
        return micro_agents.load(self.roots(squad_id), self.tool_exists, self.skill_check)

    def detail(self, defn: Any) -> dict[str, Any]:
        path = Path(defn.path) if defn.path else None
        return {"id": defn.id, "name": defn.name, "role": defn.role, "focus": defn.focus,
                "model": defn.model or self.default_model, "tools": defn.tools, "input": defn.input,
                "max_items": defn.max_items, "policy": {**novous_steps.POLICY, **defn.policy},
                "always_run": list(defn.always_run), "fail_when": list(defn.fail_when), "quotes_from": defn.quotes_from,
                "skills": list(defn.skills), "commands": list(defn.commands),
                "scope": "library" if path and path.parent == self.LIBRARY else "squad",
                "yaml": path.read_text(encoding="utf-8") if path and path.is_file() else micro_agents.to_yaml(defn)}

    def list(self, squad_id: str | None = None) -> list[dict[str, Any]]:
        return [self.detail(defn) for defn in self.definitions(squad_id).values()]

    def prompt_of(self, defn: Any) -> str:
        """The prompt the micro agent's model gets. A worker gets only its command prompt (with the exact
        run_skill calls); a tester gets that first, then its checker prompt to judge the commands' output."""
        prompt = micro_agents.build_prompt(defn, {tool: self.tool_spec(tool) for tool in defn.tools})
        if not getattr(defn, "commands", None):
            return prompt
        commands = micro_agents.command_prompt(defn, self.skill_prompt(defn.skills, defn.commands))
        if defn.role == "worker":
            return commands
        return f"{commands}\n\n--- When every command passed, it judges their output with this prompt ---\n\n{prompt}"

    def validate(self, text: str) -> dict[str, Any]:
        result = micro_agents.validate_text(text, self.tool_exists, self.skill_check)
        defn = result.pop("definition")
        result["prompt"] = self.prompt_of(defn) if defn else ""
        result["tools"] = [{"name": tool, "micro": tool in micro_agents.MICRO_TOOLS,
                            "category": micro_agents.MICRO_TOOLS[tool].category if tool in micro_agents.MICRO_TOOLS else "",
                            "always_run": tool in defn.always_run} for tool in defn.tools] if defn else []
        return result

    def save(self, micro_id: str, text: str, squad_id: str | None = None) -> dict[str, Any]:
        result = micro_agents.validate_text(text, self.tool_exists, self.skill_check)
        if result["ok"] and result["definition"].id != micro_id:
            raise ValueError(f"The YAML's id is '{result['definition'].id}', not '{micro_id}'.")
        defn, warnings = micro_agents.save_text(text, self.root(squad_id), self.tool_exists, self.skill_check)
        return {**self.detail(defn), "warnings": warnings}

    def delete(self, micro_id: str, squad_id: str | None = None) -> bool:
        return micro_agents.delete(micro_id, self.root(squad_id))

    def usage(self) -> dict[str, list[dict[str, Any]]]:
        """Where each micro agent is attached: {micro id: [{squad, squad_name, target, pair}]}, from
        every library/squads/<id>/squad.json's pipeline.micro."""
        found: dict[str, list[dict[str, Any]]] = {}
        if not self.SQUADS.is_dir():
            return found
        for path in sorted(self.SQUADS.glob("*/squad.json")):
            try:
                squad = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            micro = (squad.get("pipeline") or {}).get("micro") or {}
            if not isinstance(micro, dict):
                continue
            for target, entries in micro.items():
                for entry in entries if isinstance(entries, list) else []:
                    pair = isinstance(entry, list)
                    for micro_id in (entry if pair else [entry]):
                        found.setdefault(str(micro_id), []).append({
                            "squad": path.parent.name, "squad_name": squad.get("name") or path.parent.name,
                            "target": target, "pair": pair})
        return found

    def inventory(self) -> dict[str, Any]:
        """The Inventory's Micro agents section: every definition (with its tools and where it is
        attached) and every micro tool (its docstring, what Python reads from it, who uses it)."""
        import inspect
        from dataclasses import asdict

        usage = self.usage()
        defs = self.definitions(None)
        agents = [{**self.detail(defn), "used_in": usage.get(defn.id, []),
                   "micro_tools": [tool for tool in defn.tools if tool in micro_agents.MICRO_TOOLS]}
                  for defn in defs.values()]
        tools = []
        for name, tool in micro_agents.MICRO_TOOLS.items():
            spec = micro_agents.micro_tool_spec(name)
            tools.append({
                "name": name, "category": tool.category, "summary": spec.summary,
                "docstring": inspect.getdoc(tool.function) or "", "signature": micro_agents.micro_tool_signature(name),
                "params": spec.params, "can_auto_run": tool.can_auto_run,
                "returns": {key: asdict(field) for key, field in spec.returns.items()} if spec.returns else None,
                "used_by": [defn.id for defn in defs.values() if name in defn.tools],
                "always_run_by": [defn.id for defn in defs.values() if name in defn.always_run],
            })
        return {"micro_agents": agents, "micro_tools": tools, "categories": list(micro_agents.MICRO_TOOL_CATEGORIES)}

    @staticmethod
    def tool_code(name: str) -> dict[str, Any]:
        """For "View Python code": a micro tool's own function first, then its whole category module."""
        tool = micro_agents.MICRO_TOOLS.get(name)
        if tool is None:
            raise ValueError(f"Unknown micro tool: {name}.")
        return {"name": name, "category": tool.category, "files": micro_agents.micro_tool_source(name),
                "note": "A self-contained micro tool: standard library and novous_steps only. Novous gives it the run's "
                        "evidence (ctx); the model passes only the other arguments."}

    def test(self, work: str = "", task: str = "", micro_id: str | None = None, text: str | None = None,
             squad_id: str | None = None) -> dict[str, Any]:
        """Run one micro agent (saved, or unsaved YAML) on a pasted result or task, with its trace."""
        from dataclasses import asdict

        if text:
            result = micro_agents.validate_text(text, self.tool_exists, self.skill_check)
            if not result["ok"]:
                raise ValueError("\n".join(result["problems"]))
            defn = result["definition"]
        else:
            defn = self.definitions(squad_id).get(str(micro_id or ""))
            if defn is None:
                raise ValueError(f"Unknown micro agent: {micro_id}.")
        items = micro_agents.items_for(defn, work, task, [], self.known_tools())
        if not items:
            raise ValueError(f"Nothing to check: its input is '{defn.input}' and the pasted text has none.")
        result = micro_agents.run_micro(defn, items, self, task)
        return {**asdict(result), "definition": self.detail(defn), "prompt": self.prompt_of(defn)}


def tools_text(item: dict[str, Any]) -> list[str]:
    """'audit_tool_calls (Python)', 'factual_lookup (model, failed)': the tools one micro agent item used."""
    return [f"{use['tool']} ({'Python' if use['by'] == 'python' else 'model'}{'' if use.get('ok', True) else ', failed'})"
            for use in item.get("tools_used") or []]


class _RunMicroHost:
    """MicroAgentsHost for one run and one sub-agent's turn (passed to the micro agents, so the
    parallel threads need no context variables)."""

    def __init__(self, base: MicroAgentsHost, trace_id: str, agent: str, turn: list):
        self.base, self.trace_id, self.agent, self.turn = base, trace_id, agent, turn

    @property
    def default_model(self) -> str:
        return self.base.default_model

    def ask_for(self, model: str):
        return self.base.ask_for(model)

    def tool_spec(self, name: str):
        return self.base.tool_spec(name)

    def tool_exists(self, name: str) -> bool:
        return self.base.tool_exists(name)

    def call_tool(self, name: str, args: dict[str, Any]) -> str:
        if name in micro_agents.MICRO_TOOLS:
            return micro_agents.call_micro_tool(name, args, self.base.context(self.turn, tool_results(self.trace_id)))
        return self.base.call_tool(name, args)

    def for_micro(self, definition: micro_agents.MicroAgentDef) -> "_FlatMicroHost":
        return _FlatMicroHost(self, definition, self.trace_id, self.turn)

    def skill_prompt(self, skills: list[str], commands: list[str]) -> str:
        return self.base.skill_prompt(skills, commands)

    def run_skill(self, micro_id: str, skills: list[str], commands: list[str], script: str, command: str,
                  args: Any) -> str:
        """In this run's folders; the result joins this turn's tool results, so the micro agents that run
        after it (a tester's audit_tool_calls) see the command too."""
        content = skills_host.run_for_micro(self.trace_id, micro_id, skills, commands, script, command, args)
        try:
            args_text = json.dumps({"script": script, "command": command, "args": args}, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            args_text = str(args)
        self.turn.append(novous_steps.ToolResult("run_skill", content, args_text, f"micro:{micro_id}"))
        return content


class _FlatMicroHost:
    """Bind opt-in flat tools to the actual micro agent, including its command permissions."""

    def __init__(self, base: Any, definition: micro_agents.MicroAgentDef, trace_id: str, turn: list):
        self.base, self.definition, self.trace_id, self.turn = base, definition, trace_id, turn

    def __getattr__(self, name: str) -> Any:
        return getattr(self.base, name)

    def _record(self, name: str, args: dict[str, Any], content: str) -> str:
        agent = f"micro:{self.definition.id}"
        record_live_tool_result(self.trace_id, agent, name, args, content)
        if self.trace_id:
            self.turn.append(novous_steps.ToolResult(name, content, json.dumps(args, ensure_ascii=False), agent))
        return content

    def call_tool(self, name: str, args: dict[str, Any]) -> str:
        if name in ("read_skill_toc", "read_skill_doc", "list_skill_assets", "run_skill_script", "write_python_file"):
            if name not in self.definition.tools:
                return self._record(name, args, json.dumps({"status": "ERROR", "problem": "Tool is not assigned."}))
        if name == "run_skill_script":
            skills, problems = skills_host.micro_skills(self.definition.skills)
            if problems:
                content = json.dumps({"status": "ERROR", "problem": " ".join(problems)})
            else:
                content = skills_host.run_flat(str(args.get("script") or ""), str(args.get("command") or ""),
                                               args.get("args", ""), args.get("timeout_seconds", 0), self.trace_id,
                                               f"micro:{self.definition.id}", skills, self.definition.commands)
            return self._record(name, args, content)
        if name == "write_python_file":
            content = skills_host.write_flat_python(str(args.get("relative_path") or ""), args.get("code", ""),
                                                    args.get("overwrite", False), self.trace_id,
                                                    f"micro:{self.definition.id}")
            return self._record(name, args, content)
        if name in ("read_skill_toc", "read_skill_doc", "list_skill_assets"):
            return self._record(name, args, self.base.call_tool(name, args))
        return self.base.call_tool(name, args)

    def run_skill(self, micro_id: str, skills: list[str], commands: list[str], script: str, command: str,
                  args: Any) -> str:
        if "run_skill_script" not in self.definition.tools:
            return self.base.run_skill(micro_id, skills, commands, script, command, args)
        known, problems = skills_host.micro_skills(skills)
        normal = squad_skills.normalise_script(script)
        selected = next((skill for skill in known if normal.startswith(f"{skill.id}/")), None)
        if problems or selected is None:
            return json.dumps({"status": "ERROR", "problem": " ".join(problems) or "Skill is not assigned."})
        flat_script = f"skills/scripts_skills/{selected.id.replace('/', '-')}/{normal[len(selected.id) + 1:]}"
        return self.call_tool("run_skill_script", {"script": flat_script, "command": command, "args": args})


micro_host = MicroAgentsHost()

# Squad runs whose sub-agents have micro agents: what ask_micro_agent may use, by trace id.
# {trace_id: {"squad_id", "micro": {agent: [ids]}, "asked": {task id: count}, "task": {agent: task id}}}
ACTIVE_MICRO: dict[str, dict[str, Any]] = {}
ASK_MICRO_PER_TASK = 2


@tool_catalog.builtin(provider="micro_agents")
def ask_micro_agent(micro_id: str, draft: str) -> str:
    """Ask one of the micro agents attached to you to check a draft before you reply, after your own tools ran.

    micro_id is the id of one of your micro agents (your prompt's "## Micro Agents" section lists
    them); draft is the text you want checked. It refuses until you have called one of your own
    tools in this task. At most two calls per task. Returns JSON:
    {micro_id, status, findings: [{item, status, reason, quotes}], error?}.
    """
    from dataclasses import asdict  # noqa: F401  (kept local: the tool runs inside an agent turn)

    out: dict[str, Any] = {"micro_id": str(micro_id or ""), "status": "error", "findings": []}
    context = telemetry_bus.current_context()
    trace_id, agent = context if context else ("", "")
    active = ACTIVE_MICRO.get(trace_id)
    if not active:
        out["error"] = "ask_micro_agent works only inside a squad run whose agent has micro agents."
        return json.dumps(out, ensure_ascii=False)
    attached = [m for m in active["micro"].get(agent, []) if isinstance(m, str)]
    if out["micro_id"] not in attached:
        out["error"] = (f"'{micro_id}' is not one of your micro agents; yours are: {', '.join(attached) or 'none'}.")
        return json.dumps(out, ensure_ascii=False)
    task_id = active["task"].get(agent, "")
    started = active["evidence_at"].get(agent, 0)
    turn = [r for r in tool_results(trace_id)[started:] if r.agent in ("", agent)]
    if not any("scratchpad" not in r.tool for r in turn):
        # Nothing to check yet: the draft could only describe work that has not been done. Not counted.
        out["error"] = "You have not called any of your own tools in this task yet. Do the work with them first, then ask."
        return json.dumps(out, ensure_ascii=False)
    asked = active["asked"].get(task_id, 0)
    if asked >= ASK_MICRO_PER_TASK:
        out["error"] = f"You already asked {asked} times in this task; reply with your result now."
        return json.dumps(out, ensure_ascii=False)
    active["asked"][task_id] = asked + 1
    defn = micro_host.definitions(active["squad_id"] or None).get(out["micro_id"])
    if defn is None:
        out["error"] = f"There is no micro agent definition '{micro_id}'."
        return json.dumps(out, ensure_ascii=False)
    if defn.commands:
        out["error"] = (f"'{micro_id}' runs skill commands by itself after your turn; it does not check drafts. "
                        "Reply with your result.")
        return json.dumps(out, ensure_ascii=False)
    items = micro_agents.items_for(defn, str(draft or ""), "", [(r.tool, r.content) for r in turn], micro_host.known_tools())
    if not items:
        out["error"] = f"Nothing in the draft for it to check (it checks: {defn.input})."
        return json.dumps(out, ensure_ascii=False)
    result = micro_agents.run_micro(defn, items, micro_host.for_run(trace_id, agent, turn))
    out.update(status=result.status, findings=[
        {"item": item["label"], "status": item["status"], "reason": item.get("reason") or "; ".join(item.get("problems") or []),
         "quotes": item.get("quotes") or []} for item in result.items])
    squad_scratchpad.post(trace_id, defn.id, "check", f"{task_id} {agent} asked {defn.name}: {result.status} ({result.seconds}s)",
                          "\n".join(f"{f['item']}: {f['status']} — {f['reason']}" for f in out["findings"]) or "(no findings)")
    out["tools_used"] = sorted({use for item in result.items for use in tools_text(item)})
    return json.dumps(out, ensure_ascii=False)


# --- Squad skills (squad_skills component): fixed scripts an agent runs with run_skill ----------------

SQUAD_SKILLS_ROOT = COMPONENT_ROOT.parent / "library" / "skills-for-agents"
FLAT_SKILLS_ROOT = COMPONENT_ROOT.parent / "skills"
# The output folder and assets path each squad (or chat agent) used last, offered again next run (private data).
SKILL_PATHS_FILE = COMPONENT_ROOT / "data" / "skill_paths.json"
PICK_FOLDER_TIMEOUT_S = 300
MAX_ASSETS_LISTED = 40
# The final answer of a run whose agents have skills when the user gave no folders; the reason follows.
RUN_STOPPED_NO_FOLDERS = "The run was stopped before any agent worked: its agents run skills, and"


class MemberMisreportedSkill(RuntimeError):
    """A Lead squad member with skills quoted a RESULT line that none of its skill commands printed in the
    task; the reply is discarded and the task fails with the lines that were really printed."""


class SkillsHost:
    """What Novous gives the squad_skills component: where the skills are, each run's folders (the output
    folder and the assets path the user gives in two windows when a run starts), and CodeBuilder to run a
    command in its own process."""

    root = SQUAD_SKILLS_ROOT
    flat_root = FLAT_SKILLS_ROOT
    paths_file = SKILL_PATHS_FILE

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # The run folders skill commands work from: by trace id (a run) or "agent:<id>" (an agent in a chat).
        self._folders: dict[str, squad_skills.Folders] = {}
        # Lead runs whose project folder an agent chooses with choose_project_folder, by trace id:
        # {"key": the squad's last-paths key, "label", "given": the run's parameters, "by": [agent ids]}.
        self._deferred: dict[str, dict[str, Any]] = {}
        # Each Lead run's parameters (scripted answers to the windows: output_folder, assets_folder, choices),
        # and the runs (or chat agents) whose content folder was asked for with choose_assets_folder.
        self._parameters: dict[str, dict[str, Any]] = {}
        self._assets_asked: set[str] = set()

    # --- The library ------------------------------------------------------------------------------

    def library(self) -> list[squad_skills.Kind]:
        return squad_skills.scan(self.root)

    def find(self, ids: Any, agent_kind: str = "") -> tuple[list[squad_skills.Skill], list[str], list[str]]:
        """(usable skills, unknown ids, ids in a kind folder this kind of agent may not use)."""
        return squad_skills.find(self.root, squad_skills.skill_ids(ids), agent_kind)

    def skill(self, skill_id: str) -> squad_skills.Skill | None:
        return squad_skills.all_skills(self.root).get(str(skill_id or "").strip("/"))

    # --- Agents -----------------------------------------------------------------------------------

    @staticmethod
    def agent_kind(meta: dict[str, Any]) -> str:
        """"subagent" for a YAML sub-agent, "agent" for a Markdown agent (their skill folders differ)."""
        return "subagent" if str((meta or {}).get("type") or "") == "subagent" else "agent"

    def apply_to_profile(self, profile: AgentProfile, meta: dict[str, Any]) -> None:
        """An agent file's skills: the run_skill tool (kept under the model's tool cap) and the
        "## Skills" section with the exact call of every command. Safe to apply twice."""
        ids = squad_skills.skill_ids(meta.get("skills") if isinstance(meta, dict) else None)
        if not ids:
            return
        skills, unknown, refused = self.find(ids, self.agent_kind(meta))
        profile.extras["skills"] = [skill.id for skill in skills]
        if unknown:
            profile.extras["skills_unknown"] = unknown
        if refused:
            profile.extras["skills_refused"] = refused
        section = squad_skills.prompt_section(skills)
        if not section or profile.mode != "agent":
            return
        if "run_skill" not in profile.tools:
            profile.tools = [*profile.tools, "run_skill"]
        pinned = [str(tool) for tool in profile.extras.get("pinned_tools") or []]
        if "run_skill" not in pinned:
            profile.extras["pinned_tools"] = [*pinned, "run_skill"]
        if "\n## Skills\n" not in f"\n{profile.system_prompt}":
            # An agent with no tools of its own was told it has none; it has run_skill now.
            parts = [part for part in profile.system_prompt.split("\n\n") if not part.startswith("NO TOOLS:")]
            profile.system_prompt = "\n\n".join([*parts, section]).strip()

    # --- Folders ----------------------------------------------------------------------------------

    @staticmethod
    def squad_key(squad_id: str) -> str:
        """The key a squad's last-used paths are kept under ("agent:<id>" is a chat agent's)."""
        return f"squad:{squad_id}"

    def last_paths(self, key: str) -> dict[str, str]:
        """{"output", "assets"} the squad (or "agent:<id>") used last; empty strings when never asked."""
        try:
            data = json.loads(self.paths_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        entry = data.get(key) if isinstance(data, dict) else None
        entry = entry if isinstance(entry, dict) else {}
        return {"output": str(entry.get("output") or ""), "assets": str(entry.get("assets") or "")}

    def remember(self, key: str, output: str, assets: str) -> None:
        if not key:
            return
        with self._lock:
            try:
                data = json.loads(self.paths_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            data = data if isinstance(data, dict) else {}
            data[key] = {"output": output, "assets": assets, "at": _now()}
            try:
                _write_json_atomic(self.paths_file, data)
            except OSError:
                pass  # only a convenience: the next run simply asks without a suggestion

    @staticmethod
    def asset_files(folder: str) -> list[dict[str, Any]]:
        """The files of an assets folder, as the skills will get them in input/ (tool folders left out)."""
        root = Path(folder) if folder else None
        if root is None or not root.is_dir():
            return []
        skip = {".git", "__pycache__", ".venv", "venv", "env", "node_modules"}
        files = []
        for path in sorted(root.rglob("*")):
            if len(files) > 2000:
                break
            rel = path.relative_to(root)
            if path.is_file() and not path.is_symlink() and not skip.intersection(rel.parts):
                files.append({"path": rel.as_posix(), "bytes": path.stat().st_size})
        return files

    def start_run(self, key: str, folders: squad_skills.Folders) -> None:
        with self._lock:
            self._folders[key] = folders

    def end_run(self, key: str) -> None:
        with self._lock:
            self._folders.pop(key, None)
            self._deferred.pop(key, None)
            self._parameters.pop(key, None)
            self._assets_asked.discard(key)

    def set_parameters(self, trace_id: str, parameters: dict[str, Any] | None) -> None:
        """A Lead run's parameters, for the windows its members open (a scripted run answers them there)."""
        with self._lock:
            self._parameters[trace_id] = dict(parameters or {})

    def _turn(self) -> dict[str, Any]:
        """Who is asking, in which run: trace id, agent, the run-folders key, the squad's last-paths key, the
        label the windows use, and the run's parameters."""
        context = telemetry_bus.current_context()
        trace_id, agent = context if context else ("", "")
        agent = agent or current_agent_id() or ""
        waiting = self.deferred(trace_id) if trace_id else None
        with self._lock:
            given = dict(self._parameters.get(trace_id) or {}) if trace_id else {}
        if waiting:
            given = {**given, **waiting["given"]}
        squad = (squad_scratchpad.get(trace_id) or {}) if trace_id else {}
        squad_id = str(squad.get("squad_id") or "")
        paths_key = waiting["key"] if waiting else (SkillsHost.squad_key(squad_id) if squad_id else f"agent:{agent}")
        label = waiting["label"] if waiting else (f"the squad {squad_id}" if squad_id else (agent or "this agent"))
        return {"trace_id": trace_id, "agent": agent, "key": trace_id or f"agent:{agent}", "waiting": waiting,
                "paths_key": paths_key, "label": label, "given": given}

    def defer_folders(self, trace_id: str, key: str, label: str, given: dict[str, Any] | None,
                      by: list[str]) -> None:
        """A Lead run whose project folder is chosen by one of its agents (with choose_project_folder),
        not in the windows at the start of the run."""
        with self._lock:
            self._deferred[trace_id] = {"key": key, "label": label, "given": dict(given or {}), "by": list(by)}

    def deferred(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._deferred.get(trace_id)

    def folders_for(self, key: str) -> squad_skills.Folders | None:
        with self._lock:
            return self._folders.get(key)

    @staticmethod
    def _window(args: list[str], what: str) -> tuple[str, str]:
        """Run a window script in its own process (never in a server thread): (stdout, problem)."""
        import subprocess
        import sys

        try:
            done = subprocess.run([sys.executable, *args], capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=PICK_FOLDER_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            return "", f"No {what} was given within {PICK_FOLDER_TIMEOUT_S // 60} minutes."
        except OSError as exc:
            return "", f"The {what} window could not start: {exc}"
        return done.stdout, ""

    @staticmethod
    def pick_folder(title: str, initial: str = "") -> tuple[str | None, str]:
        """The output-folder window: (folder or None, why none). The user has PICK_FOLDER_TIMEOUT_S to answer."""
        stdout, problem = SkillsHost._window(squad_skills.pick_folder_args(title, initial), "output folder")
        return (None, problem) if problem else squad_skills.read_picked(stdout)

    @staticmethod
    def ask_assets(title: str, initial: str = "") -> tuple[bool, str, str]:
        """The assets window, where the user types (or browses to) the folder of assets the agents can use:
        (answered, path or "" for no assets, message)."""
        stdout, problem = SkillsHost._window(squad_skills.ask_path_args(
            title, "Folder with the assets the agents can use to build with. It is copied into each skill's "
                   "input/ folder before every command. Leave it empty, or choose No assets, to run without.",
            initial), "assets path")
        return (False, "", problem) if problem else squad_skills.read_path(stdout)

    @staticmethod
    def confirm_destination(title: str, initial: str = "") -> tuple[str | None, str]:
        """The project folder window: the user types (or browses to) a folder, Check runs check_destination in
        the window, and "Create here" / "Use this folder" confirms it. The window makes nothing.
        (folder or None, why none)."""
        stdout, problem = SkillsHost._window(squad_skills.choose_destination_args(
            title, "The folder for this project. Choose Check: Novous tests the path, the drive, that it can write "
                   "there and the free space, and says what the folder holds. A new folder is made only when you "
                   "choose Create here.", initial, [str(COMPONENT_ROOT.parent)]), "project folder")
        return (None, problem) if problem else squad_skills.read_destination(stdout)

    @staticmethod
    def ask_folder(title: str, prompt: str, initial: str = "", none_label: str = "") -> tuple[bool, str, str]:
        """A folder-path window for a member's question: (answered, path or "" for none, message)."""
        stdout, problem = SkillsHost._window(squad_skills.ask_path_args(title, prompt, initial, none_label), "folder")
        return (False, "", problem) if problem else squad_skills.read_path(stdout)

    @staticmethod
    def ask_choice(title: str, question: str, options: list[str], initial: str = "") -> tuple[str | None, str]:
        """The question window, one radio button per option: (answer or None, why none)."""
        stdout, problem = SkillsHost._window(squad_skills.ask_choice_args(title, question, options, initial),
                                             "question")
        return (None, problem) if problem else squad_skills.read_choice(stdout)

    def choose_folders(self, key: str, label: str, given: dict[str, Any] | None = None
                       ) -> tuple[squad_skills.Folders | None, str]:
        """The run's folders: the output folder (window, or "output_folder" given with the run), then the
        assets path (window prefilled with the last one used, or "assets_folder" given with the run; empty
        means none). Remembered for next time. (None, why) when the user gave no answer."""
        given = given or {}
        last = self.last_paths(key)
        output = str(given.get("output_folder") or "").strip()
        if output:
            if not Path(output).is_absolute():
                return None, f"The output_folder given with the run must be a full path, not {output!r}."
        else:
            start = str(Path(last["output"]).parent) if last["output"] else ""
            picked, message = self.pick_folder(f"Where should {label} save this run's output?", start)
            if not picked:
                return None, message or "No output folder was chosen."
            output = picked
        if "assets_folder" in given:
            assets = str(given.get("assets_folder") or "").strip()
            if assets and not (Path(assets).is_absolute() and Path(assets).is_dir()):
                return None, f"The assets_folder given with the run must be an existing folder (full path), not {assets!r}."
        else:
            answered, assets, message = self.ask_assets(f"Assets for {label}", last["assets"])
            if not answered:
                return None, (message or "The assets window was closed without an answer.") + \
                    " Choose No assets to run without them."
        self.remember(key, output, assets)
        return squad_skills.Folders(output, assets), ""

    def _folders_for_call(self, trace_id: str, agent: str) -> tuple[squad_skills.Folders | None, str]:
        """The run's folders; outside a Lead run that chose them at its start (a chat, another kind of run)
        the user is asked once, and the choice is kept for that run or agent."""
        key = trace_id or f"agent:{agent}"
        folders = self.folders_for(key)
        if folders is not None:
            return folders, ""
        waiting = self.deferred(trace_id) if trace_id else None
        if waiting is not None:
            return None, (f"No project folder has been chosen in this run yet: {' or '.join(waiting['by'])} "
                          "chooses it with choose_project_folder before any skill command runs.")
        folders, message = self.choose_folders(f"agent:{agent}", agent or "this agent")
        if folders is None:
            return None, message
        self.start_run(key, folders)
        return folders, ""

    # --- Running ----------------------------------------------------------------------------------

    @staticmethod
    def execute(code: str, timeout: float) -> tuple[str, str, int | None, bool, float | None]:
        """Run code in CodeBuilder's separate process: (stdout, stderr, exit code, timed out, seconds)."""
        from codebuilder.execution import execute_python_code
        from codebuilder.schemas_codebuilder import CodeExecutionRequest

        result = execute_python_code(CodeExecutionRequest(
            code=code, timeout_seconds=float(min(timeout, squad_skills.MAX_TIMEOUT_S))))
        stuck = result.stuck
        timed_out = bool(result.timed_out or (stuck is not None and stuck.reason == "timeout"))
        errors = result.stderr or (stuck.message if stuck is not None else "")
        return result.stdout, errors, result.return_code, timed_out, result.duration_seconds

    @staticmethod
    def unsafe_folder(folder: str) -> str:
        """Why a folder may not be a run's project folder (works_in: output-folder skills write there
        directly), or "": it must be a full path outside Novous's own folder."""
        path = Path(str(folder or ""))
        if not path.is_absolute():
            return f"The project folder must be a full path, not {str(folder)!r}."
        home = COMPONENT_ROOT.parent.resolve()
        target = path.resolve()
        if target == home or target.is_relative_to(home) or home.is_relative_to(target):
            return f"The project folder {target} holds Novous itself (or is inside it); choose a folder of its own."
        return ""

    def run(self, call: squad_skills.SkillCall, folders: squad_skills.Folders) -> squad_skills.SkillResult:
        """One call through the skill's input/ and output/ working folders; results go to folders.output.
        A works_in: output-folder skill runs in folders.output itself, which may never be Novous's folder."""
        if call.skill.in_place:
            problem = self.unsafe_folder(folders.output)
            if problem:
                refused = squad_skills.read_result("", "", None, False, None, call)
                refused.problem = f"{problem} The command did not run."
                return refused
        return squad_skills.run_staged(call, folders, self.execute)

    def run_tool(self, script: str, command: str, args: Any = "") -> str:
        """run_skill: only the calling agent's own skills, only their listed scripts and commands."""
        context = telemetry_bus.current_context()
        trace_id, agent = context if context else ("", "")
        agent = agent or current_agent_id()
        refused = squad_skills.SkillResult(squad_skills.ERROR, script=squad_skills.normalise_script(script),
                                           command=str(command or ""))
        try:
            meta, _ = subagent_runner.load_agent(agent) if agent else ({}, "")
        except Exception:
            meta = {}
        skills, _, _ = self.find(meta.get("skills"), self.agent_kind(meta))
        if not skills:
            refused.problem = f"run_skill works only for an agent with skills; {agent or 'this agent'} has none."
            return refused.for_agent()
        call, problems = squad_skills.check_call(skills, script, command, args)
        if call is None:
            refused.problem = " ".join(problems)
            return refused.for_agent()
        folders, message = self._folders_for_call(trace_id, agent)
        if folders is None:
            refused.problem = f"{message} The command did not run."
            return refused.for_agent()
        tools = meta.get("tools") if isinstance(meta.get("tools"), list) else []
        if "choose_assets_folder" in tools:
            with self._lock:
                asked = (trace_id or f"agent:{agent}") in self._assets_asked
            if not asked:
                refused.problem = ("Call choose_assets_folder first: it asks the user which folder this command "
                                   "reads (or none). The command did not run.")
                return refused.for_agent()
        return self.run(call, folders).for_agent()

    def run_flat(self, script: str, command: str, args: Any, timeout_seconds: int, trace_id: str, agent: str,
                 skills: list[squad_skills.Skill], allowed_commands: list[str] | None = None,
                 requires_assets: bool = False) -> str:
        """Run an assigned skill's approved flat copy through the existing skill runner."""
        refused = squad_skills.SkillResult(squad_skills.ERROR, script=str(script), command=str(command))
        try:
            path = str(script).replace("\\", "/").removeprefix("./")
            entry = next((item for item in squad_skills.flat_entries(self.flat_root)
                          if path in item["allowed_scripts"]), None)
            if entry is None:
                raise ValueError(f"{path!r} is not an approved flat skill script.")
            legacy = next((item for item in skills if item.id == entry["id"]), None)
            if legacy is None or legacy.problems:
                raise ValueError(f"Skill {entry['id']} is not assigned to this agent or has problems.")
            name = str(command).strip().removesuffix("()")
            if allowed_commands is not None:
                permitted = [squad_skills.find_command(skills, item) for item in allowed_commands]
                if not any(found and found[0].id == legacy.id and found[1].name == name for found in permitted):
                    raise ValueError(f"{name!r} is not one of this micro agent's assigned commands.")
            flat = squad_skills.flat_build_skill(self.flat_root, entry, legacy)
            if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int) or timeout_seconds < 0:
                raise ValueError("timeout_seconds must be zero or a positive integer.")
            if timeout_seconds:
                if timeout_seconds > legacy.timeout_s:
                    raise ValueError(f"Timeout cannot exceed the skill's {legacy.timeout_s} second limit.")
                flat.timeout_s = timeout_seconds
            relative = path.removeprefix(f"skills/scripts_skills/{legacy.id.replace('/', '-')}/")
            call, problems = squad_skills.check_call([flat], flat.script_path(relative), name, args)
            if call is None:
                raise ValueError(" ".join(problems))
            folders, message = self._folders_for_call(trace_id, agent)
            if folders is None:
                raise ValueError(f"{message} The command did not run.")
            if requires_assets:
                with self._lock:
                    asked = (trace_id or f"agent:{agent}") in self._assets_asked
                if not asked:
                    raise ValueError("Call choose_assets_folder before running this skill.")
            problem = self.unsafe_folder(folders.output)
            if problem:
                raise ValueError(problem)
            result = self.run(call, folders)
            result.script = path
            if result.status == squad_skills.PASS and result.exit_code != 0:
                result.status = squad_skills.ERROR
                result.problem = "The command did not report a successful exit code."
            first = next((line.strip() for line in result.output.splitlines() if line.strip()), "")
            if result.status == squad_skills.ERROR and re.match(r"^RESULT:\s*ERROR\b", first):
                result.line = first
                if "no RESULT line" in result.problem:
                    result.problem = "The command reported RESULT: ERROR."
            return result.for_agent()
        except (OSError, ValueError) as exc:
            refused.problem = str(exc)
            return refused.for_agent()

    def write_flat_python(self, relative_path: str, code: str, overwrite: bool, trace_id: str, agent: str) -> str:
        try:
            if not agent:
                raise ValueError("A calling agent is required.")
            if not isinstance(overwrite, bool):
                raise ValueError("overwrite must be true or false.")
            folders, message = self._folders_for_call(trace_id, agent)
            if folders is None:
                raise ValueError(message)
            problem = self.unsafe_folder(folders.output)
            if problem:
                raise ValueError(problem)
            result = squad_skills.flat_write_python(Path(folders.output), relative_path, code, overwrite, self.execute)
        except (OSError, ValueError) as exc:
            result = {"status": "ERROR", "problem": str(exc)}
        return json.dumps(result, ensure_ascii=False)

    def choose_project_folder(self) -> str:
        """choose_project_folder: the folder window opens during the calling agent's turn, and the chosen folder
        becomes the run's project folder for every skill command. In a squad run Novous writes the exact path
        to the squad notepad as the agent's note "Project folder". A second call returns the folder chosen."""
        turn = self._turn()
        trace_id, agent, key, given = turn["trace_id"], turn["agent"], turn["key"], turn["given"]
        out: dict[str, Any] = {"status": "error"}
        chosen = self.folders_for(key)
        if chosen is not None:
            return json.dumps({"status": "chosen", "project_folder": Path(chosen.output).as_posix(),
                               "note": "This run's project folder was already chosen; no window opened."},
                              ensure_ascii=False)
        last = self.last_paths(turn["paths_key"])
        output = str(given.get("output_folder") or "").strip()
        if not output:
            picked, message = self.confirm_destination(f"Where should {turn['label']} save this project?",
                                                       last["output"])
            if not picked:
                out["problem"] = (message or "No project folder was chosen.") + " Reply BLOCKED with this reason."
                return json.dumps(out, ensure_ascii=False)
            output = picked
        # The window ran the same checks; they run again here, on what is there now, before anything is made.
        problem = self.unsafe_folder(output)
        check: dict[str, Any] = {}
        if not problem:
            check = squad_skills.check_destination(output, [COMPONENT_ROOT.parent])
            problem = "" if check["ok"] else check["problem"]
        assets = str(given.get("assets_folder") or "").strip()
        if not problem and assets and not (Path(assets).is_absolute() and Path(assets).is_dir()):
            problem = f"The assets_folder given with the run must be an existing folder (full path), not {assets!r}."
        created = False
        if not problem:
            try:
                created = not Path(output).exists()
                Path(output).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                problem = f"The project folder {output} could not be made: {exc}"
        if problem:
            out["problem"] = problem + " Reply BLOCKED with this reason."
            return json.dumps(out, ensure_ascii=False)
        folders = squad_skills.Folders(str(Path(output).resolve()), assets)
        self.remember(turn["paths_key"], folders.output, assets)
        self.start_run(key, folders)
        shown = Path(folders.output).as_posix()  # forward slashes: a model copying it has no escapes to get wrong
        if trace_id and squad_scratchpad.get(trace_id):
            squad_scratchpad.post(trace_id, agent or "orchestrator", "note", "Project folder", shown)
        return json.dumps({"status": "chosen", "project_folder": shown, "created": created,
                           "holds": "new folder" if created else check.get("holds", ""),
                           "checks": [line for line in check.get("lines", []) if not line.startswith("•")],
                           "note": ('Saved in the squad notepad as the note "Project folder". Every skill command in '
                                    "this run works in this folder.")}, ensure_ascii=False)

    @staticmethod
    def _asker(agent: str) -> str:
        """The member's name for a window title ("Web Style Selector"), else its id."""
        try:
            meta, _ = subagent_runner.load_agent(agent) if agent else ({}, "")
        except Exception:
            meta = {}
        return str((meta or {}).get("name") or agent or "A squad member")

    def choose_assets_folder(self, question: str = "") -> str:
        """choose_assets_folder: the calling member asks the user, in a window during its own turn, for the folder
        its skill commands read (NOVOUS_INPUT_DIR), or none. It is asked after the project folder is chosen; the
        answer becomes the run's assets folder, is remembered for the squad and is written to the squad notepad as
        the member's note "Assets folder". A scripted run gives "assets_folder" ("" for none) instead."""
        turn = self._turn()
        trace_id, agent, key, given = turn["trace_id"], turn["agent"], turn["key"], turn["given"]
        out: dict[str, Any] = {"status": "error"}
        folders = self.folders_for(key)
        if folders is None:
            waiting = turn["waiting"]
            who = " or ".join(waiting["by"]) if waiting else "the member that chooses it"
            out["problem"] = (f"No project folder has been chosen in this run yet: {who} chooses it with "
                              "choose_project_folder first. No window opened.")
            return json.dumps(out, ensure_ascii=False)
        if "assets_folder" in given:
            answered, assets, message = True, str(given.get("assets_folder") or "").strip(), ""
        else:
            prompt = " ".join(str(question or "").split()) or "Which folder holds what this squad should use?"
            last = self.last_paths(turn["paths_key"])["assets"]
            answered, assets, message = self.ask_folder(
                f"{self._asker(agent)} asks", f"{prompt}\n\nType the folder or Browse… to it. Novous only "
                "reads it: a copy is given to each skill command. Choose No content to go without.",
                last, "No content")
        if not answered:
            out["problem"] = (message or "The window was closed without an answer.") + " Reply BLOCKED with this reason."
            return json.dumps(out, ensure_ascii=False)
        if assets:
            path = Path(assets)
            if not (path.is_absolute() and path.is_dir()):
                out["problem"] = f"The content folder must be an existing folder (full path), not {assets!r}. Reply BLOCKED with this reason."
                return json.dumps(out, ensure_ascii=False)
            files = self.asset_files(str(path))
            size = sum(item["bytes"] for item in files)
            if len(files) > squad_skills.runner.MAX_STAGE_FILES or size > squad_skills.runner.MAX_STAGE_BYTES:
                out["problem"] = (f"The folder {path} is too big to give to the skill commands ({len(files)} files, "
                                  f"{size // (1024 * 1024)} MB; at most {squad_skills.runner.MAX_STAGE_FILES} files and "
                                  f"{squad_skills.runner.MAX_STAGE_BYTES // (1024 * 1024)} MB). Reply BLOCKED with this reason.")
                return json.dumps(out, ensure_ascii=False)
            assets = str(path.resolve())
        else:
            files = []
        self.start_run(key, squad_skills.Folders(folders.output, assets))
        with self._lock:
            self._assets_asked.add(key)
        self.remember(turn["paths_key"], folders.output, assets)
        shown = Path(assets).as_posix() if assets else "none"
        if trace_id and squad_scratchpad.get(trace_id):
            squad_scratchpad.post(trace_id, agent or "orchestrator", "note", "Assets folder", shown)
        return json.dumps({"status": "chosen", "assets_folder": shown if assets else "", "files": len(files),
                           "note": ('Saved in the squad notepad as the note "Assets folder". Every later skill command '
                                    "in this run reads it." if assets else
                                    'The user chose no folder; saved in the squad notepad as the note "Assets folder": '
                                    "none.")}, ensure_ascii=False)

    def ask_user_choice(self, question: str, options: Any) -> str:
        """ask_user_choice: the calling member asks the user one question with fixed answers, in a window during
        its own turn. Novous checks the answer is one of the options and writes "<question>: <answer>" to the
        squad notepad as the member's note. A scripted run gives parameters.choices[<agent id>] instead."""
        turn = self._turn()
        trace_id, agent, given = turn["trace_id"], turn["agent"], turn["given"]
        out: dict[str, Any] = {"status": "error"}
        text = " ".join(str(question or "").split())
        choices = squad_skills.parse_options(options)
        if not text or len(choices) < 2:
            out["problem"] = ("ask_user_choice needs a question and at least two options, as one comma-separated "
                              'text, for example options: "dashboard, landing".')
            return json.dumps(out, ensure_ascii=False)
        scripted = given.get("choices") if isinstance(given.get("choices"), dict) else {}
        if agent in scripted:
            answer, message = str(scripted[agent]), ""
        else:
            answer, message = self.ask_choice(f"{self._asker(agent)} asks", text, choices)
        if answer is None:
            out["problem"] = (message or "No answer was given.") + " Reply BLOCKED with this reason."
            return json.dumps(out, ensure_ascii=False)
        option = squad_skills.match_option(answer, choices)
        if option is None:
            out["problem"] = (f"The answer {answer!r} is not one of the options: {', '.join(choices)}. "
                              "Reply BLOCKED with this reason.")
            return json.dumps(out, ensure_ascii=False)
        if trace_id and squad_scratchpad.get(trace_id):
            squad_scratchpad.post(trace_id, agent or "orchestrator", "note", text[:200], option)
        return json.dumps({"status": "chosen", "answer": option,
                           "note": f'Saved in the squad notepad as your note "{text[:80]}".'}, ensure_ascii=False)

    # --- Micro agents that run skills (micro_agents component) -------------------------------------------

    def micro_skills(self, ids: list[str]) -> tuple[list[squad_skills.Skill], list[str]]:
        """(the skills a micro agent lists, the problems with them): each must exist, be in a kind folder
        micro agents may use (squad/ or micro-agents/) and be able to run."""
        skills, unknown, refused = self.find(ids, "micro")
        problems = []
        if unknown:
            problems.append(f"skills: there is no skill {', '.join(unknown)} in library/skills-for-agents.")
        if refused:
            kinds = " or ".join(f"{item}/" for item in squad_skills.allowed_kinds("micro"))
            problems.append(f"skills: {', '.join(refused)} {'is' if len(refused) == 1 else 'are'} not for micro "
                            f"agents; a micro agent takes skills from {kinds}.")
        problems += [f"skills: {skill.id} cannot run until its problems are fixed: {'; '.join(skill.problems)}"
                     for skill in skills if skill.problems]
        return skills, problems

    def micro_skill_problems(self, ids: list[str], commands: list[str]) -> list[str]:
        skills, problems = self.micro_skills(ids)
        if problems:
            return problems
        return [f"commands: {problem}" for problem in squad_skills.command_problems(skills, commands)]

    def micro_skill_prompt(self, ids: list[str], commands: list[str]) -> str:
        """The "## Skills" text a micro agent is shown: only its own commands, with their exact calls."""
        skills, problems = self.micro_skills(ids)
        return "" if problems else squad_skills.prompt_section(skills, [str(c).rpartition(":")[2] for c in commands])

    def run_for_micro(self, trace_id: str, micro_id: str, ids: list[str], commands: list[str], script: str,
                      command: str, args: Any = "") -> str:
        """run_skill for a micro agent: only one of its own commands, in the run's folders (the trace is
        given, since micro agents run outside the member's context). Kept as tool evidence of the run."""
        refused = squad_skills.SkillResult(squad_skills.ERROR, script=squad_skills.normalise_script(script),
                                           command=str(command or ""))
        skills, problems = self.micro_skills(ids)
        name = str(command or "").strip().removesuffix("()")
        if not problems and name not in {str(c).rpartition(":")[2] for c in commands}:
            problems = [f"{name!r} is not one of your commands: {', '.join(commands)}."]
        call = None
        if not problems:
            call, problems = squad_skills.check_call(skills, script, name, args)
        if call is None:
            refused.problem = " ".join(problems)
            return refused.for_agent()
        folders, message = self._folders_for_call(trace_id, f"micro:{micro_id}")
        if folders is None:
            refused.problem = f"{message} The command did not run."
            return refused.for_agent()
        content = self.run(call, folders).for_agent()
        record_live_tool_result(trace_id, f"micro:{micro_id}", "run_skill",
                                {"script": script, "command": name, "args": args}, content)
        return content

    def run_cases(self, skill: squad_skills.Skill) -> tuple[list[dict[str, Any]], list[str]]:
        return squad_skills.run_cases(skill, self.execute)

    # --- For the Skills for agents page and the builder -------------------------------------------------

    @staticmethod
    def summary(skill: squad_skills.Skill) -> dict[str, Any]:
        return {
            "id": skill.id, "name": skill.name, "kind": skill.kind, "category": skill.category,
            "description": skill.description, "ok": skill.ok, "problems": list(skill.problems),
            "timeout_s": skill.timeout_s, "runnable": skill.kind in squad_skills.RUNNABLE_KINDS,
            "commands": [{"name": cmd.name, "script": skill.script_path(cmd.script), "summary": cmd.summary,
                          "params": [{"name": p.name, "required": p.required, "default": p.default} for p in cmd.params]}
                         for cmd in skill.commands],
        }

    def catalog(self) -> list[dict[str, Any]]:
        return [{"id": kind.id, "name": kind.name, "description": kind.description, "runnable": kind.runnable,
                 "categories": [{"id": category.id, "name": category.name, "description": category.description,
                                 "skills": [self.summary(skill) for skill in category.skills]}
                                for category in kind.categories]} for kind in self.library()]

    def detail(self, skill_id: str) -> dict[str, Any]:
        skill = self.skill(skill_id)
        if skill is None:
            raise FileNotFoundError(f"There is no skill '{skill_id}' in library/skills-for-agents.")
        has_cases = Path(skill.folder, "tests", "cases.json").is_file()
        return {**self.summary(skill), "how": skill.how, "for_agent": skill.for_agent, "markdown": skill.markdown,
                "prompt_section": squad_skills.prompt_section([skill]), "has_cases": has_cases}

    def code(self, skill_id: str) -> dict[str, Any]:
        skill = self.skill(skill_id)
        if skill is None:
            raise FileNotFoundError(f"There is no skill '{skill_id}' in library/skills-for-agents.")
        files = [{"path": label, "code": path.read_text(encoding="utf-8")} for label, path in squad_skills.source_files(skill)]
        return {"id": skill.id, "name": skill.name, "files": files,
                "note": f"library/skills-for-agents/{skill.id}: the agent runs these commands with run_skill; it never sees this code."}


skills_host = SkillsHost()
PROFILE_HOOKS.append(skills_host.apply_to_profile)


@tool_catalog.builtin(provider="squad_skills")
def run_skill(script: str, command: str, args: str = "") -> str:
    """Run one command of a squad skill attached to you, exactly as your prompt's "## Skills" section shows it.

    script is the skill script's path as that section shows it, for example
    subagents/code-checks/python-project/scripts/python_checks.py; command is one of its commands; args is
    a JSON object with the command's arguments (leave it out when it takes none). Novous gives the command
    a copy of this run's assets and of the work so far, and copies what it writes to this run's output
    folder, so never pass a folder. Returns JSON: {status, result, problem?, skill, command, script, output,
    saved?, errors?, exit_code, seconds}; status is PASS, BLOCKED or ERROR and result is the command's own
    RESULT line; saved lists the files it wrote to the output folder.
    """
    return skills_host.run_tool(script, command, args)


@tool_catalog.builtin(provider="squad_skills")
def read_skill_toc(scope: str = "", keyword: str = "") -> str:
    """Read the flat skills index, optionally filtering its entries by role and keyword.

    scope is squad, agent, subagent, microagent or empty. keyword matches the ID, title or description.
    Returns JSON: {status, skills: [{id, title, description, doc, scripts, assets, roles, works_in, timeout_s}]}.
    """
    scope = str(scope).strip().lower()
    if scope and scope not in {"squad", "agent", "subagent", "microagent"}:
        raise ValueError("scope must be squad, agent, subagent, microagent or empty.")
    entries = squad_skills.flat_entries(skills_host.flat_root)
    if scope:
        entries = [item for item in entries if scope in item["roles"]]
    if keyword:
        query = str(keyword).casefold()
        entries = [item for item in entries if query in (item["id"] + " " + item["title"]
                                                          + " " + item["description"]).casefold()]
    return json.dumps({"status": "PASS", "skills": entries}, ensure_ascii=False)


@tool_catalog.builtin(provider="squad_skills")
def read_skill_doc(skill_id: str) -> str:
    """Read the indexed flat skill document by its legacy ID or its skills/skills-*.md path.

    Returns JSON: {status, id, document}.
    """
    entry = next((item for item in squad_skills.flat_entries(skills_host.flat_root)
                  if skill_id in (item["id"], item["doc"])), None)
    if entry is None:
        raise ValueError(f"Unknown flat skill: {skill_id!r}.")
    return json.dumps({"status": "PASS", "id": entry["id"],
                       "document": squad_skills.flat_document(skills_host.flat_root, entry)}, ensure_ascii=False)


@tool_catalog.builtin(provider="squad_skills")
def list_skill_assets(skill_id: str = "") -> str:
    """List flat skill assets and script/data files, optionally for one legacy skill ID.

    With no ID this also lists shared drop-in files in skills/assets/. Returns JSON: {status, files: [{skill, path, kind}]}.
    """
    entries = squad_skills.flat_entries(skills_host.flat_root)
    if skill_id:
        entries = [item for item in entries if item["id"] == skill_id]
        if not entries:
            raise ValueError(f"Unknown flat skill: {skill_id!r}.")
    result = []
    for entry in entries:
        for field, folder in (("assets", "assets"), ("scripts", "scripts_skills")):
            for name in entry[field]:
                path = squad_skills.flat_path_inside(skills_host.flat_root, name, folder)
                if not path.is_file():
                    raise FileNotFoundError(f"Indexed skill file is missing: {name}.")
                result.append({"skill": entry["id"], "path": name, "kind": field})
    if not skill_id:
        known = {item["path"] for item in result}
        assets = skills_host.flat_root / "assets"
        if not assets.is_dir():
            raise FileNotFoundError(f"The flat assets folder is missing: {assets}.")
        def fail(exc: OSError) -> None:
            raise exc
        for top, dirs, names in os.walk(assets, followlinks=False, onerror=fail):
            for name in dirs + names:
                path = Path(top) / name
                if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
                    raise ValueError(f"Linked asset paths are not allowed: {path}.")
            for name in names:
                path = Path(top) / name
                label = "skills/" + path.relative_to(skills_host.flat_root).as_posix()
                if label not in known:
                    result.append({"skill": "", "path": label, "kind": "assets"})
    return json.dumps({"status": "PASS", "files": result}, ensure_ascii=False)


@tool_catalog.builtin(provider="squad_skills")
def run_skill_script(script: str, command: str, args: str = "", timeout_seconds: int = 0) -> str:
    """Run an assigned skill's approved flat script and command; timeout_seconds may only shorten its limit.

    script is its exact skills/scripts_skills/... path from the index. args is a JSON object or a JSON
    object string. A user-selected project folder is required. Returns JSON: {status, result?, problem?,
    skill?, command?, script?, output?, saved?, errors?, exit_code?, seconds?}.
    """
    context = telemetry_bus.current_context()
    trace_id, agent = context if context else ("", "")
    agent = agent or current_agent_id()
    if not agent:
        return json.dumps({"status": "ERROR", "problem": "A calling agent is required."})
    try:
        meta, _ = subagent_runner.load_agent(agent)
    except (OSError, ValueError, KeyError) as exc:
        return json.dumps({"status": "ERROR", "problem": f"Cannot load the calling agent: {exc}"})
    skills, _, _ = skills_host.find(meta.get("skills"), skills_host.agent_kind(meta))
    tools = meta.get("tools") if isinstance(meta.get("tools"), list) else []
    return skills_host.run_flat(script, command, args, timeout_seconds, trace_id, agent, skills,
                                requires_assets="choose_assets_folder" in tools)


@tool_catalog.builtin(provider="squad_skills")
def write_python_file(relative_path: str, code: str, overwrite: bool = False) -> str:
    """Write syntax-verified Python inside the chosen external project; it is not executed.

    relative_path is a .py file relative to the selected project, not the Novous workspace. code is
    Python source, optionally enclosed in a Markdown fence. Existing files require overwrite=true.
    Returns JSON: {status, result?, command?, path?, executed?, problem?}.
    """
    context = telemetry_bus.current_context()
    trace_id, agent = context if context else ("", "")
    return skills_host.write_flat_python(relative_path, code, overwrite, trace_id, agent or current_agent_id())


write_python_file.parameter_descriptions = {
    "relative_path": "A .py path relative to the user-selected external project folder.",
    "code": "Complete Python source as text, optionally in a Markdown code fence.",
    "overwrite": "Set true only when the existing project file should be replaced.",
}
run_skill_script.parameter_descriptions = {
    "script": "Exact approved skills/scripts_skills/... path from read_skill_toc.",
    "command": "The skill's assigned command name.",
    "args": "A JSON object or JSON object string containing the command arguments.",
    "timeout_seconds": "Optional positive timeout no greater than the skill's configured limit; zero uses that limit.",
}


@tool_catalog.builtin(provider="squad_skills")
def choose_project_folder() -> str:
    """Ask the user, in a folder window on their PC, where to save this project; Novous then uses that folder for every skill command in this run.

    Call it once, before your skill commands; it takes no arguments. Novous writes the chosen path to the
    squad notepad as your note "Project folder", so later agents can read it. A second call returns the
    folder already chosen without asking again. Returns JSON: {status, project_folder, note?, problem?};
    status is "chosen" or "error" (problem says why, for example the window was closed).
    """
    return skills_host.choose_project_folder()


@tool_catalog.builtin(provider="squad_skills")
def choose_assets_folder(question: str = "") -> str:
    """Ask the user, in a window on their PC, which folder your skill commands should read (for example the content for a page), or none.

    Call it once, after the project folder is chosen and before your skill commands; question is what the
    window asks, for example "Where is the content for the web page?". Novous gives that folder to every later
    skill command in this run (read only) and writes it to the squad notepad as your note "Assets folder"
    ("none" when the user chose to go without). Returns JSON: {status, assets_folder, files, note?, problem?};
    status is "chosen" or "error" (problem says why, for example the window was closed).
    """
    return skills_host.choose_assets_folder(question)


@tool_catalog.builtin(provider="squad_skills")
def ask_user_choice(question: str, options: str) -> str:
    """Ask the user one question with fixed answers, in a window on their PC, and get the answer they chose.

    question is what to ask; options is one comma-separated text of the possible answers, for example
    "dashboard, storybook, landing". Novous checks the answer is one of the options and writes it to the squad
    notepad as your note named after the question. Returns JSON: {status, answer, note?, problem?}; status is
    "chosen" or "error" (problem says why, for example the window was closed). Use the answer exactly as given.
    """
    return skills_host.ask_user_choice(question, options)


def missing_commands(required: list[str], results: list | tuple, agent: str) -> list[str]:
    """The required skill commands ("name" or "<skill-id>:name") this agent did not run in these tool
    results. A command ran when its result is PASS or BLOCKED, or it started and then failed; a call
    Novous refused (wrong arguments, no folder yet) does not count."""
    ran = []
    for result in results:
        if result.tool not in ("run_skill", "run_skill_script") or getattr(result, "agent", "") not in ("", agent):
            continue
        try:
            data = json.loads(result.content)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and (data.get("status") in ("PASS", "BLOCKED") or data.get("seconds") is not None):
            ran.append((str(data.get("skill") or ""), str(data.get("command") or "")))
    missing = []
    for name in required:
        skill_id, _, command = str(name).strip().removesuffix("()").rpartition(":")
        if not any(cmd == command and (not skill_id or skill == skill_id.strip("/")) for skill, cmd in ran):
            missing.append(name)
    return missing


def required_calls(meta: dict[str, Any], names: list[str]) -> list[str]:
    """The exact run_skill call of each required command, as the agent's prompt shows it."""
    skills, _, _ = skills_host.find(meta.get("skills"), SkillsHost.agent_kind(meta))
    calls = []
    for name in names:
        found = squad_skills.find_command(skills, name)
        calls.append(squad_skills.call_text(*found) if found else f"(the command {name})")
    return calls


def skill_calls(turn: list) -> list[dict[str, Any]]:
    """The run_skill results of one turn, as the tool returned them (status, result line, command...)."""
    calls = []
    for result in turn:
        if result.tool not in ("run_skill", "run_skill_script", "write_python_file"):
            continue
        try:
            data = json.loads(result.content)
        except (TypeError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            calls.append(data)
    return calls


class SubAgentRunner:
    """Runs one turn of a library agent (Markdown) or a background sub-agent (YAML)."""

    TOKEN_FLUSH_SECONDS = 0.15

    def load_agent(self, agent_id: str) -> Tuple[dict[str, Any], str]:
        """Resolve a Markdown agent or a YAML sub-agent from library/ (nearest copy first)."""
        clean = agent_library.normalize_agent_id(agent_id)
        primary_file = agent_library.find_library_file(clean)
        if primary_file is not None:
            profile = agent_library.load_agent_definition_from_md(primary_file)
            meta = {
                "id": profile.id,
                "name": profile.name,
                "description": profile.description,
                "mode": profile.mode,
                "model": profile.model,
                "tools": list(profile.tools),
                "role": profile.role,
                "purpose": profile.purpose,
                "boundaries": profile.boundaries,
                "max_tool_rounds": profile.extras.get("max_tool_rounds"),
                "remind_every_turn": profile.extras.get("remind_every_turn", False),
                "tool_reminder": profile.extras.get("tool_reminder", ""),
                "require_tool_call": profile.extras.get("require_tool_call", False),
                "pinned_tools": profile.extras.get("pinned_tools") or [],
                "skills": profile.extras.get("skills") or [],
            }
            return meta, profile.system_prompt

        if agent_library.find_subagent_file(clean) is not None:
            return agent_library.parse_subagent_yaml(clean)

        raise FileNotFoundError(
            f"Agent definition '{agent_id}' not found in library/ or its sources."
        )

    def read_latest_subagent_scratchpad(self) -> dict[str, Any]:
        memory = scratchpad.read_memory("latest_subagent_result")
        return memory.get("latest_subagent_result", {})

    def read_scratchpad_snapshot(self) -> dict[str, Any]:
        return scratchpad.read_memory()

    _AVAILABLE_TOOLS_RE = re.compile(
        r"(?m)^##\s+available\s+tools\s*\n[\s\S]*?(?=^##\s|\Z)", re.IGNORECASE
    )

    def _build_profile(self, agent_id: str, meta: dict[str, Any], body: str) -> AgentProfile:
        tools = meta.get("tools") or []
        if not isinstance(tools, list):
            tools = [tools]
        mode = str(meta.get("mode") or "agent")
        prompt = body
        if mode == "agent" and tools:
            prompt = self._AVAILABLE_TOOLS_RE.sub("", body).rstrip()
        reminder = str(meta.get("tool_reminder") or "").strip()
        reminded = bool(meta.get("remind_every_turn")) and bool(reminder)
        required = bool(meta.get("require_tool_call"))
        # Skill commands the agent must run before its reply counts (enforced in a squad run).
        commands = meta.get("required_commands") or []
        commands = [str(name).strip() for name in (commands if isinstance(commands, list) else [commands])
                    if str(name).strip()]
        pinned = meta.get("pinned_tools") or []
        profile = AgentProfile(
            id=str(meta.get("id") or agent_id),
            name=str(meta.get("name") or agent_id),
            description=str(meta.get("description") or ""),
            mode=mode,
            system_prompt=prompt,
            role=str(meta.get("role") or ""),
            purpose=str(meta.get("purpose") or ""),
            boundaries=str(meta.get("boundaries") or ""),
            model=str(meta.get("model") or ""),
            tools=[str(tool) for tool in tools],
            extras={
                **({"max_tool_rounds": meta["max_tool_rounds"]} if meta.get("max_tool_rounds") else {}),
                # The agent's reminder, appended to its message every turn (see run_agent_turn).
                **({"remind_every_turn": True} if reminded else {}),
                # The reminder text also ends the correction a require_tool_call agent gets.
                **({"tool_reminder": reminder} if reminder and (reminded or required) else {}),
                **({"require_tool_call": True} if required else {}),
                **({"required_commands": commands} if commands else {}),
                **({"pinned_tools": [str(tool) for tool in pinned]} if isinstance(pinned, list) and pinned else {}),
            },
        )
        # The agent file's skills: the run_skill tool and the "## Skills" section (squad_skills component).
        skills_host.apply_to_profile(profile, meta)
        return profile

    def run_agent_turn_stream(
        self,
        agent_id: str,
        prompt_input: str,
        trace_id: str,
        model: str | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> str:
        """Run one text-only agent turn, streaming batched AGENT_TOKEN telemetry.

        Code-squad agents answer with prose and fenced code; the orchestrator applies
        the code itself, so no tool calls are offered to the model here.
        """
        meta, body = self.load_agent(agent_id)
        profile = self._build_profile(agent_id, meta, body)
        messages = [
            {"role": "system", "content": profile.system_prompt},
            {"role": "user", "content": prompt_input},
        ]
        text = ""
        pending = ""
        usage_chunk = None
        last_flush = time.monotonic()
        resolved_model = model or profile.model or "qwen2.5-coder:14b"
        num_ctx = model_profiles.effective(resolved_model)["num_ctx"]
        stream = serialized_ollama_chat(
            model=resolved_model,
            messages=messages,
            stream=True,
            options={"num_ctx": num_ctx},
        )

        def flush() -> None:
            telemetry_bus.log_event(
                trace_id, "AGENT_TOKEN", agent_id, "orchestrator",
                {"agent_id": agent_id, "text": pending},
            )

        try:
            for chunk in stream:
                if should_stop and should_stop():
                    raise AgentTurnCancelled(agent_id)
                if context_window.read_field(chunk, "prompt_eval_count") is not None:
                    usage_chunk = chunk
                piece = (chunk.get("message") or {}).get("content") or ""
                if not piece:
                    continue
                text += piece
                pending += piece
                if time.monotonic() - last_flush >= self.TOKEN_FLUSH_SECONDS:
                    flush()
                    pending = ""
                    last_flush = time.monotonic()
        finally:
            close = getattr(stream, "close", None)
            if close:
                close()
        if pending:
            flush()
        if trace_id and usage_chunk is not None:
            telemetry_bus.log_event(
                trace_id, "AGENT_USAGE", agent_id, "orchestrator",
                stream_usage_data(
                    agent_id, resolved_model, num_ctx,
                    context_window.read_field(usage_chunk, "prompt_eval_count"),
                    context_window.read_field(usage_chunk, "eval_count"),
                ),
            )
        return text

    @staticmethod
    def _emit_usage(trace_id: str | None, agent_id: str, agent_instance: Agent) -> None:
        if trace_id:
            telemetry_bus.log_event(
                trace_id, "AGENT_USAGE", agent_id, "orchestrator",
                usage_event_data(agent_id, agent_instance.run_stats()),
            )

    _SQUAD_SCRATCHPAD_TOOLS = frozenset(
        ("read_squad_scratchpad", "write_squad_scratchpad", "clear_squad_scratchpad")
    )

    _EXPECTED_OUTPUT: dict[str, tuple[str, str, str]] = {
        "problem-statement-builder": (
            "problem-statement-builder", "problem_statement", "Problem Statement"
        ),
        "inquisitive":          ("inquisitive",          "questions", "investigation questions"),
        "questionnaire":        ("questionnaire",        "result",    "questionnaire answers"),
        "problem-analyst":      ("problem-analyst",      "result",    "analysis report"),
        "problem-report-builder": ("problem-report-builder", "result", "HTML report"),
    }

    def _validate_agent_output(self, agent_id: str, trace_id: str | None, reply: str) -> str:
        normalized = agent_library.normalize_agent_id(agent_id)
        expected = self._EXPECTED_OUTPUT.get(normalized)
        if not expected or not trace_id:
            return reply
        sp_agent, sp_title, description = expected
        run_data = squad_scratchpad.get(trace_id)
        if run_data is None:
            return reply
        found = any(
            e.get("author") == sp_agent and e.get("title") == sp_title
            for e in run_data.get("entries", [])
        )
        if found:
            return reply
        error_msg = (
            f'Agent "{agent_id}" finished without writing its expected output ({description}) '
            f'to the scratchpad. The investigation cannot continue.'
        )
        _print_trace(
            f"\033[91m[VALIDATION] {agent_id} did not write {sp_agent}/{sp_title} "
            f"— stopping chain.\033[0m"
        )
        raise AgentOutputValidationError(error_msg)

    def _ensure_squad_run(
        self, trace_id: str | None, agent_id: str, meta: dict, profile: Any, prompt_input: str
    ) -> bool:
        if not trace_id:
            return False
        if not self._SQUAD_SCRATCHPAD_TOOLS.intersection(profile.tools):
            return False
        existing = squad_scratchpad.get(trace_id)
        if existing is not None:
            return False
        squad_id = meta.get("squad") or "ad-hoc"
        query = prompt_input[:200] if prompt_input else agent_id
        squad_scratchpad.begin(trace_id, squad_id, query)
        _print_trace(
            f"\033[92m[SQUAD RUN] Auto-started squad scratchpad {trace_id} "
            f"for {agent_id} (squad={squad_id})\033[0m"
        )
        return True

    def run_agent_turn(
        self,
        agent_id: str,
        prompt_input: str,
        parameters: dict[str, Any] | None = None,
        trace_id: str | None = None,
        *,
        should_stop: Callable[[], bool] | None = None,
        deadline: float | None = None,
        on_round: Callable[[dict], None] | None = None,
    ) -> str:
        """One agent turn. Lead runs pass ``should_stop`` (cancel), ``deadline`` (a time.monotonic()
        limit for the turn) and ``on_round`` (context use after each model call); a stopped turn
        raises AgentTurnStopped."""
        if trace_id is None:
            # A sub-agent called from a running turn belongs to that run's trace.
            inherited = telemetry_bus.current_context()
            trace_id = inherited[0] if inherited else None
        context = telemetry_bus.agent_context(trace_id, agent_id) if trace_id else nullcontext()
        with context:
            if agent_library.normalize_agent_id(agent_id) == RAG_RETRIEVER_ID:
                return rag_retriever.run(prompt_input, parameters or {})

            meta, body = self.load_agent(agent_id)
            profile = self._build_profile(agent_id, meta, body)
            auto_started = self._ensure_squad_run(trace_id, agent_id, meta, profile, prompt_input)
            squad_run = squad_scratchpad.get(trace_id) if trace_id else None
            if squad_run:
                profile.tools = [name for name in profile.tools if name != "call_subagent"]
                profile.system_prompt += SQUAD_RUN_CONSTRAINT
            model = profile.model or "qwen2.5-coder:14b"
            # The tools this agent lists itself: only calls to these satisfy require_tool_call. Asking a
            # micro agent to check a draft is not doing the work, so it does not count.
            listed_tools = set(profile.tools) - NOT_EVIDENCE_TOOLS

            def new_agent() -> Agent:
                agent_instance = Agent(model=model, tools=[], profile=profile)
                if profile.mode == "agent" and profile.tools:
                    apply_model_limits(agent_instance, profile, model, SQUAD_PINNED_TOOLS)
                else:
                    agent_instance.num_ctx = model_profiles.effective(model)["num_ctx"]
                agent_instance.should_stop, agent_instance.deadline, agent_instance.on_round = should_stop, deadline, on_round
                # A squad member's reply is its result: a fake call such as report_success gets one correction.
                agent_instance.correct_fake_calls = bool(squad_run)
                agent_instance.required_tool_names = listed_tools
                return agent_instance

            reminder = profile.extras.get("tool_reminder") if profile.extras.get("remind_every_turn") else ""
            if reminder:
                prompt_input = f"{prompt_input}\n\n[Reminder] {reminder}"
            # require_tool_call in a squad: a turn that still skipped the tools after its in-turn
            # correction is retried once in a fresh conversation; if that misses too, the reply is
            # discarded and the task fails, so nothing made up reaches the next step.
            # required_commands in a squad: a reply that did not run every listed skill command is retried
            # once in a fresh conversation whose message names the exact calls; a second miss fails the task.
            required_commands = list(profile.extras.get("required_commands") or []) if squad_run else []
            attempts = 2 if squad_run and (profile.extras.get("require_tool_call") or required_commands) else 1
            misses = 0
            first_prompt = prompt_input
            turn_start = len(tool_results(trace_id)) if trace_id else 0
            for attempt in range(1, attempts + 1):
                agent_instance = new_agent()
                evidence_before = len(tool_results(trace_id)) if trace_id else 0
                try:
                    reply = str(agent_instance.think(prompt_input))
                except AgentTurnStopped:
                    self._emit_usage(trace_id, agent_id, agent_instance)
                    if auto_started and trace_id:
                        squad_scratchpad.finish(trace_id, "cancelled")
                    raise
                except Exception as exc:
                    agent_instance.note_failure("model_error", "", str(exc))
                    self._emit_usage(trace_id, agent_id, agent_instance)
                    if auto_started and trace_id:
                        squad_scratchpad.finish(trace_id, "error")
                    raise
                self._emit_usage(trace_id, agent_id, agent_instance)
                # Tool results are kept live by Agent.act's hook (with their arguments). Only when
                # none were kept for this turn (no trace context) are its tool messages kept here.
                if trace_id and len(tool_results(trace_id)) == evidence_before:
                    record_tool_evidence(trace_id, [(m.get("name"), m.get("content"))
                                                    for m in getattr(agent_instance, "messages", [])
                                                    if isinstance(m, dict) and m.get("role") == "tool"])
                missed_tools = bool(squad_run and getattr(agent_instance, "missed_required_tool", False))
                # A member that honestly replies BLOCKED is not made to run the rest (its reply fails the task).
                not_run = ([] if missed_tools or not required_commands or MEMBER_BLOCKED_RE.match(reply)
                           else missing_commands(required_commands, tool_results(trace_id)[turn_start:], agent_id))
                if not missed_tools and not not_run:
                    break
                misses += agent_instance.failures.get("no_tool_call", 0)
                if attempt == attempts:
                    if auto_started and trace_id:
                        squad_scratchpad.finish(trace_id, "error")
                    if not missed_tools:
                        raise RequiredCommandNotRun(
                            f"{agent_id} replied without running its required skill command"
                            f"{'s' if len(not_run) != 1 else ''} {', '.join(not_run)}, even after a retry that named "
                            "the exact call; its reply was discarded so nothing unchecked reaches the next step.")
                    tools = ", ".join(sorted(agent_instance._active_required_tools())) or "none"
                    raise RequiredToolNotCalled(
                        f"{agent_id} replied {misses} times without calling its tools ({tools}); its reply "
                        "was discarded so nothing made up reaches the next step."
                    )
                if not_run:
                    calls = required_calls(meta, not_run)
                    prompt_input = (f"{first_prompt}\n\n[Required] Your last reply came before you ran "
                                    f"{', '.join(not_run)}. Run {'it' if len(not_run) == 1 else 'them'} now with "
                                    f"run_skill, exactly like this:\n" + "\n".join(calls)
                                    + "\nThen reply with the RESULT line it printed.")
                    _print_trace(f"[SQUAD RUN] {agent_id} did not run {', '.join(not_run)}; retrying in a fresh turn")
                else:
                    _print_trace(f"[SQUAD RUN] {agent_id} skipped its tools twice; retrying in a fresh turn")
            try:
                reply = self._validate_agent_output(agent_id, trace_id, reply)
            except AgentOutputValidationError:
                if auto_started and trace_id:
                    squad_scratchpad.finish(trace_id, "error")
                raise

            if auto_started and trace_id:
                squad_scratchpad.finish(trace_id, "completed")
            return reply


class RagRetriever:
    """Deterministic retrieval worker: searches a knowledge branch, filters by relevance
    and hands the result to the scratchpad for the presenting agent."""

    RAG_RELEVANCE_THRESHOLD = 0.25

    def run(self, task_prompt: str, parameters: dict) -> str:
        query = str(task_prompt or "").strip()
        payload = {"query": query, "knowledge_branch_id": "", "results": []}
        status = "error"
        try:
            if not isinstance(parameters, dict):
                raise ValueError("Sub-agent parameters must be a JSON object.")
            if not query:
                raise ValueError("A retrieval query is required.")
            branch_id = str(
                parameters.get("knowledge_branch_id")
                or rag.default_branch_id()  # a squad's own knowledge branch, during its run
                or rag.selected_source_id()
            )
            top_k = int(parameters.get("top_k", 5))
            result = rag.search_knowledge(query, top_k, source_id=branch_id)
            payload = {
                "query": query,
                "knowledge_branch_id": result["knowledge_base_id"],
                "knowledge_branch_name": result["knowledge_base"],
                "results": [
                    item for item in result["results"]
                    if float(item["score"]) >= self.RAG_RELEVANCE_THRESHOLD
                ],
                "skipped_incompatible_chunks": result.get(
                    "skipped_incompatible_chunks", 0
                ),
            }
            status = "success" if payload["results"] else "nothing_found"
        except Exception as exc:
            payload["error"] = f"{type(exc).__name__}: {exc}"

        scratchpad.store_subagent_result(
            subagent_id=RAG_RETRIEVER_ID,
            task_type="rag_retrieval",
            status=status,
            payload=payload,
        )
        trace_context = telemetry_bus.current_context()
        if trace_context:
            trace_id, agent_id = trace_context
            telemetry_bus.log_event(
                trace_id, "SCRATCHPAD_HANDOFF", agent_id, "scratchpad",
                {
                    "status": status,
                    "subagent_id": RAG_RETRIEVER_ID,
                    "result_count": len(payload.get("results", [])),
                    "direction": "write",
                },
            )
        return json.dumps(
            {
                "subagent_id": RAG_RETRIEVER_ID,
                "status": status,
                "payload": payload,
            },
            ensure_ascii=False,
            indent=2,
        )


# --- Execution patterns (RAG squad and user-defined squads) ----------------------------

def _print_trace(message: str) -> None:
    """Print a trace line without failing on terminals that cannot encode box glyphs."""
    try:
        print(message, flush=True)
    except UnicodeEncodeError:
        print(message.encode("ascii", "replace").decode("ascii"), flush=True)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _result_count(scratchpad_entry: dict) -> int:
    payload = scratchpad_entry.get("payload")
    results = payload.get("results") if isinstance(payload, dict) else None
    return len(results) if isinstance(results, list) else int(bool(payload))


def _squad_for_request(request: OrchestrationRequest) -> str | None:
    if request.workflow_action != "all":
        raise ValueError("Plan, Build, Test, and Fix actions are only available for code-squad.")
    if request.squad_id:
        squad = squad_registry.get_squad(request.squad_id)
        if squad is None:
            raise ValueError(f"Unknown registered squad: {request.squad_id}")
        request.primary_agent = squad["primary_agent"]
        request.subagents = list(squad["subagents"])
        return request.squad_id
    return squad_registry.get_squad_id_for_primary_agent(request.primary_agent)


class _PatternRun:
    """Mutable state of one squad pattern run."""

    def __init__(self, request: OrchestrationRequest, squad_id: str | None):
        self.request = request
        self.trace_id = request.trace_id or ""
        self.squad_id = squad_id
        self.primary_id = request.primary_agent or ""
        self.members = list(request.subagents or [RAG_RETRIEVER_ID])
        self.steps: list[TraceStep] = []
        self.started = time.perf_counter()

    def add_step(
        self, agent_id: str, phase: str, status: str, details: str, error_reason: str | None = None
    ) -> None:
        self.steps.append(TraceStep(
            step_number=len(self.steps) + 1, agent_id=agent_id, phase=phase, status=status,
            details=details, error_reason=error_reason, timestamp=_now(),
        ))


class BasePattern(ABC):
    """Shared squad run lifecycle: members run (per pattern), scratchpad barrier, primary
    synthesis, then metrics, the saved result and RUN_COMPLETE."""

    name = "sequential"

    @abstractmethod
    def run_members(self, run: _PatternRun) -> tuple[str, dict[str, Any] | None]:
        """Run the squad members; returns extra synthesis context and an optional result payload."""

    @staticmethod
    def _run_scratchpad_context(
        trace_id: str, author: str | None = None, title: str = "result"
    ) -> str:
        run = squad_scratchpad.get(trace_id)
        if not run:
            raise RuntimeError(f"Squad scratchpad not found for run '{trace_id}'.")
        entry = next(
            (item for item in run["entries"]
             if item["title"] == title and (author is None or item["author"] == author)),
            None,
        )
        if entry is None:
            return ""
        return (
            "\n\nPrevious step handoff:\n"
            f"Agent: {entry['author']}\n"
            f"Title: {entry['title']}\n"
            f"Result:\n{entry['content'][:3000]}"
        )

    def execute(self, request: OrchestrationRequest) -> OrchestrationResponse:
        if request.squad_id == CODE_SQUAD_ID:
            return code_squad_pipeline.run(request)

        request.trace_id = request.trace_id or f"tr_{uuid.uuid4().hex}"
        run = _PatternRun(request, _squad_for_request(request))
        squad_scratchpad.begin(run.trace_id, run.squad_id or "unregistered", request.user_query)
        telemetry_bus.log_event(
            run.trace_id, "RUN_STARTED", "orchestrator", run.squad_id or run.primary_id or "orchestrator",
            {"squad_id": run.squad_id or "unregistered", "pattern": self.name},
        )
        _print_trace(
            f"\n\033[94m[ORCHESTRATION TRACE: {run.trace_id}]\033[0m Starting {self.name} pipeline."
        )
        extra_payload = None
        scratchpad_entry: dict[str, Any] = {}
        scratchpad_snapshot: dict[str, Any] = {}
        try:
            context, extra_payload = self.run_members(run)
            failed_step = next((step for step in run.steps if step.status == "ERROR"), None)
            if failed_step:
                status = "error"
                reason = failed_step.error_reason or failed_step.details
                final_answer = f"Workflow stopped at '{failed_step.agent_id}': {reason}"
            else:
                scratchpad_entry = subagent_runner.read_latest_subagent_scratchpad()
                scratchpad_snapshot = subagent_runner.read_scratchpad_snapshot()
                status = (
                    str(scratchpad_entry.get("status") or "success")
                    if scratchpad_entry
                    else "no_context_found"
                )
                if extra_payload and status == "no_context_found":
                    status = "success"
                telemetry_bus.log_event(
                    run.trace_id, "SCRATCHPAD_HANDOFF", "orchestrator", "scratchpad",
                    {
                        "status": status,
                        "subagent_id": scratchpad_entry.get("subagent_id", ""),
                        "result_count": _result_count(scratchpad_entry),
                        "direction": "read",
                    },
                )
                run.add_step(
                    "scratchpad", "SCRATCHPAD_BARRIER", status,
                    "Retrieved latest sub-agent payload from scratchpad",
                )
                if run.primary_id:
                    final_answer = self._synthesize(run, context)
                else:
                    final_answer = context or str(
                        scratchpad_entry.get("payload", {}).get("result", "")
                        if isinstance(scratchpad_entry.get("payload"), dict)
                        else scratchpad_entry.get("payload", "")
                    ) if scratchpad_entry else ""
                    run.add_step(
                        "orchestrator", "SKIP_SYNTHESIS", "SUCCESS",
                        "No lead agent; using last member's output as final answer.",
                    )
        except Exception as exc:
            status = "error"
            final_answer = f"Workflow failed: {exc}"
            squad_scratchpad.post(run.trace_id, "orchestrator", "note", "Workflow error", str(exc))
            scratchpad_entry, scratchpad_snapshot = {}, {}
            telemetry_bus.log_event(
                run.trace_id, "ERROR", "orchestrator", run.squad_id or run.primary_id or "orchestrator",
                {"error": final_answer, "status": "error"},
            )

        payload = scratchpad_entry.get("payload") if scratchpad_entry else None
        if extra_payload:
            payload = {**extra_payload, "scratchpad_payload": payload}
        return self._finish(run, status, final_answer, payload, scratchpad_snapshot)

    def _run_member(
        self, run: _PatternRun, member_id: str, previous_member: str | None = None
    ) -> tuple[str | None, Exception | None]:
        """Run one member turn with telemetry; never raises."""
        _print_trace(f" ├── Executing member '\033[93m{member_id}\033[0m'...")
        telemetry_bus.log_event(
            run.trace_id, "AGENT_MESSAGE", "orchestrator", member_id,
            {"summary": "Sub-agent phase started", "status": "running"},
        )
        request = run.request
        if member_id == RAG_RETRIEVER_ID:
            prompt = request.user_query
        else:
            prompt = (
                f"Task: {request.user_query}\n"
                f"Parameters: {json.dumps(request.parameters, ensure_ascii=False, default=str)}\n"
                "Work only on this assigned step. If a prior handoff is included, use its relevant "
                "information and add your step's result. Keep the handoff concise, and write it to "
                "the squad scratchpad with your agent ID and the title 'result'."
            )
        if previous_member:
            prompt += self._run_scratchpad_context(
                run.trace_id, author=previous_member, title="result"
            )
        try:
            output = subagent_runner.run_agent_turn(
                member_id, prompt, request.parameters, trace_id=run.trace_id
            )
            if not output or not output.strip():
                raise RuntimeError(f"Sub-agent '{member_id}' returned an empty result.")
        except Exception as exc:
            squad_scratchpad.post(run.trace_id, member_id, "note", "Member failed", str(exc))
            _print_trace(f" │   \033[91m[ERROR]\033[0m Member '{member_id}' failed: {exc}")
            telemetry_bus.log_event(
                run.trace_id, "ERROR", member_id, "orchestrator",
                {"error": f"Sub-agent '{member_id}' failed: {exc}", "status": "error"},
            )
            return None, exc
        run_data = squad_scratchpad.get(run.trace_id)
        has_result = bool(run_data) and any(
            entry["author"] == member_id and entry["title"] == "result"
            for entry in run_data["entries"]
        )
        if not has_result:
            squad_scratchpad.post(run.trace_id, member_id, "note", "result", output)
        telemetry_bus.log_event(
            run.trace_id, "AGENT_MESSAGE", member_id, "orchestrator",
            {"summary": "Sub-agent phase completed", "status": "success"},
        )
        return output, None

    @staticmethod
    def _record_member(run: _PatternRun, member_id: str, error: Exception | None) -> None:
        if error is None:
            run.add_step(member_id, "SUBAGENT_EXECUTION", "SUCCESS", f"Executed worker '{member_id}'")
        else:
            run.add_step(
                member_id, "SUBAGENT_EXECUTION", "ERROR",
                f"Sub-agent '{member_id}' raised an exception", error_reason=str(error),
            )

    def _synthesize(self, run: _PatternRun, context: str) -> str:
        telemetry_bus.log_event(
            run.trace_id, "AGENT_MESSAGE", "orchestrator", run.primary_id,
            {"summary": "Primary synthesis started", "status": "running"},
        )
        prompt = (
            f"User request: {run.request.user_query}\n"
            "Use the selected scratchpad handoffs below to produce the final answer in clear, "
            "user-facing prose. The orchestrator owns the workflow; do not delegate or start "
            "additional agent work."
        )
        if context:
            prompt += f"\n\n{context}"
        final_answer = subagent_runner.run_agent_turn(run.primary_id, prompt, trace_id=run.trace_id)
        squad_scratchpad.post(run.trace_id, run.primary_id, "summary", "Primary synthesis", final_answer)
        run.add_step(
            run.primary_id, "PRIMARY_SYNTHESIS", "SUCCESS",
            f"Primary agent '{run.primary_id}' completed response",
        )
        telemetry_bus.log_event(
            run.trace_id, "AGENT_MESSAGE", run.primary_id, "orchestrator",
            {"summary": "Primary synthesis completed", "status": "success"},
        )
        return final_answer

    def _finish(
        self, run: _PatternRun, status: str, final_answer: str, payload: Any,
        scratchpad_snapshot: dict[str, Any],
    ) -> OrchestrationResponse:
        duration_ms = int((time.perf_counter() - run.started) * 1000)
        if run.squad_id:
            squad_registry.record_squad_run(run.squad_id, status != "error", duration_ms)
        response = OrchestrationResponse(
            trace_id=run.trace_id,
            pattern=self.name,
            query=run.request.user_query,
            status=status,
            final_answer=final_answer,
            result_payload=payload,
            execution_trace=run.steps,
        )
        squad_scratchpad.finish(run.trace_id, status)
        # Save before RUN_COMPLETE so the client's result fetch never races a 404.
        run_results.save(
            run.trace_id,
            {
                **response.model_dump(),
                "squad_id": run.squad_id,
                "scratchpad_snapshot": scratchpad_snapshot,
                "agent_stats": summarize_agent_usage(telemetry_bus.get_trace_history(run.trace_id)),
            },
        )
        telemetry_bus.log_event(
            run.trace_id, "RUN_COMPLETE", "orchestrator", run.squad_id or run.primary_id or "orchestrator",
            {"status": status, "duration_ms": duration_ms},
        )
        telemetry_bus.finish_trace(run.trace_id)
        _print_trace(f" \033[94m[ORCHESTRATION TRACE: {run.trace_id}]\033[0m Pipeline complete.\n")
        return response


class SequentialPattern(BasePattern):
    """Executes squad members one after another to avoid local LLM hardware bottlenecks.
    Stops early if a member fails validation (missing expected scratchpad output)."""

    name = "sequential"

    _PROGRAMMATIC_STEPS = PROGRAMMATIC_SQUAD_STEPS

    def run_members(self, run: _PatternRun) -> tuple[str, dict[str, Any] | None]:
        previous_member = None
        for member_id in run.members:
            handler_name = self._PROGRAMMATIC_STEPS.get(member_id)
            if handler_name:
                method = getattr(self, handler_name, None)
                if method:
                    error = method(run)
                    self._record_member(run, member_id, error)
                    if error:
                        _print_trace(
                            f" │   \033[91m[PIPELINE STOPPED]\033[0m "
                            f"Programmatic step '{member_id}' failed — skipping remaining members."
                        )
                        break
                    previous_member = member_id
                    continue

            output, error = self._run_member(run, member_id, previous_member)
            self._record_member(run, member_id, error)
            if error:
                _print_trace(
                    f" │   \033[91m[PIPELINE STOPPED]\033[0m "
                    f"Member '{member_id}' raised an error — skipping remaining members."
                )
                break
            previous_member = member_id
        context = (
            self._run_scratchpad_context(run.trace_id, author=previous_member)
            if previous_member else ""
        )
        return context, None

    @staticmethod
    def _run_questionnaire_step(run: _PatternRun) -> Exception | None:
        """Read inquisitive's questions from the scratchpad, call ask_user_window,
        and write the combined result back. Fully programmatic — no LLM involved."""
        _print_trace(f" ├── Executing programmatic step '\033[93mquestionnaire\033[0m'...")
        try:
            sp = squad_scratchpad.get(run.trace_id)
            if not sp:
                raise RuntimeError("No squad scratchpad found.")

            questions_json = None
            for entry in sp.get("entries", []):
                if entry.get("author") == "inquisitive" and entry.get("title") == "questions":
                    raw = entry["content"]
                    questions_json = json.loads(raw) if isinstance(raw, str) else raw
                    break
            if not questions_json:
                raise RuntimeError("Inquisitive did not write questions to the scratchpad.")

            if isinstance(questions_json, list):
                if questions_json and isinstance(questions_json[0], dict):
                    questions_json = questions_json[0]
                else:
                    questions_json = {f"q{i+1}": str(q) for i, q in enumerate(questions_json)}

            if "questions" in questions_json and isinstance(questions_json["questions"], dict):
                questions_json = questions_json["questions"]

            from tools.promoted_tools import ask_user_window
            answer_raw = ask_user_window(json.dumps(questions_json, ensure_ascii=False))
            try:
                answer_data = json.loads(answer_raw)
            except (json.JSONDecodeError, TypeError):
                answer_data = {"status": "error", "message": "Could not parse questionnaire response."}

            result = {
                "questions": questions_json,
                "answers": answer_data.get("answers") if answer_data.get("status") == "success" else None,
                "status": answer_data.get("status", "unknown"),
            }

            squad_scratchpad.post(
                run.trace_id, "questionnaire", "note", "result",
                json.dumps(result, ensure_ascii=False),
            )
            _print_trace(
                f" │   \033[92m[QUESTIONNAIRE]\033[0m "
                f"Status: {result['status']}, answers collected."
            )

            if result["status"] != "success":
                raise RuntimeError(f"Questionnaire failed: {answer_data.get('message', 'unknown error')}")

            return None
        except Exception as exc:
            squad_scratchpad.post(run.trace_id, "questionnaire", "note", "Member failed", str(exc))
            _print_trace(f" │   \033[91m[QUESTIONNAIRE ERROR]\033[0m {exc}")
            return exc


# --- Lead-driven squads -------------------------------------------------------------------
# Each cycle the Lead returns Delegate or Finish as schema-enforced JSON. Novous validates the
# decision against the squad's pipeline, runs the chosen member, records everything in the squad
# scratchpad and repeats; after Finish the Lead writes the answer in a plain-text consolidation
# turn. Spec: orchestration/LEAD_ORCHESTRATION.md.

LEAD_START, LEAD_FINISH = "START", "FINISH"  # the pipeline terminals (squads.logic_squad_folders)
LEAD_DEFAULT_MODEL = "qwen2.5-coder:14b"
LEAD_DEFAULT_LIMITS = {"max_cycles": 8, "max_invalid_retries": 2, "lead_timeout_s": 120, "run_timeout_s": 1800}
LEAD_NODE_DEFAULTS = {"max_calls": 3, "timeout_s": 300}
LEAD_CAPS = {
    "objective": 2000, "latest": 3000, "earlier_each": 400, "earlier_total": 4000, "notes": 1500,
    "assessment": 600, "task": 2000, "expected_output": 1000, "note": 500,
    "final_each": 3000, "final_total": 12000, "task_notes": 4000,
}
LEAD_DECISION_FIELDS = ("assessment", "action", "agent", "task", "expected_output", "outcome", "note")
# Steps Novous runs itself in a Lead squad: no prompt and no tools; the Lead delegates to them like
# agents. The text is the role the Lead sees for them.
LEAD_NOVOUS_STEPS = {
    "questionnaire": "Novous step: asks the user the questions you write in the task (one per line) "
                     "in a pop-up and returns their answers",
    RAG_RETRIEVER_ID: "Novous step: searches the knowledge base with your task text as the query and "
                      "returns the matching passages",
    "save-file": "Novous step: saves the previous step's full result as a .txt file named from the user's "
                 "request and today's date; a short task such as 'Save the review' is enough",
    # The standalone steps in novous_steps/ (Build references, Check citations), by their own words.
    **{step_id: module.ROLE for step_id, module in novous_steps.STEPS.items()},
}
SAVE_FILE_STEP = "save-file"
# Steps that act on another step's work without making a new version of it: they look past each
# other to the last agent result (or the last version a rewrite step such as Build references made).
WORK_CHECK_STEPS = (SAVE_FILE_STEP, *novous_steps.ids_of_kind("check"))
# Where the Save to file step writes, inside the active file-manager folder.
SAVE_FILE_FOLDER = "squad_reports"
# Words left out of a saved report's name, so it is named after the topic of the request.
SAVE_FILE_FILLER = frozenset((
    "a", "an", "the", "on", "of", "about", "and", "for", "to", "in", "into", "with", "me", "my", "i", "you",
    "please", "write", "create", "make", "give", "can", "could", "would", "literature", "review",
))
# Tools that read the knowledge base; a member with any of them is told which branches exist.
KNOWLEDGE_TOOLS = ("search_knowledge_branch", "list_knowledge_branch_documents",
                   "read_knowledge_branch_document", "get_knowledge_catalog")
LEAD_MAX_QUESTIONS = 8
LEAD_DECISION_PROTOCOL = """## Decision protocol (added by Novous)
Each turn Novous gives you the squad's current state. Reply with one JSON object only.
1. In "assessment", review the latest result in two or three sentences: is it usable, and what is still missing?
2. Choose "action":
   - "delegate": give one allowed agent its next task. Set "agent" to an agent listed under Allowed next,
     write the instruction in "task", describe the result you need in "expected_output", and set "outcome" to "none".
   - "finish": stop the squad. Set "agent" to "none". Set "outcome" to "complete" only when Finish is allowed
     and the results meet the objective. Set it to "blocked" when the objective cannot be met with the
     available agents or limits.
3. Use "note" for anything you want to remember next turn; otherwise leave it empty.
Never claim work was done that no result shows."""
LEAD_CONSOLIDATION = """## Consolidation (added by Novous)
The squad has finished (outcome: {outcome}). Write the final answer for the user from the task results below,
in clear Markdown. Base every statement on those results. If the outcome is not "complete", say plainly what
is missing and why. Do not output JSON."""


class LeadDecisionRejected(ValueError):
    """A Lead decision Novous refused; its message goes back to the Lead."""


class LeadDecisionsExhausted(RuntimeError):
    """The Lead kept returning invalid decisions (run reason ``lead_invalid_decisions``)."""


class LeadRunCancelled(Exception):
    """The user cancelled a Lead run; raised at the next step boundary."""


def _lead_cap(text: Any, limit: int) -> str:
    value = str(text or "")
    return value if len(value) <= limit else value[:limit].rstrip() + " [truncated]"


def _one_line(text: Any, limit: int = 120) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _render_sections(sections: list[tuple[str, str]], heading: str = "# ") -> str:
    return "\n\n".join(f"{heading}{name}\n{text}" for name, text in sections)


class _LeadState:
    """Everything one Lead run tracks: pipeline position, task ledger, results, notes and limits."""

    def __init__(self, run: _PatternRun, squad: dict[str, Any], pipeline: dict[str, Any]):
        self.run = run
        self.objective = run.request.user_query
        self.lead = run.primary_id
        self.members = list(squad.get("subagents") or [])
        self.edges = [tuple(edge) for edge in pipeline["edges"]]
        self.nodes = {node["agent"]: node for node in pipeline["nodes"]}
        self.limits = {**LEAD_DEFAULT_LIMITS, **(pipeline.get("limits") or {})}
        # Micro agents from the diagram: {sub-agent: [micro id, ...], lead: [[id, id], ...]}.
        self.micro: dict[str, list] = dict(pipeline.get("micro") or {})
        self.squad_id = str(squad.get("id") or run.squad_id or "")
        self.position = LEAD_START
        self.tasks: list[dict[str, Any]] = []
        self.results: dict[str, str] = {}
        # Each finished task's own output, without the notes block results may add (what save-file writes).
        self.outputs: dict[str, str] = {}
        # The new version of the work a rewrite step (novous_steps, KIND "rewrite") made, by task id,
        # until _delegate stores it as that task's output.
        self.work_texts: dict[str, str] = {}
        self.notes: list[str] = []
        self.cycle = 0
        self.outcome = ""
        self.started = time.monotonic()
        self.deadline = self.started + float(self.limits["run_timeout_s"])
        self.final_failed = False  # consolidation did not produce the Lead's answer
        self.previous_sections: dict[str, str] = {}
        self.knowledge_branch = str(squad.get("knowledge_branch") or "")
        self.squad_objective = str(squad.get("objective") or "")  # squad.json's objective (save-file reads it)
        self.knowledge_text: str | None = None  # the branches, listed once per run (knowledge_section)

        meta, body = subagent_runner.load_agent(self.lead)
        profile = subagent_runner._build_profile(self.lead, meta, body)
        self.lead_prompt = profile.system_prompt
        self.lead_model = profile.model or LEAD_DEFAULT_MODEL
        self.lead_num_ctx = model_profiles.effective(self.lead_model)["num_ctx"]
        self.roles: dict[str, str] = {}
        self.tools: dict[str, list[str]] = {}
        self.member_prompts: dict[str, str] = {}
        self.member_models: dict[str, str] = {}
        # The reminder run_agent_turn appends to each member's message, shown in its context snapshot.
        self.reminders: dict[str, str] = {}
        # Members with skills: {agent: [skill ids]} (squad_skills component). When the run starts the user
        # picks its output folder and types the path of the assets the agents build with, in two windows.
        self.skills: dict[str, list[str]] = {}
        self.output_folder = ""
        self.assets_folder = ""
        for agent in self.members:
            if agent in LEAD_NOVOUS_STEPS:
                self.roles[agent], self.tools[agent] = LEAD_NOVOUS_STEPS[agent], []
                continue
            if agent in PROGRAMMATIC_SQUAD_STEPS:
                self.roles[agent], self.tools[agent] = "programmatic step run by Novous", []
                continue
            meta, body = subagent_runner.load_agent(agent)
            self.roles[agent] = _one_line(meta.get("description") or meta.get("name") or "", 160)
            self.tools[agent] = [str(tool) for tool in meta.get("tools") or []]
            member = subagent_runner._build_profile(agent, meta, body)
            self.member_prompts[agent] = member.system_prompt + SQUAD_RUN_CONSTRAINT
            self.member_models[agent] = member.model or LEAD_DEFAULT_MODEL
            if member.extras.get("remind_every_turn") and member.extras.get("tool_reminder"):
                self.reminders[agent] = str(member.extras["tool_reminder"])
            if member.extras.get("skills") and "run_skill" in member.tools:
                self.skills[agent] = list(member.extras["skills"])
        # Members that choose the run's project folder themselves (choose_project_folder): the windows at the
        # start of the run are skipped, and skill commands wait until that folder is chosen.
        self.folder_choosers = [agent for agent in self.members if "choose_project_folder" in self.tools.get(agent, [])]

    def max_calls(self, agent: str) -> int:
        return int(self.nodes.get(agent, {}).get("max_calls") or LEAD_NODE_DEFAULTS["max_calls"])

    def calls(self, agent: str) -> int:
        return sum(1 for task in self.tasks if task["agent"] == agent)

    def successors(self) -> list[str]:
        return [target for source, target in self.edges if source == self.position and target != LEAD_FINISH]

    def allowed_next(self) -> list[str]:
        return [agent for agent in self.successors() if self.calls(agent) < self.max_calls(agent)]

    def finish_allowed(self) -> bool:
        return (self.position, LEAD_FINISH) in self.edges

    def finished(self) -> list[dict[str, Any]]:
        return [task for task in self.tasks if task["status"] != "running"]

    def last_success(self) -> dict[str, Any] | None:
        return next((task for task in reversed(self.tasks) if task["status"] == "done"), None)

    def elapsed(self) -> float:
        return time.monotonic() - self.started


class LeadPattern(BasePattern):
    """Lead-driven squad run: the Lead decides each next step inside the pipeline; Novous injects
    the context, validates and executes each decision, and keeps the ledger."""

    name = "lead"

    def run_members(self, run: _PatternRun) -> tuple[str, dict[str, Any] | None]:
        raise NotImplementedError("Lead squads run their own decision cycle; see execute().")

    @staticmethod
    def pipeline_for(squad: dict[str, Any]) -> dict[str, Any]:
        """The squad's stored pipeline (or the linear one derived from its members), validated."""
        from squads.logic_squad_folders import derive_linear_pipeline, normalize_pipeline, validate_pipeline

        if not squad.get("primary_agent"):
            raise ValueError("A Lead squad needs a lead agent.")
        members = list(squad.get("subagents") or [])
        raw = squad.get("pipeline")
        pipeline = normalize_pipeline(raw) if isinstance(raw, dict) else derive_linear_pipeline(members)
        errors = validate_pipeline(pipeline, squad["primary_agent"], members)
        if errors:
            raise ValueError("The squad's pipeline is invalid: " + "; ".join(errors))
        return pipeline

    # --- Run lifecycle ---------------------------------------------------------------

    def execute(self, request: OrchestrationRequest) -> OrchestrationResponse:
        request.trace_id = request.trace_id or f"tr_{uuid.uuid4().hex}"
        run = _PatternRun(request, _squad_for_request(request))
        squad_scratchpad.begin(run.trace_id, run.squad_id or "unregistered", request.user_query)
        telemetry_bus.log_event(
            run.trace_id, "RUN_STARTED", "orchestrator", run.squad_id or run.primary_id or "orchestrator",
            {"squad_id": run.squad_id or "unregistered", "pattern": self.name},
        )
        _print_trace(f"\n\033[94m[ORCHESTRATION TRACE: {run.trace_id}]\033[0m Starting lead pipeline.")
        state: _LeadState | None = None
        try:
            squad = squad_registry.get_squad(run.squad_id) if run.squad_id else None
            if squad is None:
                raise ValueError("A Lead run needs a registered squad.")
            state = _LeadState(run, squad, self.pipeline_for(squad))
            if any(isinstance(entry, str) for entries in state.micro.values() for entry in entries):
                ACTIVE_MICRO[run.trace_id] = {"squad_id": state.squad_id, "micro": state.micro, "asked": {},
                                              "task": {}, "evidence_at": {}}
            stopped = ""
            skills_host.set_parameters(run.trace_id, run.request.parameters or {})
            if state.skills or self._micro_agents_run_skills(state):
                if state.folder_choosers:
                    skills_host.defer_folders(run.trace_id, SkillsHost.squad_key(state.squad_id),
                                              f"the squad {state.squad_id}", run.request.parameters or {},
                                              state.folder_choosers)
                else:
                    stopped = self._choose_folders(state)
            if stopped:
                status, final_answer = "cancelled", stopped
            else:
                status, final_answer = self._run_cycles(state)
        except LeadDecisionsExhausted as exc:
            status, final_answer = "error", f"Workflow stopped (lead_invalid_decisions): {exc}"
            self._record_failure(run, final_answer)
        except Exception as exc:
            status, final_answer = "error", f"Workflow failed: {exc}"
            self._record_failure(run, final_answer)
        payload = {
            "ledger": [dict(task) for task in state.tasks] if state else [],
            "position": state.position if state else LEAD_START,
            "outcome": state.outcome if state else "",
            "cycles": state.cycle if state else 0,
        }
        chosen = skills_host.folders_for(run.trace_id)
        if chosen is not None:
            payload["output_folder"] = chosen.output
            payload["assets_folder"] = chosen.assets
        ACTIVE_MICRO.pop(run.trace_id, None)
        skills_host.end_run(run.trace_id)
        return self._finish(run, status, final_answer, payload, {})

    @staticmethod
    def _micro_agents_run_skills(state: _LeadState) -> bool:
        """Whether any micro agent attached to a member runs skill commands (a worker or a tester)."""
        attached = {entry for entries in state.micro.values() for entry in entries if isinstance(entry, str)}
        if not attached:
            return False
        defs = micro_host.definitions(state.squad_id or None)
        return any(getattr(defs.get(micro_id), "skills", None) for micro_id in attached)

    @staticmethod
    def _choose_folders(state: _LeadState) -> str:
        """Before any agent works, in two windows on the user's PC: where this run's output goes, then the
        path of the assets the agents build with (prefilled with the squad's last one; none is allowed).
        A scripted run (a test, a repeated validation run) can give "output_folder" and "assets_folder"
        with the run instead. Returns the run's final answer when the user gave no answer, else ""."""
        run = state.run
        folders, message = skills_host.choose_folders(SkillsHost.squad_key(state.squad_id),
                                                      f"the squad {state.squad_id}", run.request.parameters or {})
        if folders is None:
            squad_scratchpad.post(run.trace_id, "orchestrator", "note", "No run folders", message)
            run.add_step("orchestrator", "RUN_FOLDERS", "ERROR", "The run's folders were not given.", error_reason=message)
            return f"{RUN_STOPPED_NO_FOLDERS} its folders were not given: {message}"
        state.output_folder, state.assets_folder = folders.output, folders.assets
        skills_host.start_run(run.trace_id, folders)
        squad_scratchpad.post(run.trace_id, "orchestrator", "note", "Run folders",
                              f"The skill commands write this run's output to:\n{folders.output}\n\n"
                              f"Assets the agents build with: {folders.assets or 'none'}")
        run.add_step("orchestrator", "RUN_FOLDERS", "SUCCESS",
                     f"Output folder: {folders.output}; assets: {folders.assets or 'none'}")
        return ""

    @staticmethod
    def _record_failure(run: _PatternRun, message: str) -> None:
        squad_scratchpad.post(run.trace_id, "orchestrator", "note", "Workflow error", message)
        run.add_step("orchestrator", "LEAD_RUN", "ERROR", "Lead run stopped", error_reason=message)
        telemetry_bus.log_event(
            run.trace_id, "ERROR", "orchestrator", run.squad_id or run.primary_id or "orchestrator",
            {"error": message, "status": "error"},
        )

    def _run_cycles(self, state: _LeadState) -> tuple[str, str]:
        limits = state.limits
        try:
            while True:
                self._check_cancel(state)
                reason = (
                    "max_cycles" if state.cycle >= limits["max_cycles"]
                    else "run_timeout_s" if state.elapsed() >= limits["run_timeout_s"] else ""
                )
                if reason:
                    state.outcome = "limit_reached"
                    state.run.add_step("orchestrator", "LIMIT_REACHED", "SUCCESS", f"Limit {reason} reached; consolidating.")
                    break
                state.cycle += 1
                decision = self._decide(state)
                if decision["action"] == "finish":
                    state.outcome = decision["outcome"]
                    break
                self._delegate(state, decision)
            self._check_cancel(state)
        except LeadRunCancelled:
            return self._cancelled(state)
        final_answer = self._consolidate(state)
        complete = state.outcome == "complete" and not state.final_failed
        return ("success" if complete else "incomplete"), final_answer

    @staticmethod
    def _check_cancel(state: _LeadState) -> None:
        if codebuilder_run_state.is_cancelled(state.run.trace_id):
            raise LeadRunCancelled()

    @staticmethod
    def _cancelled(state: _LeadState) -> tuple[str, str]:
        state.outcome = "cancelled"
        state.run.add_step("orchestrator", "CANCELLED", "SUCCESS", "Run cancelled by the user.")
        squad_scratchpad.post(state.run.trace_id, "orchestrator", "note", "Run cancelled", "Cancelled by the user.")
        return "cancelled", "The run was cancelled."

    # --- Lead decisions --------------------------------------------------------------

    def _decide(self, state: _LeadState) -> dict[str, str]:
        run = state.run
        sections = self._cycle_sections(state)
        system = f"{state.lead_prompt}\n\n{LEAD_DECISION_PROTOCOL}"
        self._post_context(state, agent=state.lead, title=f"C{state.cycle} lead context", task_id="",
                           system=system, sections=sections, model=state.lead_model,
                           num_ctx=state.lead_num_ctx, track_changes=True, tools=0)
        telemetry_bus.log_event(run.trace_id, "AGENT_MESSAGE", "orchestrator", state.lead,
                                {"summary": f"Lead decision C{state.cycle}", "status": "running"})
        messages = [{"role": "system", "content": system}, {"role": "user", "content": _render_sections(sections)}]
        attempts = int(state.limits["max_invalid_retries"]) + 1
        timeout = float(state.limits["lead_timeout_s"])
        problem = ""
        for attempt in range(1, attempts + 1):
            self._check_cancel(state)
            try:
                reply, measured = self._chat(state, messages, self.decision_schema(state),
                                             timeout=timeout, round_index=attempt)
            except TimeoutError:
                # A decision that does not arrive in time counts as an invalid one.
                problem = f"no decision arrived within {timeout:.0f} s (lead_timeout_s)."
                self._record_decision(state, attempt, "", None, problem, None, timed_out=True)
                continue
            try:
                decision = self.validate_decision(state, reply)
            except LeadDecisionRejected as exc:
                problem = str(exc)
                self._record_decision(state, attempt, reply, None, problem, measured)
                messages += [
                    {"role": "assistant", "content": reply},
                    {"role": "user", "content": self.rejection_message(state, problem)},
                ]
                continue
            self._record_decision(state, attempt, reply, decision, "", measured)
            if decision["note"]:
                state.notes.append(f"C{state.cycle}: {decision['note']}")
            return decision
        raise LeadDecisionsExhausted(
            f"The Lead did not return a valid decision in {attempts} attempt(s). Last problem: {problem}"
        )

    @staticmethod
    def decision_schema(state: _LeadState) -> dict[str, Any]:
        """The JSON schema for this cycle: only the allowed next agents, and Finish (complete)
        only where the pipeline reaches FINISH from the current position."""
        allowed = state.allowed_next()
        return {
            "type": "object",
            "properties": {
                "assessment": {"type": "string"},
                "action": {"type": "string", "enum": ["delegate", "finish"] if allowed else ["finish"]},
                "agent": {"type": "string", "enum": [*allowed, "none"]},
                "task": {"type": "string"},
                "expected_output": {"type": "string"},
                "outcome": {"type": "string",
                            "enum": ["none", "complete", "blocked"] if state.finish_allowed() else ["none", "blocked"]},
                "note": {"type": "string"},
            },
            "required": list(LEAD_DECISION_FIELDS),
        }

    @staticmethod
    def validate_decision(state: _LeadState, reply: str) -> dict[str, str]:
        """Check one reply against the decision rules; raises LeadDecisionRejected with the reason."""
        try:
            data = json.loads(reply)
        except (TypeError, json.JSONDecodeError):
            raise LeadDecisionRejected("your reply was not one JSON object.") from None
        if not isinstance(data, dict):
            raise LeadDecisionRejected("your reply was not one JSON object.")
        missing = [field for field in LEAD_DECISION_FIELDS if not isinstance(data.get(field), str)]
        if missing:
            raise LeadDecisionRejected(f"these fields are missing or not text: {', '.join(missing)}.")
        action, agent, outcome = (data[key].strip() for key in ("action", "agent", "outcome"))
        task = data["task"].strip()
        if action not in ("delegate", "finish"):
            raise LeadDecisionRejected(f'"action" must be "delegate" or "finish", not "{action}".')
        if outcome not in ("none", "complete", "blocked"):
            raise LeadDecisionRejected(f'"outcome" must be "none", "complete" or "blocked", not "{outcome}".')
        if action == "delegate":
            if outcome != "none":
                raise LeadDecisionRejected('a delegation must set "outcome" to "none".')
            if agent not in state.allowed_next():
                if agent in state.successors():
                    raise LeadDecisionRejected(f'"{agent}" has reached its call limit ({state.max_calls(agent)}).')
                raise LeadDecisionRejected(f'"{agent}" is not an allowed next step after "{state.position}".')
            if not task:
                raise LeadDecisionRejected('"task" is empty; say what the agent should do.')
            if len(task) > LEAD_CAPS["task"]:
                raise LeadDecisionRejected(f'"task" is longer than {LEAD_CAPS["task"]} characters.')
            normalized = " ".join(task.lower().split())
            repeat = next((done for done in state.tasks if done["agent"] == agent and done["status"] == "done"
                           and " ".join(done["task"].lower().split()) == normalized), None)
            if repeat:
                raise LeadDecisionRejected(
                    f"{repeat['id']} already gave {agent} this exact task and it succeeded; give a different task or move on."
                )
        else:
            if agent != "none":
                raise LeadDecisionRejected('a finish must set "agent" to "none".')
            if outcome == "none":
                raise LeadDecisionRejected('a finish must set "outcome" to "complete" or "blocked".')
            if outcome == "complete" and not state.finish_allowed():
                raise LeadDecisionRejected(f'Finish (complete) is not allowed after "{state.position}".')
        return {
            "assessment": _lead_cap(data["assessment"].strip(), LEAD_CAPS["assessment"]),
            "action": action,
            "agent": agent,
            "task": task if action == "delegate" else "",
            "expected_output": _lead_cap(data["expected_output"].strip(), LEAD_CAPS["expected_output"])
            if action == "delegate" else "",
            "outcome": outcome,
            "note": _lead_cap(data["note"].strip(), LEAD_CAPS["note"]),
        }

    @staticmethod
    def rejection_message(state: _LeadState, problem: str) -> str:
        allowed = state.allowed_next()
        finish = ("Finish (complete) is allowed here." if state.finish_allowed()
                  else "Finish (complete) is not allowed here; finish (blocked) is.")
        return (f"Your decision was rejected: {problem}\n"
                f"Allowed next: {', '.join(allowed) if allowed else 'none'}. {finish}\n"
                "Reply again with one corrected JSON object.")

    @staticmethod
    def _record_decision(state: _LeadState, attempt: int, reply: str, decision: dict[str, str] | None,
                         problem: str, measured: int | None, timed_out: bool = False) -> None:
        run, valid = state.run, decision is not None
        if valid:
            shown = decision
        elif timed_out:
            shown = {"timed_out": True}
        else:
            try:
                parsed = json.loads(reply)
            except (TypeError, json.JSONDecodeError):
                parsed = None
            shown = parsed if isinstance(parsed, dict) else {"raw": _lead_cap(reply, 2000)}
        content = {"cycle": state.cycle, "attempt": attempt, "decision": shown, "valid": valid,
                   "error": problem, "measured_prompt_tokens": measured}
        squad_scratchpad.post(run.trace_id, state.lead, "decision",
                              f"C{state.cycle} decision" + ("" if valid else " rejected"),
                              json.dumps(content, ensure_ascii=False, indent=2))
        action = str(shown.get("action") or "")
        target = str(shown.get("agent") or "")
        summary = (f"C{state.cycle}: delegate -> {target}" if action == "delegate"
                   else f"C{state.cycle}: finish ({shown.get('outcome')})" if action == "finish"
                   else f"C{state.cycle}: decision timed out" if timed_out
                   else f"C{state.cycle}: unreadable decision")
        run.add_step(state.lead, "LEAD_DECISION" if valid else "DECISION_REJECTED",
                     "SUCCESS" if valid else "TIMED_OUT" if timed_out else "REJECTED", summary,
                     error_reason=problem or None)
        telemetry_bus.log_event(run.trace_id, "LEAD_DECISION", state.lead, "orchestrator", {
            "cycle": state.cycle, "action": action, "agent_id": target if action == "delegate" else state.lead,
            "status": "success" if valid else "timed_out" if timed_out else "rejected",
        })

    def _cycle_sections(self, state: _LeadState) -> list[tuple[str, str]]:
        allowed = state.allowed_next()
        last = state.last_success()
        if state.position == LEAD_START:
            last_label = "none yet (START)"
        else:
            last_label = f"{state.position} ({last['id']})" if last else state.position
        lines = [f"Last completed step: {last_label}"]
        if allowed:
            lines.append("Allowed next:")
            for agent in allowed:
                rework = " (rework)" if any(task["agent"] == agent and task["status"] == "done" for task in state.tasks) else ""
                lines.append(f"- {agent}: {state.roles.get(agent) or 'no description'}{rework}")
        else:
            lines.append("Allowed next: none.")
        capped = [agent for agent in state.successors() if agent not in allowed]
        if capped:
            lines.append(f"At their call limit: {', '.join(capped)}.")
        lines.append("Finish (complete): allowed from here. Finish (blocked): allowed." if state.finish_allowed()
                     else "Finish (complete): not allowed from here. Finish (blocked): allowed.")

        table = ["| agent | role | tools | calls | last status |"]
        for agent in state.members:
            mine = [task for task in state.tasks if task["agent"] == agent]
            table.append(f"| {agent} | {state.roles.get(agent) or '-'} | {', '.join(state.tools.get(agent) or []) or '(none)'} "
                         f"| {len(mine)}/{state.max_calls(agent)} | {mine[-1]['status'] if mine else '-'} |")

        ledger = [f"{task['id']} {task['agent']} - {task['status']} - {_one_line(task['task'])}" for task in state.tasks]
        finished = state.finished()
        latest = finished[-1] if finished else None
        latest_text = (f"{latest['id']} {latest['agent']} ({latest['status']}):\n"
                       f"{_lead_cap(state.results.get(latest['id']), LEAD_CAPS['latest'])}") if latest else "(no results yet)"
        earlier, budget = [], LEAD_CAPS["earlier_total"]
        for task in reversed(finished[:-1]):
            line = f"{task['id']} {task['agent']} ({task['status']}): {_one_line(state.results.get(task['id']), LEAD_CAPS['earlier_each'])}"
            if len(line) > budget:
                break
            earlier.append(line)
            budget -= len(line)
        notes = "\n".join(state.notes)
        if len(notes) > LEAD_CAPS["notes"]:
            notes = "[earlier notes truncated] " + notes[-LEAD_CAPS["notes"]:]
        elapsed, timeout = int(state.elapsed() // 60), int(state.limits["run_timeout_s"] // 60)
        return [
            ("Objective", _lead_cap(state.objective, LEAD_CAPS["objective"])),
            ("Pipeline position", "\n".join(lines)),
            ("Squad agents", "\n".join(table)),
            ("Task ledger", "\n".join(ledger) or "(no tasks yet)"),
            ("Latest result", latest_text),
            ("Earlier results", "\n".join(earlier) or "(none)"),
            ("Lead notes", notes or "(none)"),
            ("Limits", f"Cycle {state.cycle} of {state.limits['max_cycles']} · {elapsed} min of {timeout} min"),
        ]

    @classmethod
    def _chat(cls, state: _LeadState, messages: list[dict[str, str]], schema: dict[str, Any] | None = None,
              *, timeout: float | None = None, round_index: int = 1) -> tuple[str, int | None]:
        """One Lead model call, without tools; ``schema`` enforces the decision JSON. ``timeout``
        bounds the call and raises TimeoutError."""
        kwargs: dict[str, Any] = {"model": state.lead_model, "messages": messages,
                                  "options": {"num_ctx": state.lead_num_ctx}}
        if schema is not None:
            kwargs["format"] = schema
        if timeout is not None:
            kwargs["timeout"] = timeout
        with telemetry_bus.agent_context(state.run.trace_id, state.lead):
            result = serialized_ollama_chat(**kwargs)
        message = context_window.read_field(result, "message")
        text = str(context_window.read_field(message, "content") or "").strip()
        prompt = context_window.read_field(result, "prompt_eval_count")
        telemetry_bus.log_event(state.run.trace_id, "AGENT_USAGE", state.lead, "orchestrator", stream_usage_data(
            state.lead, state.lead_model, state.lead_num_ctx, prompt, context_window.read_field(result, "eval_count"),
        ))
        cls._context_usage(state, state.lead, "", round_index,
                           int(prompt) if prompt else context_window.estimate_request(messages, ""),
                           state.lead_num_ctx)
        return text, prompt

    @staticmethod
    def _context_usage(state: _LeadState, agent: str, task_id: str, round_index: int,
                       tokens: int, num_ctx: int) -> None:
        """CONTEXT_USAGE: how full one model call's window was (counts only; the live gauge)."""
        data: dict[str, Any] = {"agent_id": agent, "round": round_index, "estimated_tokens": tokens,
                                "num_ctx": num_ctx, "percent": round(tokens / num_ctx * 100, 1) if num_ctx else 0.0}
        if task_id:
            data["task_id"] = task_id
        telemetry_bus.log_event(state.run.trace_id, "CONTEXT_USAGE", agent, "orchestrator", data)

    # --- Context entries (what each model call was given) ------------------------------

    @staticmethod
    def _post_context(state: _LeadState, *, agent: str, title: str, task_id: str, system: str,
                      sections: list[tuple[str, str]], model: str, num_ctx: int, track_changes: bool,
                      tools: int | None) -> None:
        reserve = int(model_profiles.effective(model)["reply_reserve"])
        rows = []
        for name, text in sections:
            changed = track_changes and state.previous_sections.get(name) != text
            rows.append({"name": name, "text": text, "changed": bool(changed),
                         "tokens": context_window.estimate_tokens(f"# {name}\n{text}")})
        if track_changes:
            state.previous_sections = dict(sections)
        system_tokens = context_window.estimate_tokens(system) + context_window.MESSAGE_OVERHEAD
        context_tokens = sum(row["tokens"] for row in rows) + context_window.MESSAGE_OVERHEAD
        used = system_tokens + context_tokens + (tools or 0) + reserve
        content: dict[str, Any] = {
            "cycle": state.cycle, "task_id": task_id, "agent": agent, "model": model, "num_ctx": num_ctx,
            "estimated_tokens": system_tokens + context_tokens + (tools or 0),
            "percent": round(used / num_ctx * 100, 1) if num_ctx else 0.0,
            "segments": {"system": system_tokens, "context": context_tokens, "tools": tools,
                         "reply_reserve": reserve, "free": max(0, num_ctx - used)},
            "system_prompt": system,
            "sections": rows,
        }
        text = json.dumps(content, ensure_ascii=False)
        if len(text) > squad_scratchpad.MAX_CONTENT_CHARS:
            content["truncated"] = True
            content["system_prompt"] = _lead_cap(system, 2000)
            for row in rows:
                row["text"] = _lead_cap(row["text"], 1500)
            text = json.dumps(content, ensure_ascii=False)
        squad_scratchpad.post(state.run.trace_id, agent, "context", title, text)

    # --- Delegation -------------------------------------------------------------------

    def _delegate(self, state: _LeadState, decision: dict[str, str]) -> None:
        run, agent = state.run, decision["agent"]
        previous = state.last_success()
        task = {
            "id": f"T{len(state.tasks) + 1}", "cycle": state.cycle, "agent": agent,
            "task": decision["task"], "expected_output": decision["expected_output"], "status": "running",
            "started_at": _now(), "ended_at": "", "result_entry_id": "", "error": "",
        }
        state.tasks.append(task)
        task_entry = squad_scratchpad.post(run.trace_id, "orchestrator", "task", f"{task['id']} task -> {agent}",
                                           f"{task['task']}\n\nExpected output:\n{task['expected_output'] or 'Not specified.'}")
        self._task_event(state, task)
        output, error = self._run_task(state, task, previous)
        notes = self._task_notes(run.trace_id, agent, int(task_entry.get("seq") or 0), output or "")
        task["ended_at"] = _now()
        if error is None:
            task["status"], text = "done", output
            # A rewrite step's own output is the new version of the work; the Lead reads its message too.
            state.outputs[task["id"]] = state.work_texts.pop(task["id"], str(output))
            state.position = agent
            if task.get("verified"):
                text = f"{text}\n\nVerified by micro agents (quoted from the tool results):\n" + "\n".join(
                    f"- {line}" for line in task["verified"])
        elif isinstance(error, AgentTurnStopped):
            # Stopped at a round boundary: out of time (timeout_s or the run deadline) or cancelled.
            task["status"], task["error"] = error.reason, str(error)
            text = f"{'Timed out' if error.reason == 'timed_out' else 'Cancelled'}: {error}"
            if error.partial:
                squad_scratchpad.post(run.trace_id, agent, "note", f"{task['id']} partial output", error.partial)
        else:
            task["status"], task["error"] = "failed", str(error)
            text = f"Failed: {error}"
            if novous_steps.get(agent):
                # The step ran and found problems: from here the Lead can send the writer back.
                state.position = agent
        if task.get("skill_results"):
            text = (f"{text}\n\nSkill results (run by Novous; each command's own RESULT line):\n"
                    + "\n".join(f"- {line}" for line in task["skill_results"]))
        if notes:
            # What the member put in notes is part of its work: the Lead and the final answer see it too.
            text = f"{text}\n\nNotes saved during this task:\n{notes}"
        state.results[task["id"]] = text
        entry = squad_scratchpad.post(run.trace_id, agent, "result", f"{task['id']} result ({task['status']})", text)
        task["result_entry_id"] = entry["id"]
        run.add_step(agent, "SUBAGENT_EXECUTION", "SUCCESS" if error is None else "ERROR",
                     f"{task['id']}: {agent}", error_reason=task["error"] or None)
        self._task_event(state, task)

    def _run_task(self, state: _LeadState, task: dict[str, Any],
                  previous: dict[str, Any] | None) -> tuple[str | None, Exception | None]:
        run, agent = state.run, task["agent"]
        if agent == "questionnaire":
            return self._ask_user(state, task, previous)
        if agent == RAG_RETRIEVER_ID:
            return self._search_knowledge(state, task)
        if agent == SAVE_FILE_STEP:
            return self._save_file(state, previous, task)
        if novous_steps.get(agent):
            return self._run_novous_step(state, task)
        handler = PROGRAMMATIC_SQUAD_STEPS.get(agent)
        if handler:
            error = getattr(SequentialPattern, handler)(run)
            if error:
                return None, error
            entries = (squad_scratchpad.get(run.trace_id, author=agent) or {}).get("entries", [])
            return next((entry["content"] for entry in entries if entry["title"] == "result"), "Done."), None
        sections = self.member_sections(state, task, previous)
        prompt = task["task"] if agent == RAG_RETRIEVER_ID else _render_sections(sections, heading="")
        model = state.member_models[agent]
        # The snapshot shows the reminder run_agent_turn adds to the end of the message, so it can be checked.
        shown = sections + ([("Reminder (added to the end of the message)", state.reminders[agent])]
                            if agent in state.reminders else [])
        self._post_context(state, agent=agent, title=f"{task['id']} member context", task_id=task["id"],
                           system=state.member_prompts[agent], sections=shown, model=model,
                           num_ctx=model_profiles.effective(model)["num_ctx"], track_changes=False, tools=None)
        timeout_s = float(state.nodes.get(agent, {}).get("timeout_s") or LEAD_NODE_DEFAULTS["timeout_s"])
        trace_id = run.trace_id

        def report(info: dict[str, Any]) -> None:
            self._context_usage(state, agent, task["id"], int(info["round"]),
                                int(info["estimated_tokens"]), int(info["num_ctx"]))

        evidence_before = len(tool_results(trace_id))
        if trace_id in ACTIVE_MICRO:
            ACTIVE_MICRO[trace_id]["task"][agent] = task["id"]
            ACTIVE_MICRO[trace_id]["evidence_at"][agent] = evidence_before
        try:
            with rag.default_branch(state.knowledge_branch):  # the squad's branch, when it has one
                output = subagent_runner.run_agent_turn(
                    agent, prompt, run.request.parameters, trace_id=trace_id,
                    should_stop=lambda: codebuilder_run_state.is_cancelled(trace_id),
                    deadline=min(time.monotonic() + timeout_s, state.deadline),
                    on_round=report,
                )
        except Exception as exc:
            return None, exc
        if not str(output or "").strip():
            return None, RuntimeError(f"Sub-agent '{agent}' returned an empty result.")
        turn_results = list(tool_results(trace_id)[evidence_before:])
        # What the member's skill commands really printed: the Lead sees it under the result, failed or not.
        calls = skill_calls(turn_results)
        if calls:
            task["skill_results"] = [
                f"{call.get('command') or '?'} -> {call.get('status') or '?'}: "
                f"{call.get('result') or call.get('problem') or '(no RESULT line)'}" for call in calls]
        # Not results: the Lead sees the real reason, and micro agents have no success claim to check.
        if str(output).strip() == ROUNDS_EXHAUSTED_REPLY:
            return None, MemberOutOfRounds(
                f"{agent} used all of its tool rounds ({len(turn_results)} tool calls) without writing a result; "
                "whatever it did is unverified.")
        if state.skills.get(agent) or calls:
            # A member with skills may quote only RESULT lines its commands printed in this task. Checked
            # before BLOCKED, so a BLOCKED reply quoting a line no command printed fails with that reason
            # instead of the invented words.
            problems = squad_skills.reply_problems(str(output), [str(call.get("result") or "") for call in calls])
            if problems:
                return None, MemberMisreportedSkill(" ".join(problems) + " The reply was discarded; the lines its "
                                                    "skill commands really printed are listed below.")
        if MEMBER_BLOCKED_RE.match(str(output)):
            return None, MemberBlocked(_lead_cap(str(output).strip(), LEAD_CAPS["latest"]))
        return self._run_micro_agents(state, task, str(output), turn_results)

    # --- Micro agents (micro_agents component): a sub-agent's group and the Lead's pairs ----

    def _run_micro_agents(self, state: _LeadState, task: dict[str, Any], output: str,
                          turn: list) -> tuple[str | None, Exception | None]:
        """After a sub-agent's turn: its micro agents run in parallel on the result. A checker's fail
        fails the task with the exact reasons (the Lead can send the sub-agent back; it is shown
        them); an editor's checked edit becomes the work. Then the Lead's micro pairs run on the
        result, and both answers go into the Lead's notes."""
        agent, run = task["agent"], state.run
        attached = [entry for entry in state.micro.get(agent, []) if isinstance(entry, str)]
        pairs = [entry for entry in state.micro.get(state.lead, []) if isinstance(entry, list) and len(entry) == 2]
        if not attached and not pairs:
            return output, None
        defs = micro_host.definitions(state.squad_id or None)
        known = micro_host.known_tools()
        host = micro_host.for_run(run.trace_id, agent, turn)  # micro tools see this turn and the run
        turn_results = [(result.tool, result.content) for result in turn]
        if attached:
            missing = [micro_id for micro_id in attached if micro_id not in defs]
            group = micro_agents.run_group([defs[m] for m in attached if m in defs], host, output, task["task"],
                                           turn_results, known)
            for result in group.results:
                lines = [f"{item['label']}: {item['status']}"
                         + (f" — {item.get('reason')}" if item.get("reason") else "")
                         + (f" (quotes: {'; '.join(item['quotes'])})" if item.get("quotes") else "")
                         + (f" [{'; '.join(item['problems'])}]" if item.get("problems") else "")
                         + (f" · Tools: {', '.join(tools_text(item))}" if item.get("tools_used") else "")
                         for item in result.items] or ["(nothing to check in this result)"]
                squad_scratchpad.post(run.trace_id, result.micro_id, "check",
                                      f"{task['id']} {result.name}: {result.status} ({result.seconds}s)", "\n".join(lines))
            notes = group.notes + [f"[{m}] skipped: no micro agent with this id." for m in missing]
            ran = [f"[micro {result.name}] {call.get('command') or '?'} -> {call.get('status') or '?'}: "
                   f"{call.get('result') or call.get('problem') or '(no RESULT line)'}"
                   for result in group.results for call in skill_calls(
                       [novous_steps.ToolResult(tool, content) for tool, content in result.tool_results])]
            if ran:
                task["skill_results"] = [*(task.get("skill_results") or []), *ran]
            if group.status == micro_agents.FAIL:
                task["micro_problems"] = "\n".join(f"- {line}" for line in group.problems)
                return None, RuntimeError(f"The micro agents found {len(group.problems)} problem"
                                          f"{'s' if len(group.problems) != 1 else ''} in the result:\n"
                                          + task["micro_problems"])
            if group.text:
                state.work_texts[task["id"]] = group.text
                output = group.text
            # What a passing evidence-only checker quoted from the real tool results: the Lead sees it with the
            # result (not in the work itself), where the sub-agent's own words may be vague ("DONE: it passed").
            task["verified"] = [f"[{result.name}] \"{_one_line(item['quotes'][0], 240)}\""
                                for result in group.results
                                if result.role == "checker" and result.status == micro_agents.PASS
                                and getattr(defs.get(result.micro_id), "quotes_from", "any") == "evidence"
                                for item in result.items[:1] if item.get("quotes")]
            if notes:
                output = f"{output}\n\nMicro agent notes:\n" + "\n".join(f"- {note}" for note in notes)
        for first, second in pairs:
            if first not in defs or second not in defs:
                state.notes.append(f"{task['id']} micro pair {first} + {second}: skipped, unknown micro agent.")
                continue
            pair = micro_agents.run_pair([defs[first], defs[second]], host, task["task"], output, turn_results, known)
            squad_scratchpad.post(run.trace_id, state.lead, "check", f"{task['id']} micro pair {first} + {second}",
                                  pair.summary)
            state.notes.append(f"{task['id']} ({agent}) {pair.summary}")
        return output, None

    # --- Novous steps: asking the user and searching the knowledge base -------------------

    @staticmethod
    def parse_questions(text: str) -> dict[str, str]:
        """Questions from a task or a result: a JSON object or list of questions, else the lines (and
        sentences) that end with "?" or start with "Question:", without list markers. At most
        LEAD_MAX_QUESTIONS, keyed q1, q2, ..."""
        raw = str(text or "").strip()
        found: list[str] = []
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError, ValueError):
            data = None
        if isinstance(data, dict):
            data = data.get("questions", data)
        if isinstance(data, dict):
            found = [str(value) for value in data.values() if isinstance(value, str)]
        elif isinstance(data, list):
            found = [str(value) for value in data if isinstance(value, str)]
        else:
            for line in raw.splitlines():
                labelled = re.match(r"^\s*(?:[-*+]|\d+[.)])?\s*question\s*\d*\s*:\s*(\S.*)$", line, re.IGNORECASE)
                line = re.sub(r"^\s*(?:[-*+]|\d+[.)]|q\d+[:.)]|question\s*\d*\s*:)\s*", "", line, flags=re.IGNORECASE).strip()
                if not line:
                    continue
                if "?" in line:
                    found.extend(part.strip() + "?" for part in re.split(r"\?", line)[:-1] if part.strip())
                elif labelled:
                    found.append(labelled.group(1).strip())
        clean = []
        for question in found:
            question = " ".join(question.split())[:300]
            if question and question not in clean:
                clean.append(question)
        return {f"q{index + 1}": question for index, question in enumerate(clean[:LEAD_MAX_QUESTIONS])}

    @staticmethod
    def questionnaire_window(questions_json: str) -> str:
        """The pop-up questionnaire on the user's PC (ask_user_window), imported when first needed."""
        from tools.promoted_tools import ask_user_window

        return ask_user_window(questions_json)

    def _ask_user(self, state: _LeadState, task: dict[str, Any],
                  previous: dict[str, Any] | None) -> tuple[str | None, Exception | None]:
        """Ask the user the questions in the Lead's task (else in the previous result) in the
        questionnaire pop-up and hand back the questions with their answers."""
        questions = self.parse_questions(task["task"])
        if not questions and previous:
            questions = self.parse_questions(state.results.get(previous["id"], ""))
        if not questions:
            return None, RuntimeError("There are no questions to ask: write them in the task, one per line, "
                                      "each ending with a question mark.")
        try:
            data = json.loads(self.questionnaire_window(json.dumps(questions, ensure_ascii=False)))
        except Exception as exc:
            return None, RuntimeError(f"The questionnaire could not be shown: {exc}")
        if not isinstance(data, dict) or data.get("status") != "success":
            message = data.get("message") if isinstance(data, dict) else ""
            return None, RuntimeError(f"The user did not answer the questionnaire{f': {message}' if message else ''}.")
        answers = data.get("answers") or {}
        lines = [f"Q: {question}\nA: {str(answers.get(key) or '').strip() or '(no answer)'}"
                 for key, question in questions.items()]
        return "The user answered these questions:\n\n" + "\n\n".join(lines), None

    @staticmethod
    def passages_text(raw: str) -> tuple[str | None, Exception | None]:
        """rag-retriever's JSON as readable passages for the Lead and the next step."""
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return str(raw), None
        payload = data.get("payload") or {}
        if data.get("status") == "error":
            return None, RuntimeError(f"The knowledge search failed: {payload.get('error') or 'unknown error'}")
        branch = payload.get("knowledge_branch_name") or payload.get("knowledge_branch_id") or "the knowledge base"
        query = payload.get("query") or ""
        results = payload.get("results") or []
        if not results:
            return f'No passages in "{branch}" matched "{query}".', None
        lines = [f'Found {len(results)} passage{"s" if len(results) != 1 else ""} in "{branch}" for "{query}":']
        for index, item in enumerate(results, 1):
            text = " ".join(str(item.get("content") or item.get("text") or "").split())
            lines.append(f"{index}. {item.get('path') or 'unknown document'} (score {float(item.get('score') or 0):.2f})\n"
                         f"   {_lead_cap(text, 800)}")
        return "\n".join(lines), None

    def _search_knowledge(self, state: _LeadState, task: dict[str, Any]) -> tuple[str | None, Exception | None]:
        """Search the squad's (or the selected) knowledge branch with the Lead's task text."""
        query = " ".join(str(task["task"] or "").split())[:500]
        if not query:
            return None, RuntimeError("The knowledge search needs a query: write it in the task.")
        with rag.default_branch(state.knowledge_branch):
            raw = rag_retriever.run(query, dict(state.run.request.parameters or {}))
        return self.passages_text(raw)

    @staticmethod
    def report_file_name(squad_id: str, request: str, day: str | None = None) -> str:
        """A saved report's name: the squad id, the topic words of the user's request (filler words
        and the squad's own words left out, at most 6 words and 60 characters) and the date, e.g.
        literature_review_effects_microplastics_human_health_2026-11-29.txt."""
        prefix_words = re.findall(r"[a-z0-9]+", str(squad_id or "").lower()) or ["squad"]
        skip = SAVE_FILE_FILLER | set(prefix_words)
        topic = ""
        for word in [w for w in re.findall(r"[a-z0-9]+", str(request or "").lower()) if w not in skip][:6]:
            candidate = f"{topic}_{word}" if topic else word
            if len(candidate) > 60:
                break
            topic = candidate
        day = day or datetime.now().strftime("%Y-%m-%d")
        return "_".join(["_".join(prefix_words), *([topic] if topic else []), day]) + ".txt"

    @staticmethod
    def last_work(state: _LeadState) -> dict[str, Any] | None:
        """The last finished task that was an agent's work, not a check or a save of it."""
        return next((task for task in reversed(state.tasks)
                     if task["status"] == "done" and task["agent"] not in WORK_CHECK_STEPS), None)

    @staticmethod
    def step_input(state: _LeadState, task: dict[str, Any]) -> novous_steps.StepInput:
        """What a standalone Novous step is given: the Lead's task, the user's request, the last
        agent result (or the last version a rewrite step made) and every tool result of the run."""
        work = LeadPattern.last_work(state)
        return novous_steps.StepInput(
            task=str(task.get("task") or ""), request=state.objective,
            work_text=state.outputs.get(work["id"], "") if work else "",
            work_label=f"{work['id']} ({work['agent']})" if work else "",
            tool_results=tool_results(state.run.trace_id),
        )

    def _run_novous_step(self, state: _LeadState, task: dict[str, Any]) -> tuple[str | None, Exception | None]:
        """Run a step from novous_steps/ (plain Python, no model): a failed StepOutput fails the task;
        a rewrite step's new text becomes the work later steps act on and Save to file saves. The
        component's error policy retries a step that raised and then reports the error."""
        out = novous_steps.run_step(task["agent"], self.step_input(state, task))
        if not out.ok:
            return None, RuntimeError(out.message)
        if out.text is None:
            return out.message, None
        state.work_texts[task["id"]] = out.text
        return f"{out.message}\n\n{out.text}", None

    @staticmethod
    def plain_text(text: str) -> str:
        """Markdown heading marks taken off the start of lines ("## TITLE" -> "TITLE"), for squads that
        asked for plain text: small models add them even when told not to."""
        return re.sub(r"(?m)^[ \t]{0,3}#{1,6}[ \t]+", "", text)

    def _save_file(self, state: _LeadState, previous: dict[str, Any] | None,
                   task: dict[str, Any] | None = None) -> tuple[str | None, Exception | None]:
        """Save to file: write the previous step's own output to squad_reports/ in the file-manager
        folder, named automatically, never over an existing file, and check it by reading it back.
        When the save task or the squad's objective asks for plain text, heading marks are removed."""
        from file_manager.logic_file_manager import file_backend

        before = state.tasks[-2] if len(state.tasks) >= 2 else None  # the task just before this save
        if before is not None and before["status"] != "done":
            return None, RuntimeError(f"The last step ({before['id']} {before['agent']}) did not finish, so there "
                                      "is no new result to save. Run it again first.")
        if previous is None:
            return None, RuntimeError("There is nothing to save yet: no step has finished.")
        if previous["agent"] == SAVE_FILE_STEP:
            return None, RuntimeError("The latest result was already saved.")
        previous = self.last_work(state) or previous
        text = state.outputs.get(previous["id"])
        if text is None:
            text = state.results.get(previous["id"], "")
        if not text.strip():
            return None, RuntimeError(f"{previous['id']} ({previous['agent']}) has no text to save.")
        wants_plain = re.search(r"plain[\s-]text", f"{(task or {}).get('task', '')} {state.squad_objective}", re.IGNORECASE)
        if wants_plain:
            text = self.plain_text(text)
        name = self.report_file_name(state.run.request.squad_id or "squad", state.objective)
        stem, suffix = name[:-4], name[-4:]
        path, number = f"{SAVE_FILE_FOLDER}/{name}", 2
        try:
            while file_backend.resolve_workspace_path(path).exists():
                path, number = f"{SAVE_FILE_FOLDER}/{stem}-{number}{suffix}", number + 1
                if number > 1000:
                    raise RuntimeError("too many files with this name already")
            result = file_backend.write_file(path, text)
            saved = file_backend.resolve_workspace_path(result["path"]).read_text(encoding="utf-8")
            if saved.replace("\r\n", "\n") != text.replace("\r\n", "\n"):
                raise RuntimeError("the file read back does not match what was written")
        except Exception as exc:
            return None, RuntimeError(f"The file could not be saved: {exc}")
        return (f"Saved {len(text)} characters from {previous['id']} ({previous['agent']}) to {result['path']} "
                "in the file manager folder."), None

    @staticmethod
    def _task_notes(run_id: str, agent: str, since_seq: int, reply: str) -> str:
        """The notes a member wrote with write_squad_scratchpad during its task, oldest first, apart
        from any whose text its reply already holds; '' when there are none."""
        entries = (squad_scratchpad.get(run_id, kind="note", author=agent, after_version=since_seq) or {}).get("entries", [])
        said = " ".join(str(reply or "").split())
        blocks = []
        for entry in reversed(entries):
            content = str(entry.get("content") or "").strip()
            if not content or " ".join(content.split())[:200] in said:
                continue
            blocks.append(f"### {entry.get('title') or 'Note'}\n{content}")
        return _lead_cap("\n\n".join(blocks), LEAD_CAPS["task_notes"]) if blocks else ""

    @staticmethod
    def member_sections(state: _LeadState, task: dict[str, Any], previous: dict[str, Any] | None) -> list[tuple[str, str]]:
        """What the member is given: the objective, the Lead's task, the expected output and the
        latest successful result. rag-retriever takes the task text alone as its query."""
        if task["agent"] == RAG_RETRIEVER_ID:
            return [("Retrieval query", task["task"])]
        sections = [
            ("Squad objective:", _lead_cap(state.objective, LEAD_CAPS["objective"])),
            (f"Your task ({task['id']}, assigned by the Lead):", task["task"]),
            ("Expected output:", task["expected_output"] or "Not specified; return what the task asks for."),
        ]
        if previous:
            sections.append((f"Input from the previous step ({previous['id']}, {previous['agent']}):",
                             _lead_cap(state.results.get(previous["id"]), LEAD_CAPS["latest"])))
        before = state.tasks[-2] if len(state.tasks) >= 2 and state.tasks[-1] is task else None
        if before is not None and before["status"] == "failed" and before.get("micro_problems") \
                and before["agent"] == task["agent"]:
            sections.append((f"Problems your micro agents found in your last result ({before['id']}); fix exactly these, "
                             "using only what your tools returned:", before["micro_problems"]))
        sent_back = novous_steps.get(before["agent"]) if before is not None and before["status"] == "failed" else None
        if sent_back is not None:
            title = getattr(sent_back, "PROBLEMS_TITLE", f"Problems the {sent_back.NAME} step found in your last result")
            sections.append((f"{title} ({before['id']}); fix exactly these, using only sources the earlier steps found:",
                             _lead_cap(state.results.get(before["id"]), LEAD_CAPS["latest"])))
        # A step this member's result goes to next can brief it, e.g. Build references lists the
        # sources the writer may cite, each with the in-text citation to use.
        for step_id, step in novous_steps.STEPS.items():
            if hasattr(step, "brief") and (task["agent"], step_id) in state.edges:
                brief = step.brief(tool_results(state.run.trace_id))
                if brief:
                    sections.append((step.BRIEF_TITLE, brief))
        folders = LeadPattern.skill_folders_section(state, task)
        if folders:
            sections.append(("Skill folders:", folders))
        notepad = LeadPattern.notepad_section(state, task)
        if notepad:
            sections.append(("Squad notepad:", notepad))
        knowledge = LeadPattern.knowledge_section(state, task)
        if knowledge:
            sections.append(("Knowledge you can search:", knowledge))
        sections.append(("Instructions:", "Work only on this task. Reply with your result itself, the full content, "
                                          "not a function call; Novous saves it for the Lead."))
        return sections

    @staticmethod
    def skill_folders_section(state: _LeadState, task: dict[str, Any]) -> str:
        """For a member with skills: the run's output folder and the assets the user pointed the run to,
        which its skill commands get without being told (it never passes a folder)."""
        if not state.skills.get(task["agent"]):
            return ""
        folders = skills_host.folders_for(state.run.trace_id)
        if folders is None:
            waiting = skills_host.deferred(state.run.trace_id)
            if waiting is None:
                return ""
            if task["agent"] in waiting["by"]:
                return ("Project folder: not chosen yet. Call choose_project_folder first; your skill commands "
                        "work in the folder the user picks.")
            return f"Project folder: not chosen yet ({' or '.join(waiting['by'])} chooses it)."
        output, assets = folders.output, folders.assets
        files = SkillsHost.asset_files(assets)
        lines = [f"Output folder (chosen for this run; what your skill commands write is copied here): {output}"]
        if files:
            lines.append(f"Assets for this run ({len(files)} file{'s' if len(files) != 1 else ''}, from "
                         f"{assets}; every skill command gets a copy in its input/ folder):")
            lines += [f"- {item['path']} ({item['bytes']} bytes)" for item in files[:MAX_ASSETS_LISTED]]
            if len(files) > MAX_ASSETS_LISTED:
                lines.append(f"- … and {len(files) - MAX_ASSETS_LISTED} more")
        else:
            lines.append("Assets for this run: none.")
        return "\n".join(lines)

    @staticmethod
    def knowledge_section(state: _LeadState, task: dict[str, Any]) -> str:
        """For a member with knowledge tools: the branches it can search, which one an empty
        knowledge_branch_id uses (the squad's own, else the selected one), and to search before
        writing. Listed once per run; empty for a member without knowledge tools."""
        tools = set(state.tools.get(task["agent"]) or [])
        if not tools & set(KNOWLEDGE_TOOLS) and not any(tool.startswith("ragmem_") for tool in tools):
            return ""
        if state.knowledge_text is None:
            state.knowledge_text = LeadPattern.knowledge_text(state.knowledge_branch)
        if "search_knowledge_branch" not in tools:
            return state.knowledge_text.replace(
                "call search_knowledge_branch with a short query about what this task needs",
                "use your knowledge tools to find what this task needs")
        return state.knowledge_text

    @staticmethod
    def knowledge_text(squad_branch: str = "") -> str:
        try:
            bases = [base for base in rag.list_knowledge_sources() if base.get("active", True)]
        except Exception as exc:
            return (f"The knowledge branches could not be listed ({_one_line(exc, 120)}). Search anyway: an empty "
                    "knowledge_branch_id searches the default branch.")
        if not bases:
            return "No knowledge branch is set up yet, so there is nothing to search; say so in your reply."
        chosen = next((base for base in bases if squad_branch and str(base.get("id")) == squad_branch), None)
        chosen = chosen or next((base for base in bases if base.get("selected")), None) or bases[0]
        lines = ["Branches (name, id, indexed documents):"]
        for base in bases[:12]:
            used = " - used when knowledge_branch_id is empty" if base is chosen else ""
            lines.append(f'- "{base.get("name")}" (id {base.get("id")}, {int(base.get("documents") or 0)} documents){used}')
        lines.append(
            "Search before you write: call search_knowledge_branch with a short query about what this task needs "
            f'(leave knowledge_branch_id empty to search "{chosen.get("name")}"). Use the passages you find, cite '
            "their document path, and say plainly when nothing matched.")
        return "\n".join(lines)

    NOTEPAD_MAX_ENTRIES = 12

    @staticmethod
    def notepad_section(state: _LeadState, task: dict[str, Any]) -> str:
        """For a member given the squad notepad tools: the exact agent and title of each entry it can
        read, and that its reply is saved without it, so its prompt never has to explain either.
        Empty for a member with neither tool."""
        tools = set(state.tools.get(task["agent"]) or [])
        can_read, can_write = "read_squad_scratchpad" in tools, "write_squad_scratchpad" in tools
        if not (can_read or can_write):
            return ""
        lines = ["Novous saves your reply for the Lead; you do not need to write it."]
        if can_read:
            members = set(state.members)
            entries = (squad_scratchpad.get(state.run.trace_id) or {}).get("entries", [])  # newest first
            readable = [entry for entry in entries
                        if entry.get("author") in members and entry.get("kind") in ("result", "note")]
            if readable:
                lines.append("Entries you can read with read_squad_scratchpad (pass exactly this agent and title):")
                lines.extend(f"- agent {json.dumps(entry['author'])}, title {json.dumps(entry['title'])}"
                             for entry in reversed(readable[:LeadPattern.NOTEPAD_MAX_ENTRIES]))
            else:
                lines.append("Nothing is in the squad notepad for you to read yet.")
        if can_write:
            lines.append(f"To leave extra notes that later steps can read, use write_squad_scratchpad "
                         f"with agent {json.dumps(task['agent'])}.")
        return "\n".join(lines)

    @staticmethod
    def _task_event(state: _LeadState, task: dict[str, Any]) -> None:
        run, running = state.run, task["status"] == "running"
        telemetry_bus.log_event(run.trace_id, "TASK_STATUS", "orchestrator", task["agent"], {
            "task_id": task["id"], "agent_id": task["agent"], "status": task["status"], "cycle": task["cycle"],
        })
        status = {"running": "running", "done": "success", "cancelled": "cancelled"}.get(task["status"], "error")
        telemetry_bus.log_event(
            run.trace_id, "AGENT_MESSAGE", "orchestrator" if running else task["agent"],
            task["agent"] if running else "orchestrator",
            {"summary": f"{task['id']} {'started' if running else task['status']}", "status": status},
        )

    # --- Consolidation ----------------------------------------------------------------

    def _consolidate(self, state: _LeadState) -> str:
        run = state.run
        chosen, budget = [], LEAD_CAPS["final_total"]
        for task in reversed(state.finished()):
            block = f"## {task['id']} {task['agent']} ({task['status']})\n{_lead_cap(state.results.get(task['id']), LEAD_CAPS['final_each'])}"
            if len(block) > budget:
                break
            chosen.append(block)
            budget -= len(block)
        sections = [
            ("Objective", _lead_cap(state.objective, LEAD_CAPS["objective"])),
            ("Outcome", state.outcome),
            ("Task ledger", "\n".join(f"{task['id']} {task['agent']} - {task['status']} - {_one_line(task['task'])}"
                                      for task in state.tasks) or "(no tasks)"),
            ("Results", "\n\n".join(reversed(chosen)) or "(no results)"),
        ]
        system = f"{state.lead_prompt}\n\n{LEAD_CONSOLIDATION.format(outcome=state.outcome)}"
        self._post_context(state, agent=state.lead, title=f"C{state.cycle} consolidation context", task_id="",
                           system=system, sections=sections, model=state.lead_model,
                           num_ctx=state.lead_num_ctx, track_changes=False, tools=0)
        telemetry_bus.log_event(run.trace_id, "AGENT_MESSAGE", "orchestrator", state.lead,
                                {"summary": "Consolidation started", "status": "running"})
        # The answer may take longer than a decision: allow what is left of the run, at least 120 s.
        timeout = max(120.0, state.deadline - time.monotonic())
        try:
            answer, _ = self._chat(state, [{"role": "system", "content": system},
                                           {"role": "user", "content": _render_sections(sections)}],
                                   timeout=timeout)
        except TimeoutError as exc:
            state.final_failed = True
            answer = (f"The Lead did not finish the final answer within {timeout:.0f} s. "
                      f"These are the squad's results as recorded:\n\n{sections[3][1]}")
            run.add_step(state.lead, "CONSOLIDATION", "TIMED_OUT", "Final answer timed out", error_reason=str(exc))
        else:
            answer = answer or "The Lead returned an empty final answer."
            run.add_step(state.lead, "CONSOLIDATION", "SUCCESS", f"Final answer ({state.outcome})")
        squad_scratchpad.post(run.trace_id, state.lead, "summary", "Final answer", answer)
        telemetry_bus.log_event(run.trace_id, "AGENT_MESSAGE", state.lead, "orchestrator", {
            "summary": "Consolidation completed" if not state.final_failed else "Consolidation timed out",
            "status": "success" if not state.final_failed else "timed_out",
        })
        return answer


# --- Code Development Squad pipeline ---------------------------------------------------

class CodeSquadPipeline:
    """Deterministic plan -> build -> test -> fix pipeline for the CodeBuilder editor.

    Agents only write text and one fenced Python block. The orchestrator applies that
    code to the editor buffer, runs it, and records factual handoffs, so a small local
    model never has to produce a large tool-call argument to deliver its work.
    """

    MAX_FIX_ATTEMPTS = 3
    SHARED_NOTES = 3
    SHARED_NOTES_CHARS = 2_000
    TEST_TIMEOUT_SECONDS = 15.0
    TEST_NAME = "__codebuilder_test__"
    ACTION_ALIASES = {"troubleshoot": "fix"}
    STEP_AGENTS = {
        "plan": "code-planer",
        "build": "code-builder",
        "test": "tester",
        "fix": "code-troubleshooter",
    }

    # --- code extraction -----------------------------------------------------------
    @staticmethod
    def fenced_code_blocks(response: str) -> list[tuple[str, str]]:
        return [
            ((match.group(1) or "").strip().split(" ", 1)[0].lower(), match.group(2))
            for match in re.finditer(r"```([^\r\n`]*)\r?\n([\s\S]*?)```", response or "")
            if match.group(2).strip()
        ]

    def extract_python_block(self, response: str) -> str | None:
        """Return the module the agent produced: the single block, else the largest Python block."""
        blocks = self.fenced_code_blocks(response)
        if len(blocks) == 1:
            return blocks[0][1]
        python_blocks = [
            content for language, content in blocks if language in {"python", "py", "python3"}
        ]
        if not python_blocks:
            return None
        return max(python_blocks, key=len)

    # --- step bookkeeping ----------------------------------------------------------
    def _check_cancel(self, ctx: CodeSquadRunContext) -> None:
        if codebuilder_run_state.is_cancelled(ctx.trace_id):
            raise PipelineCancelled()

    def _step_status(
        self, ctx: CodeSquadRunContext, step: str, status: str, attempt: int = 0, summary: str = ""
    ) -> None:
        telemetry_bus.log_event(
            ctx.trace_id, "STEP_STATUS", "orchestrator", self.STEP_AGENTS.get(step, step),
            {"step": step, "status": status, "attempt": attempt, "summary": summary},
        )

    def _record(
        self, ctx: CodeSquadRunContext, step: str, status: str, details: str, error: str | None = None
    ) -> None:
        ctx.steps.append(
            TraceStep(
                step_number=len(ctx.steps) + 1,
                agent_id=self.STEP_AGENTS.get(step, step),
                phase=step.upper(),
                status=status,
                details=details,
                error_reason=error,
                timestamp=_now(),
            )
        )

    def _handoff(self, ctx: CodeSquadRunContext, agent_id: str, status: str, payload: dict[str, Any]) -> None:
        codebuilder_run_state.save_handoff(
            ctx.trace_id, agent_id, TASK_TYPE_BY_AGENT.get(agent_id, "code_plan"), status, payload
        )

    def _note(
        self, ctx: CodeSquadRunContext, author: str, kind: str, title: str, content: str,
        status: str = "success",
    ) -> None:
        """Record a step on the coding agents' shared scratchpad; never fail the run over it."""
        squad_scratchpad.post(ctx.trace_id, author, kind, title, content)
        try:
            code_scratchpad.post(author, kind, title, content, run_id=ctx.trace_id)
        except Exception as exc:  # noqa: BLE001 - the scratchpad is a record, not a dependency
            telemetry_bus.log_event(
                ctx.trace_id, "ERROR", "orchestrator", "scratchpad",
                {"error": f"Could not write the code scratchpad: {exc}", "status": "error"},
            )
            return
        telemetry_bus.log_event(
            ctx.trace_id, "SCRATCHPAD_HANDOFF", author, "scratchpad",
            {"status": status, "subagent_id": author, "result_count": 1, "direction": "write"},
        )

    def _shared_notes_section(self, trace_id: str) -> str:
        """Notes chat agents or the user left on the code scratchpad, newest first."""
        try:
            notes = code_scratchpad.entries(limit=self.SHARED_NOTES, kind="note")
        except Exception as exc:  # noqa: BLE001 - notes are optional for the run
            telemetry_bus.log_event(
                trace_id, "ERROR", "orchestrator", "scratchpad",
                {"error": f"Could not read the code scratchpad: {exc}", "status": "error"},
            )
            notes = []
        lines = "\n".join(f"- ({note['author']}) {note['title']}: {note['content']}" for note in notes)
        shared = "\nNotes from other agents on the code scratchpad:\n" + lines[:self.SHARED_NOTES_CHARS] + "\n" if notes else ""
        return shared + self._run_notes_section(trace_id)

    def _run_notes_section(self, trace_id: str) -> str:
        run = squad_scratchpad.get(trace_id, kind="note")
        if run is None:
            raise RuntimeError(f"Squad scratchpad not found for run '{trace_id}'.")
        run_notes = run["entries"][:self.SHARED_NOTES]
        if run_notes:
            lines = "\n".join(f"- ({note['author']}) {note['title']}: {note['content']}" for note in run_notes)
            return "\nNotes from this squad run:\n" + lines[:self.SHARED_NOTES_CHARS] + "\n"
        return ""

    def _ask_agent(self, ctx: CodeSquadRunContext, step: str, prompt: str, attempt: int = 0) -> str:
        agent_id = self.STEP_AGENTS[step]
        self._check_cancel(ctx)
        telemetry_bus.log_event(
            ctx.trace_id, "AGENT_STARTED", "orchestrator", agent_id,
            {"agent_id": agent_id, "step": step, "attempt": attempt},
        )
        try:
            reply = subagent_runner.run_agent_turn_stream(
                agent_id,
                prompt,
                ctx.trace_id,
                model=ctx.model,
                should_stop=lambda: codebuilder_run_state.is_cancelled(ctx.trace_id),
            )
        except AgentTurnCancelled as exc:
            raise PipelineCancelled() from exc
        telemetry_bus.log_event(
            ctx.trace_id, "AGENT_DONE", agent_id, "orchestrator",
            {"agent_id": agent_id, "step": step, "text": reply},
        )
        return reply

    def apply_code(self, ctx: CodeSquadRunContext, code: str, agent_id: str) -> list[int]:
        """Place agent code in the editor buffer and announce it to the frontend."""
        from tools.logic_tools import code_change_preview

        try:
            lines = code_change_preview.changed_line_numbers(ctx.code, code, "after")
        except ValueError:
            lines = []
        codebuilder_run_state.save_preview(ctx.trace_id, code, lines)
        ctx.code = code
        telemetry_bus.log_event(
            ctx.trace_id, "EDITOR_CODE_UPDATE", agent_id, "editor",
            {"content": code, "changed_lines": lines},
        )
        return lines

    @staticmethod
    def _buffer_section(code: str) -> str:
        if not code.strip():
            return "The editor is currently empty."
        return f"Current editor module:\n```python\n{code}\n```"

    # --- test harness ----------------------------------------------------------------
    def _test_harness(self, code: str) -> tuple[str, int]:
        """Return runnable source that imports the module without running its main guard.

        The ``__name__`` override shares the first line when that is valid, so traceback
        line numbers match the editor. Otherwise it gets its own line (offset 1).
        """
        first = code.splitlines()[0] if code else ""
        override = f"__name__ = {self.TEST_NAME!r}"
        # Only simple statements may follow ';' on one line (not def/class/if/@...).
        if first.startswith(("import ", "from ", "#", '"', "'")) and not first.startswith("from __future__"):
            return f"{override}; {code}", 0
        return f"{override}\n{code}", 1

    def _run(self, code: str) -> dict[str, Any]:
        from codebuilder.execution import execute_python_code
        from codebuilder.schemas_codebuilder import CodeExecutionRequest

        result = execute_python_code(
            CodeExecutionRequest(code=code, timeout_seconds=self.TEST_TIMEOUT_SECONDS)
        )
        return result.model_dump()

    @staticmethod
    def _compile_error(code: str) -> dict[str, Any] | None:
        try:
            compile(code, "editor.py", "exec")
        except SyntaxError as exc:
            message = f"{type(exc).__name__}: {exc.msg} (line {exc.lineno})"
            return {
                "status": "ERROR",
                "stdout": "",
                "stderr": message + ("\n" + exc.text if exc.text else ""),
                "return_code": 1,
                "timed_out": False,
                "diagnostics": [
                    {"path": None, "line": exc.lineno, "column": exc.offset, "message": message, "severity": "error"}
                ],
            }
        return None

    def _publish_execution(
        self, ctx: CodeSquadRunContext, result: dict[str, Any], offset: int, agent_id: str
    ) -> dict[str, Any]:
        """Map diagnostics back to editor lines, store the result, and notify the UI."""
        total = len(ctx.code.splitlines())
        diagnostics = []
        for item in result.get("diagnostics") or []:
            item = dict(item)
            line = item.get("line")
            if isinstance(line, int):
                line -= offset
                item["line"] = line if 0 < line <= total else None
            diagnostics.append(item)
        result = {**result, "diagnostics": diagnostics}
        codebuilder_run_state.save_execution(ctx.trace_id, ctx.code, result, allow_non_editor_source=True)
        passed = result.get("status") == "SUCCESS"
        telemetry_bus.log_event(
            ctx.trace_id, "EDITOR_CODE_EXECUTION", agent_id, "editor",
            {
                "status": "success" if passed else "error",
                "diagnostic_lines": sorted({d["line"] for d in diagnostics if d.get("line")})[:120],
            },
        )
        return result

    # --- steps -----------------------------------------------------------------------
    def step_plan(self, ctx: CodeSquadRunContext) -> None:
        self._step_status(ctx, "plan", "running")
        prompt = (
            f"User request: {ctx.query}\n\n{self._buffer_section(ctx.code)}\n{self._shared_notes_section(ctx.trace_id)}\n"
            "Write a short implementation plan for a single Python module: the functions "
            "to add or change, what each does, and how the result will be checked. "
            "Do not write the full code."
        )
        ctx.plan = self._ask_agent(ctx, "plan", prompt).strip()
        self._handoff(ctx, "code-planer", "success" if ctx.plan else "error", {"plan": ctx.plan[:4_000]})
        if ctx.plan:
            self._note(ctx, "code-planer", "plan", f"Plan: {ctx.query[:120]}", ctx.plan)
        self._record(ctx, "plan", "SUCCESS" if ctx.plan else "ERROR", "Created implementation plan")
        self._step_status(ctx, "plan", "success" if ctx.plan else "error")

    def step_build(self, ctx: CodeSquadRunContext) -> bool:
        self._step_status(ctx, "build", "running")
        prompt = f"User request: {ctx.query}\n\n{self._buffer_section(ctx.code)}\n{self._shared_notes_section(ctx.trace_id)}"
        if ctx.plan:
            prompt += f"\nPlan to follow:\n{ctx.plan[:8_000]}\n"
        prompt += (
            "\nReturn the COMPLETE resulting Python module in exactly one ```python block, "
            "then 1-3 short lines saying what you did."
        )
        reply = self._ask_agent(ctx, "build", prompt)
        code = self.extract_python_block(reply)
        if code is None:
            self._handoff(ctx, "code-builder", "error", {"summary": "No Python code block in reply.", "reply": reply[:4_000]})
            self._note(ctx, "code-builder", "code", "Build failed: no Python code block", reply, "error")
            self._record(ctx, "build", "ERROR", "Builder returned no Python code block")
            self._step_status(ctx, "build", "error", summary="The builder did not return a Python code block.")
            return False
        lines = self.apply_code(ctx, code, "code-builder")
        self._handoff(ctx, "code-builder", "success", {"summary": "Applied module to editor.", "changed_lines": len(lines)})
        self._note(ctx, "code-builder", "code", f"Built module ({len(lines)} lines changed)", reply)
        self._record(ctx, "build", "SUCCESS", f"Applied builder code ({len(lines)} changed lines)")
        self._step_status(ctx, "build", "success", summary=f"{len(lines)} lines changed")
        return True

    def step_test(self, ctx: CodeSquadRunContext, attempt: int = 0) -> bool:
        self._step_status(ctx, "test", "running", attempt)
        agent_id = "tester"
        if not ctx.code.strip():
            ctx.last_test = {"status": "ERROR", "stderr": "The editor is empty; there is nothing to test.", "diagnostics": []}
            self._record(ctx, "test", "ERROR", "Nothing to test")
            self._step_status(ctx, "test", "error", attempt, "The editor is empty.")
            return False

        result = self._compile_error(ctx.code)
        offset = 0
        stage = "syntax check"
        snippet = None
        if result is None:
            harness, offset = self._test_harness(ctx.code)
            self._check_cancel(ctx)
            result = self._run(harness)
            stage = "import smoke test"
            if result.get("status") == "SUCCESS":
                prompt = (
                    f"User request: {ctx.query}\n\n{self._buffer_section(ctx.code)}\n\n"
                    f"{self._run_notes_section(ctx.trace_id)}\n"
                    "Write a short Python test snippet that will run directly after this "
                    "module's code (its functions and classes are already defined; do not "
                    "import it). Use plain assert statements on the module's functions, "
                    "with no input(), servers, loops waiting on users, or file writes. "
                    "Return exactly one ```python block and nothing else."
                )
                snippet = self.extract_python_block(self._ask_agent(ctx, "test", prompt, attempt))
                if snippet and snippet.strip():
                    self._check_cancel(ctx)
                    result = self._run(f"{harness}\n\n# --- tester checks ---\n{snippet}")
                    stage = "tester checks"
        result = self._publish_execution(ctx, result, offset, agent_id)
        passed = result.get("status") == "SUCCESS"
        outcome = f"{stage} {'passed' if passed else 'failed'}"
        ctx.last_test = {**code_handoffs.execution_evidence(result), "stage": stage}
        self._handoff(ctx, agent_id, "success" if passed else "error", ctx.last_test)
        evidence = json.dumps(ctx.last_test, ensure_ascii=False, indent=2)[:8_000]
        self._note(
            ctx, agent_id, "test", outcome,
            f"```json\n{evidence}\n```" + (f"\n\nTester checks:\n```python\n{snippet}\n```" if snippet else ""),
            "success" if passed else "error",
        )
        self._record(ctx, "test", "SUCCESS" if passed else "ERROR", outcome)
        self._step_status(ctx, "test", "success" if passed else "error", attempt, outcome)
        return passed

    def step_fix(self, ctx: CodeSquadRunContext, attempt: int = 1) -> bool:
        self._step_status(ctx, "fix", "running", attempt)
        evidence = json.dumps(ctx.last_test or {}, ensure_ascii=False, indent=2)[:8_000]
        prompt = (
            f"User request: {ctx.query}\n\n{self._buffer_section(ctx.code)}\n\n"
            f"{self._run_notes_section(ctx.trace_id)}\n"
            f"The latest test failed with this evidence:\n{evidence}\n\n"
            "Find the root cause in the module and fix it with the smallest correct change. "
            "Interactive or entry-point code must stay under `if __name__ == \"__main__\":`. "
            "Return the COMPLETE corrected module in exactly one ```python block, then 1-3 "
            "short lines explaining the cause and the fix."
        )
        reply = self._ask_agent(ctx, "fix", prompt, attempt)
        code = self.extract_python_block(reply)
        if code is None or code == ctx.code:
            reason = "no Python code block" if code is None else "an unchanged module"
            self._handoff(ctx, "code-troubleshooter", "nothing_found", {"summary": f"Troubleshooter returned {reason}."})
            self._note(ctx, "code-troubleshooter", "fix", f"Fix attempt {attempt}: returned {reason}", reply, "nothing_found")
            self._record(ctx, "fix", "ERROR", f"Troubleshooter returned {reason}")
            self._step_status(ctx, "fix", "error", attempt, f"Returned {reason}.")
            return False
        lines = self.apply_code(ctx, code, "code-troubleshooter")
        self._handoff(ctx, "code-troubleshooter", "success", {"summary": "Applied fix to editor.", "changed_lines": len(lines)})
        self._note(ctx, "code-troubleshooter", "fix", f"Fix attempt {attempt} ({len(lines)} lines changed)", reply)
        self._record(ctx, "fix", "SUCCESS", f"Applied fix attempt {attempt} ({len(lines)} changed lines)")
        self._step_status(ctx, "fix", "success", attempt, f"{len(lines)} lines changed")
        return True

    def _fix_loop(self, ctx: CodeSquadRunContext) -> bool:
        """Fix and retest until the tests pass or attempts run out."""
        for attempt in range(1, self.MAX_FIX_ATTEMPTS + 1):
            if not self.step_fix(ctx, attempt):
                return False
            if self.step_test(ctx, attempt):
                return True
        ctx.notes.append(f"Tests still fail after {self.MAX_FIX_ATTEMPTS} fix attempts.")
        return False

    @staticmethod
    def _summary(ctx: CodeSquadRunContext, action: str, passed: bool | None) -> str:
        lines = [f"**{action.capitalize()}** finished."]
        for step in ctx.steps:
            mark = "✓" if step.status == "SUCCESS" else "✗"
            lines.append(f"- {mark} {step.details}")
        if passed is True:
            lines.append("\nThe module passed its checks.")
        elif passed is False and ctx.last_test:
            detail = (ctx.last_test.get("stderr") or ctx.last_test.get("stdout") or "").strip()
            if detail:
                lines.append(f"\nLast failure:\n```\n{detail[-1_500:]}\n```")
        lines.extend(ctx.notes)
        return "\n".join(lines)

    # --- entry point -----------------------------------------------------------------
    def run(self, request: OrchestrationRequest) -> OrchestrationResponse:
        if not request.trace_id:
            request.trace_id = f"tr_{uuid.uuid4().hex}"
            telemetry_bus.initialize_trace(request.trace_id)
        trace_id = request.trace_id
        action = self.ACTION_ALIASES.get(request.workflow_action, request.workflow_action)
        squad = squad_registry.get_squad(CODE_SQUAD_ID) or {}
        squad_scratchpad.begin(trace_id, CODE_SQUAD_ID, request.user_query)
        params = request.parameters or {}
        editor_code = params.get("editor_code")
        ctx = CodeSquadRunContext(
            trace_id=trace_id,
            request=request,
            code=editor_code if isinstance(editor_code, str) else "",
            plan=str(params.get("plan") or ""),
            model=str(params.get("model") or "") or None,
        )
        if codebuilder_run_state.get_editor_code(trace_id) is None:
            codebuilder_run_state.begin(trace_id, ctx.code, request.user_query, action)
        started = time.perf_counter()
        telemetry_bus.log_event(
            trace_id, "RUN_STARTED", "orchestrator", CODE_SQUAD_ID,
            {"squad_id": CODE_SQUAD_ID, "pattern": squad.get("default_pattern", "sequential")},
        )
        status = "success"
        passed: bool | None = None
        try:
            if action == "plan":
                self.step_plan(ctx)
            elif action == "build":
                if not ctx.plan:
                    stored = code_scratchpad.latest("plan")
                    ctx.plan = stored["content"] if stored else ""
                if not self.step_build(ctx):
                    status = "error"
            elif action == "test":
                passed = self.step_test(ctx)
            elif action == "fix":
                if ctx.last_test is None and self.step_test(ctx):
                    passed = True
                    ctx.notes.append("Tests already pass; no fix was needed.")
                else:
                    passed = self._fix_loop(ctx)
            else:  # all
                self.step_plan(ctx)
                if not self.step_build(ctx):
                    status = "error"
                else:
                    passed = self.step_test(ctx) or self._fix_loop(ctx)
            if passed is False:
                status = "error"
            final_answer = self._summary(ctx, action, passed)
        except PipelineCancelled:
            status = "cancelled"
            final_answer = self._summary(ctx, action, None) + "\n\nStopped by user."
        except Exception as exc:
            status = "error"
            final_answer = self._summary(ctx, action, None) + f"\n\nWorkflow failed: {exc}"
            telemetry_bus.log_event(
                trace_id, "ERROR", "orchestrator", CODE_SQUAD_ID,
                {"error": f"Workflow failed: {exc}", "status": "error"},
            )

        self._note(
            ctx, "orchestrator", "summary", f"{action.capitalize()} {status}: {request.user_query[:120]}",
            final_answer, status if status in {"success", "error"} else "nothing_found",
        )
        duration_ms = int((time.perf_counter() - started) * 1000)
        squad_registry.record_squad_run(CODE_SQUAD_ID, status == "success", duration_ms)
        handoffs = codebuilder_run_state.get_handoffs(trace_id)
        response = OrchestrationResponse(
            trace_id=trace_id,
            pattern=request.pattern or "sequential",
            query=request.user_query,
            status=status,
            final_answer=final_answer,
            result_payload={
                "action": action,
                "plan": ctx.plan,
                "code": ctx.code,
                "last_test": ctx.last_test,
            },
            execution_trace=ctx.steps,
        )
        squad_scratchpad.finish(trace_id, status)
        # Save before RUN_COMPLETE so the client's result fetch never races a 404.
        run_results.save(
            trace_id,
            {
                **response.model_dump(),
                "squad_id": CODE_SQUAD_ID,
                "agent_stats": summarize_agent_usage(telemetry_bus.get_trace_history(trace_id)),
                "scratchpad_snapshot": {
                    "latest_subagent_result": handoffs[-1] if handoffs else {},
                    "subagent_history": handoffs,
                },
            },
        )
        telemetry_bus.log_event(
            trace_id, "RUN_COMPLETE", "orchestrator", CODE_SQUAD_ID,
            {"status": status, "duration_ms": duration_ms},
        )
        telemetry_bus.finish_trace(trace_id)
        return response


# --- Dispatch and background runs ------------------------------------------------------

class PipelineRegistry:
    """Runs the controlled sequential workflow and handles legacy pattern aliases.

    Requests for ``code-squad`` always go to the Code Development Squad pipeline.
    """

    PATTERNS: Dict[str, Type[BasePattern]] = {
        "sequential": SequentialPattern,
        "lead": LeadPattern,
    }

    def ensure_runnable(self, pattern_name: str | None) -> str:
        """The normalized pattern, or ValueError when that pattern has no runner yet."""
        key = squad_registry.normalize_pattern((pattern_name or "sequential").lower().strip())
        if key not in self.PATTERNS:
            raise ValueError(f"'{key}' squads cannot run: no runner is registered for that pattern.")
        return key

    def get_pattern(self, pattern_name: str | None) -> BasePattern:
        return self.PATTERNS[self.ensure_runnable(pattern_name)]()

    @staticmethod
    def resolve_pattern(request: OrchestrationRequest) -> str:
        """A run's explicit pattern wins; otherwise the registered squad's default applies."""
        if request.pattern:
            return squad_registry.normalize_pattern(request.pattern)
        squad = squad_registry.get_squad(request.squad_id or "") if request.squad_id else None
        return squad_registry.normalize_pattern(str((squad or {}).get("default_pattern") or "sequential"))

    def run_orchestration(self, request: OrchestrationRequest) -> OrchestrationResponse:
        # Nearest copy wins: the squad's own copies of its prompts are the ones that run.
        with library_sources.prefer_folder(squad_library_folder(request.squad_id)):
            if request.squad_id == CODE_SQUAD_ID:
                return code_squad_pipeline.run(request)
            request.pattern = self.resolve_pattern(request)
            return self.get_pattern(request.pattern).execute(request)


def squad_library_folder(squad_id: str | None) -> Path | None:
    """Where a squad's prompts live: ``library/squads/<id>/`` when it exists, else the folder of
    the squad's lead (or first member) definition. None when nothing is found."""
    if not squad_id:
        return None
    try:
        folder = agent_library.LIBRARY_ROOT / "squads" / agent_library.normalize_agent_id(squad_id)
    except ValueError:
        return None
    if folder.is_dir():
        return folder
    squad = squad_registry.get_squad(squad_id) or {}
    for member_id in [squad.get("primary_agent"), *squad.get("subagents", [])]:
        if not member_id:
            continue
        try:
            kind = agent_library.definition_kind(member_id)
            if kind:
                return agent_library._definition_file(kind, member_id).parent
        except (OSError, ValueError):
            continue
    return None


class OrchestrationRunService:
    """Runs one squad workflow at a time and bounds the accepted queue."""

    def __init__(self, max_workers: int = 1, capacity: int = 10):
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="orchestration")
        self._capacity = BoundedSemaphore(capacity)

    def start_rule_flow(self, squad_id: str, query: str, flow: dict,
                        profiles: dict[str, AgentProfile], max_steps: int) -> dict[str, str]:
        """Queue a saved rule-based flow on the same worker as existing squads."""
        if not self._capacity.acquire(blocking=False):
            raise RunCapacityError("Orchestration capacity is full. Try again after a run completes.")
        trace_id = f"tr_{uuid.uuid4().hex}"
        try:
            telemetry_bus.initialize_trace(trace_id)
            self._executor.submit(self._run_rule_flow, trace_id, squad_id, query, flow, profiles, max_steps)
        except Exception:
            self._capacity.release()
            raise
        return {"trace_id": trace_id, "squad_id": squad_id}

    def _run_rule_flow(self, trace_id: str, squad_id: str, query: str, flow: dict,
                       profiles: dict[str, AgentProfile], max_steps: int) -> None:
        with library_sources.prefer_folder(squad_library_folder(squad_id)):
            self._run_rule_flow_in_folder(trace_id, squad_id, query, flow, profiles, max_steps)

    def _run_rule_flow_in_folder(self, trace_id: str, squad_id: str, query: str, flow: dict,
                                 profiles: dict[str, AgentProfile], max_steps: int) -> None:
        steps = []
        current = flow["start"]
        handoff = ""
        status = "error"
        answer = "Workflow did not complete."
        started = time.monotonic()
        scratchpad_started = False
        try:
            squad_scratchpad.begin(trace_id, squad_id, query)
            scratchpad_started = True
            telemetry_bus.log_event(trace_id, "RUN_STARTED", "orchestrator", squad_id,
                                    {"squad_id": squad_id, "pattern": "rules"})
            for number in range(1, max_steps + 1):
                profile = profiles[current]
                telemetry_bus.log_event(trace_id, "AGENT_MESSAGE", "orchestrator", current,
                                        {"summary": "Agent step started", "status": "running"})
                try:
                    agent = Agent(model=profile.model, tools=[], profile=profile, session=trace_id)
                    if profile.mode == "agent" and profile.tools:
                        apply_model_limits(agent, profile, agent.model)
                        if agent.tools_missing or agent.tools_dropped:
                            raise ValueError("Model cannot access all configured tools: " +
                                             ", ".join(agent.tools_missing + agent.tools_dropped))
                    else:
                        agent.num_ctx = model_profiles.effective(agent.model)["num_ctx"]
                    prompt = f"User request:\n{query}"
                    if handoff:
                        prompt += f"\n\nPrevious step handoff:\n{handoff}"
                    session_token = set_current_session_id(trace_id)
                    try:
                        with telemetry_bus.agent_context(trace_id, current):
                            answer = str(agent.think(prompt)).strip()
                    finally:
                        reset_current_session_id(session_token)
                    if not answer:
                        raise RuntimeError("Agent returned an empty result.")
                    if agent.failures:
                        raise RuntimeError(f"Agent reported failures: {agent.failures}")
                    outcome = "success"
                except Exception as exc:
                    outcome = "failure"
                    answer = f"{type(exc).__name__}: {exc}"
                steps.append({"step_number": number, "agent_id": current, "status": outcome,
                              "result": answer})
                telemetry_bus.log_event(trace_id, "AGENT_MESSAGE", current, "orchestrator",
                                        {"summary": f"Agent step {outcome}", "status": outcome})
                handoff = f"Agent: {current}\nOutcome: {outcome}\nResult:\n{answer}"
                route = next((r for r in flow["routes"] if r["from"] == current and r["on"] == outcome), None)
                if route is None:
                    status = "success" if outcome == "success" else "error"
                    break
                if number == max_steps:
                    answer = f"Step limit ({max_steps}) reached before routing to {route['to']}.\n\nLast result:\n{answer}"
                    status = "error"
                    break
                current = route["to"]
        except Exception as exc:
            answer = f"Workflow failed: {type(exc).__name__}: {exc}"
            status = "error"
        finally:
            try:
                if scratchpad_started:
                    try:
                        squad_scratchpad.finish(trace_id, status)
                    except (OSError, ValueError, KeyError) as exc:
                        status = "error"
                        answer = f"Could not finish the run scratchpad: {exc}\n\nLast result:\n{answer}"
                run_results.save(trace_id, {
                    "trace_id": trace_id, "squad_id": squad_id, "pattern": "rules",
                    "status": status, "final_answer": answer, "execution_trace": steps,
                })
                telemetry_bus.log_event(trace_id, "RUN_COMPLETE", "orchestrator", squad_id,
                                        {"status": status, "duration_ms": int((time.monotonic() - started) * 1000)})
                telemetry_bus.finish_trace(trace_id)
            finally:
                self._capacity.release()

    def start(self, request: OrchestrationRequest) -> dict[str, str]:
        """Validate and queue a run; returns its new ``trace_id`` and ``squad_id``."""
        squad = squad_registry.get_squad(request.squad_id or "")
        if squad is None:
            raise ValueError("A registered squad_id is required.")
        squad_registry._validate_definition(
            squad["name"], squad["primary_agent"], list(squad.get("subagents") or [])
        )
        if request.workflow_action != "all" and squad["squad_id"] != CODE_SQUAD_ID:
            raise ValueError("Plan, Build, Test, and Fix actions are only available for code-squad.")
        editor_code = request.parameters.get("editor_code", "")
        if not isinstance(editor_code, str):
            raise ValueError("The editor_code parameter must be text.")
        if len(editor_code.encode("utf-8")) > MAX_EDITOR_CONTENT_BYTES:
            raise EditorBufferTooLargeError("The CodeBuilder editor buffer exceeds the 1 MB workflow limit.")
        request.pattern = squad_registry.normalize_pattern(request.pattern or squad["default_pattern"])
        if squad["squad_id"] != CODE_SQUAD_ID:
            pipeline_registry.ensure_runnable(request.pattern)
            if request.pattern == "lead":
                LeadPattern.pipeline_for(squad)  # refuse a squad with no lead or a broken pipeline up front
        if not self._capacity.acquire(blocking=False):
            raise RunCapacityError("Orchestration capacity is full. Try again after a run completes.")
        request.trace_id = f"tr_{uuid.uuid4().hex}"
        try:
            codebuilder_run_state.begin(
                request.trace_id,
                editor_code,
                user_query=request.user_query,
                workflow_action=request.workflow_action,
                editor_path=str(request.parameters.get("editor_path") or ""),
            )
            telemetry_bus.initialize_trace(request.trace_id)
            self._executor.submit(self._run_background, request)
        except Exception:
            # If trace initialization fails, do not leave a stale editor buffer behind.
            codebuilder_run_state.discard(request.trace_id)
            self._capacity.release()
            raise
        return {"trace_id": request.trace_id, "squad_id": squad["squad_id"]}

    def _run_background(self, request: OrchestrationRequest) -> None:
        trace_id = request.trace_id or ""
        try:
            pipeline_registry.run_orchestration(request)
        except Exception:
            if squad_scratchpad.get(trace_id) is not None:
                squad_scratchpad.finish(trace_id, "error")
            history = telemetry_bus.get_trace_history(trace_id)
            run_results.save(
                trace_id,
                {
                    "trace_id": request.trace_id,
                    "squad_id": request.squad_id,
                    "status": "error",
                    "final_answer": "Workflow failed. See the execution trace for details.",
                    "result_payload": None,
                    "execution_trace": [],
                },
            )
            if not any(event["event_type"] == "RUN_COMPLETE" for event in history):
                receiver = request.squad_id or "orchestrator"
                telemetry_bus.log_event(
                    trace_id, "ERROR", "orchestrator", receiver,
                    {"error": "Orchestration execution failed", "status": "error"},
                )
                telemetry_bus.log_event(
                    trace_id, "RUN_COMPLETE", "orchestrator", receiver,
                    {"status": "error", "duration_ms": 0},
                )
                telemetry_bus.finish_trace(trace_id)
        finally:
            self._capacity.release()


telemetry_bus = TelemetryBus()
run_results = OrchestrationRunResults()
codebuilder_run_state = CodeBuilderRunState()
squad_registry = SquadRegistry()
code_handoffs = CodeHandoffNormalizer()
subagent_runner = SubAgentRunner()
rag_retriever = RagRetriever()
code_squad_pipeline = CodeSquadPipeline()
pipeline_registry = PipelineRegistry()
run_service = OrchestrationRunService()


def _announce_scratchpad_entry(run_id: str, entry: dict[str, Any], version: int, active: bool) -> None:
    """SCRATCHPAD_ENTRY on the run's stream for each entry posted while the run is active."""
    if active and telemetry_bus.has_trace(run_id):
        telemetry_bus.log_event(run_id, "SCRATCHPAD_ENTRY", entry.get("author") or "orchestrator", "scratchpad", {
            "entry_id": entry.get("id"), "kind": entry.get("kind"), "author": entry.get("author"),
            "version": version,
        })


squad_scratchpad.add_listener(_announce_scratchpad_entry)
