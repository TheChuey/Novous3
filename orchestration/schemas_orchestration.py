"""Pydantic schemas for generic orchestration tasks and the Code Development Squad."""

from dataclasses import dataclass, field
from typing import Any, List, Literal, Optional

from pydantic import BaseModel, Field


class TraceStep(BaseModel):
    step_number: int
    agent_id: str
    phase: str
    status: str
    details: str
    error_reason: Optional[str] = None
    timestamp: str


class OrchestrationRequest(BaseModel):
    trace_id: Optional[str] = Field(
        default=None,
        max_length=80,
        pattern=r"^[A-Za-z0-9_.-]+$",
        description="Optional trace ID assigned by the orchestration service",
    )
    squad_id: Optional[str] = Field(
        default=None, description="Registered squad to associate with this run"
    )
    pattern: Optional[Literal["sequential", "fanout", "router", "lead"]] = Field(
        default=None,
        description=(
            "Execution strategy; leave unset for the squad default. 'fanout' and 'router' are legacy "
            "aliases for 'sequential'. 'lead' squads cannot run until the Lead loop is built."
        ),
    )
    primary_agent: str = Field(
        default="", description="Main user-facing agent ID from library/; empty for leadless squads"
    )
    subagents: List[str] = Field(
        default_factory=list,
        description="Ordered sub-agent IDs from library/.",
    )
    workflow_action: Literal["all", "plan", "build", "test", "fix", "troubleshoot"] = Field(
        default="all",
        description="Code Development Squad action; 'troubleshoot' is an alias for 'fix'.",
    )
    user_query: str = Field(..., description="User query or task prompt")
    parameters: dict[str, Any] = Field(default_factory=dict, description="Custom parameters")


# 'lead' is accepted so the registry can explain that Lead squads live in squad folders.
SquadPattern = Literal["sequential", "fanout", "router", "lead"]


class SquadCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    primary_agent: str = Field(default="", max_length=80, description="Primary agent; empty for leadless squads")
    subagents: List[str] = Field(default_factory=list, max_length=20)
    default_pattern: SquadPattern = Field(
        default="sequential",
        description="Execution is always sequential; fanout and router are accepted as legacy aliases.",
    )
    max_parallel: int = Field(
        default=1, ge=1, le=4,
        description="Deprecated compatibility field; squad steps always run sequentially.",
    )


class SquadUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)
    primary_agent: Optional[str] = Field(default=None, max_length=80)
    subagents: Optional[List[str]] = Field(default=None, max_length=20)
    default_pattern: Optional[SquadPattern] = Field(
        default=None,
        description="Execution is always sequential; fanout and router are accepted as legacy aliases.",
    )
    max_parallel: Optional[int] = Field(
        default=None, ge=1, le=4, description="Deprecated compatibility field; execution is sequential."
    )


class SubagentCreateRequest(BaseModel):
    subagent_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field(default="", max_length=500)
    folder: str = Field("", max_length=200, description="library/ subfolder, e.g. squads/planning (default uncategorized)")


class OrchestrationResponse(BaseModel):
    trace_id: str
    pattern: str
    query: str
    status: str
    final_answer: str
    result_payload: Optional[Any] = None
    execution_trace: List[TraceStep] = Field(default_factory=list)


@dataclass
class CodeSquadRunContext:
    """Mutable state of one Code Development Squad run."""

    trace_id: str
    request: OrchestrationRequest
    code: str
    plan: str = ""
    model: str | None = None
    last_test: dict[str, Any] | None = None
    steps: list[TraceStep] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def query(self) -> str:
        return self.request.user_query


class MicroExpectation(BaseModel):
    """A test condition's expected input and output. Every field is optional."""

    tool: Optional[str] = Field(default=None, max_length=80, description="The tool the micro agent should call")
    args: dict[str, str] = Field(default_factory=dict, description="Each argument should contain this text")
    answer_contains: List[str] = Field(default_factory=list, max_length=20, description="Each should be in the answer")
    status: Optional[Literal["pass", "fail", "error"]] = Field(default=None, description="The verdict it should end with")


class MicroToolCheckRequest(BaseModel):
    """Run one micro agent tool check (novous_steps bridge) for development."""

    task: str = Field(..., min_length=1, max_length=2000, description="What the micro agent should find out")
    tools: List[str] = Field(..., min_length=1, max_length=8, description="Tool names it may call")
    model: Optional[str] = Field(default=None, max_length=120, description="Ollama model; Novous's default if empty")
    expect: Optional[MicroExpectation] = Field(default=None, description="Compare the run with this test condition")


class MicroTestCase(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    task: str = Field(..., min_length=1, max_length=2000)
    tools: List[str] = Field(..., min_length=1, max_length=8)
    expect: MicroExpectation = Field(default_factory=MicroExpectation)


class MicroTestCases(BaseModel):
    cases: List[MicroTestCase] = Field(default_factory=list, max_length=100)


class MicroAgentText(BaseModel):
    yaml: str = Field(..., min_length=1, max_length=20_000, description="A micro agent definition in YAML")
    squad_id: Optional[str] = Field(default=None, max_length=64, description="Save in this squad's micro/ folder")


class MicroAgentTest(BaseModel):
    micro_id: Optional[str] = Field(default=None, max_length=64)
    yaml: Optional[str] = Field(default=None, max_length=20_000, description="Test unsaved YAML instead of a saved one")
    squad_id: Optional[str] = Field(default=None, max_length=64)
    work: str = Field(default="", max_length=20_000, description="A result to check (what a sub-agent would reply)")
    task: str = Field(default="", max_length=2000)
