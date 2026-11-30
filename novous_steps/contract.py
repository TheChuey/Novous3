"""The contract between Novous and this component: the data each side gives the other, and the
error policy.

This module and every module in the package use only the Python standard library and import
nothing from Novous, so the package can be copied out together with the agents that use it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, NamedTuple

# --- The error policy, in one place -------------------------------------------------------------
# attempts:      how many tries a micro agent (or a Python step that raised) gets in all.
# on_exhausted:  the status once every attempt has failed: "error" (stop and report) or "fail"
#                (let the squad's own loop send the work back).
# Later, a micro agent or a Python script will carry its own policy in its configuration; until
# then everything reads this one.
POLICY: dict[str, Any] = {"attempts": 2, "on_exhausted": "error"}

PASS, FAIL, ERROR = "pass", "fail", "error"


# --- Pipeline steps -------------------------------------------------------------------------------

class ToolResult(NamedTuple):
    """One tool call's raw result, recorded by the host while the squad ran."""

    tool: str      # the tool's name, for example factual_lookup
    content: str   # exactly what the tool returned (usually JSON text)
    args: str = ""   # the arguments it was called with, as JSON ("" when not recorded)
    agent: str = ""  # the agent that called it ("" when not recorded)


@dataclass(frozen=True)
class StepInput:
    """Everything a step may look at. The host builds it from the squad run."""

    task: str = ""          # the Lead's task text for this step
    request: str = ""       # the user's request (the run's objective)
    work_text: str = ""     # the latest agent result the step acts on ("" when there is none)
    work_label: str = ""    # how messages name that result, for example "T4 (review_writer)"
    tool_results: tuple[ToolResult, ...] = ()  # every tool result recorded in this run, oldest first


@dataclass(frozen=True)
class StepOutput:
    """What a step returns to the host."""

    ok: bool                 # False fails the task, so the Lead can send the agent back
    message: str             # what the Lead (and an agent sent back) reads
    text: str | None = None  # a new version of the work: later steps act on it and Save to file saves it
    error: bool = False      # True: the step itself broke (after every attempt), not the work


# --- Tools: what a tool's docstring promises ------------------------------------------------------

@dataclass(frozen=True)
class Field:
    """One key of a documented JSON shape."""

    optional: bool = False                 # written "key?" in the docstring
    items: "dict[str, Field] | None" = None  # for "key: [{...}]": the shape of each list item
    is_list: bool = False                  # "key: [...]"


@dataclass(frozen=True)
class ToolSpec:
    """What a tool's signature and docstring promise: built by toolspec.spec_from()."""

    name: str
    summary: str = ""                                       # the docstring's first line
    params: dict[str, dict[str, Any]] = field(default_factory=dict)  # name -> {"required": bool, "choices": [..]}
    returns: dict[str, Field] | None = None                 # from "Returns JSON: {...}"; None when not documented


@dataclass(frozen=True)
class ToolCall:
    tool: str
    args: dict[str, Any]
    output: str = ""
    error: str = ""          # set when the tool raised


@dataclass
class Verdict:
    """The result of a check, or of a whole micro agent run."""

    status: str = PASS                                  # pass | fail | error
    problems: list[str] = field(default_factory=list)
    attempts: int = 1

    @property
    def ok(self) -> bool:
        return self.status == PASS


# --- The micro agent bridge -----------------------------------------------------------------------

# ask(messages, json_schema) -> the model's JSON reply, parsed. Raise ValueError for a reply that is
# not valid JSON. The host chooses the model.
Ask = Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]]
# call_tool(name, args) -> the tool's output text. Raise for a failed call.
CallTool = Callable[[str, dict[str, Any]], str]


@dataclass
class BridgeRun:
    """Everything one micro agent run did, for the host, the builder and tests."""

    verdict: Verdict
    answer: str = ""
    quotes: list[str] = field(default_factory=list)
    call: ToolCall | None = None
    trace: list[dict[str, Any]] = field(default_factory=list)  # every message, call and check, in order
