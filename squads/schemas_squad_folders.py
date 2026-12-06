"""Data contracts for squad-folder management."""

from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field


class SquadRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    description: str = ""


class SquadRenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    new_name: str = Field(..., min_length=1, max_length=64)


class FolderAgentDraft(BaseModel):
    """One agent in a squad-folder save: the lead (Markdown) or a sub-agent member (YAML)."""

    agent_id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field(default="", max_length=500, description="One-line role")
    model: str = Field(default="", max_length=100, description="Empty keeps the current model (new agents get the default)")
    tools: List[str] = Field(default_factory=list, max_length=40)
    prompt: Optional[str] = Field(
        default=None, max_length=100_000,
        description="Prompt body; None keeps an existing agent's prompt and is not allowed for a new agent",
    )
    # Tool-use settings for a sub-agent (None keeps what its file has): the reminder appended to its
    # message every turn, and require_tool_call (a reply without a tool call gets a correction, then a
    # fresh retry, then the task fails).
    remind_every_turn: Optional[bool] = None
    tool_reminder: Optional[str] = Field(default=None, max_length=2000)
    require_tool_call: Optional[bool] = None
    # Skills a sub-agent runs with run_skill ("<kind>/<category>/<skill>", library/skills-for-agents); None keeps
    # what its file has, [] removes them all.
    skills: Optional[List[str]] = Field(default=None, max_length=10)
    # Skill commands the sub-agent must run before its reply counts in a squad run ("name" or
    # "<skill-id>:name"); None keeps what its file has, [] removes them.
    required_commands: Optional[List[str]] = Field(default=None, max_length=10)
    renamed_from: Optional[str] = Field(
        default=None, max_length=64,
        description="The saved id this agent had: its file in this squad's folder is renamed to agent_id "
                    "(every other setting in it is kept) and the old file moves to library/.trash",
    )


class PipelineNodeDraft(BaseModel):
    agent: str = Field(..., min_length=1, max_length=64)
    max_calls: Optional[int] = Field(default=None, ge=1, le=20)
    timeout_s: Optional[int] = Field(default=None, ge=10, le=3600)


class PipelineDraft(BaseModel):
    nodes: List[PipelineNodeDraft] = Field(default_factory=list, max_length=20)
    edges: List[List[str]] = Field(default_factory=list, max_length=80)
    limits: Dict[str, int] = Field(default_factory=dict)
    layout: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    # Micro agents attached in the diagram: {sub-agent id: [micro id, ...]} and {lead id: [[id, id], ...]}.
    micro: Dict[str, List[Union[str, List[str]]]] = Field(default_factory=dict)


class SquadFolderSave(BaseModel):
    """The whole squad-builder draft, saved in one call to ``PUT /api/squads/{squad_id}``."""

    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field(default="", max_length=500)
    objective: str = Field(default="", max_length=2000)
    lead: FolderAgentDraft
    members: List[FolderAgentDraft] = Field(default_factory=list, max_length=20)
    knowledge_branch: str = Field(
        default="", max_length=64, pattern=r"^[A-Za-z0-9_-]*$",
        description="The knowledge branch the squad's members search when they name none ('' = the selected branch)",
    )
    pipeline: Optional[PipelineDraft] = Field(
        default=None, description="None derives a linear pipeline from the members' order"
    )


class SquadDraftSave(BaseModel):
    """The builder's unsaved work for a squad, kept so an unfinished squad can be continued later."""

    data: Dict[str, Any]
    base: str = Field(default="", max_length=64, description="The squad.json version the draft started from")
