"""The data the micro agents component passes around, and the host it is given.

A micro agent is a small, super-focused LLM helper: one job, its own few tools, one item at a time,
a JSON answer that Python checks. Roles:

    checker  judges an item: {"verdict": "pass" | "fail" | "unclear", "reason": "...", "quotes": [...]}
    editor   rewrites an item: {"text": "...", "changes": [...]}; Python rejects added facts
    finder   finds something with a tool: {"answer": "...", "quotes": [...]} (novous_steps bridge)
    worker   does the sub-agent's job with its skill commands: {"script", "command", "args"} per command;
             Python runs each one and its status is the commands' own RESULT lines

A checker or worker may list skills and commands (from library/skills-for-agents): Python has the model
call each command, checks the call, runs it and reads its status. A checker with commands is a tester:
any command that is not PASS fails it, whatever the model says.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

ROLES = ("checker", "editor", "finder", "worker")
INPUTS = ("work", "claims", "tool_calls", "code", "task")
MAX_TOOLS = 5
MAX_COMMANDS = 2                         # skill commands one micro agent runs (a worker or a tester)
MAX_ITEMS = 12
PASS, FAIL, UNCLEAR, ERROR = "pass", "fail", "unclear", "error"


@dataclass
class MicroAgentDef:
    """One micro agent, as its YAML file defines it."""

    id: str
    name: str
    role: str = "checker"
    focus: str = ""
    model: str = ""                      # "" = the host's default
    tools: list[str] = field(default_factory=list)
    input: str = "work"
    max_items: int = 6
    example: str = ""
    prompt: str = ""                     # "" = the generic prompt (template)
    policy: dict[str, Any] = field(default_factory=dict)
    always_run: list[str] = field(default_factory=list)  # micro tools Python runs on every item, before the answer
    # "tool.field" rules: when an always_run tool's JSON output has that field set (a non-empty list,
    # text or true), Python fails the item without asking the model, e.g. check_claimed_tools.invented.
    fail_when: list[str] = field(default_factory=list)
    # Where a checker's quotes must come from: "any" (the item, its evidence or the task) or "evidence"
    # (only the evidence), so a pass cannot rest on the sub-agent's own words.
    quotes_from: str = "any"
    # Skills it runs ("<kind>/<category>/<skill>", from squad/ or micro-agents/) and the commands it must run,
    # in order ("name" or "<skill-id>:name"): a worker needs both; a checker with them is a tester.
    skills: list[str] = field(default_factory=list)
    commands: list[str] = field(default_factory=list)
    path: str = ""                       # where it was loaded from (not saved in the file)


@dataclass
class MicroItem:
    """One thing a micro agent looks at: a sentence, a code block, the work, or a tool result."""

    label: str
    text: str
    evidence: str = ""                   # e.g. the real tool result the item must agree with
    verdict: str = ""                    # set when Python decided the item without the model


@dataclass
class MicroResult:
    """What one micro agent concluded over its items."""

    micro_id: str
    name: str
    role: str
    status: str = PASS                   # pass | fail | unclear | error
    items: list[dict[str, Any]] = field(default_factory=list)  # per item: label, status, reason, quotes, problems
    text: str | None = None              # an editor's checked new version of the work
    answer: str = ""                     # a finder's answer
    seconds: float = 0.0
    trace: list[dict[str, Any]] = field(default_factory=list)
    # The skill commands it ran: ("run_skill", the result JSON), so later micro agents and the Lead see them.
    tool_results: list[tuple[str, str]] = field(default_factory=list)

    def reasons(self) -> list[str]:
        return [f"{item['label']}: {item.get('reason') or '; '.join(item.get('problems') or [])}"
                for item in self.items if item.get("status") in (FAIL, ERROR)]


@dataclass
class GroupResult:
    """The micro agents of one sub-agent, run in parallel, combined by Python."""

    status: str = PASS                   # fail when any checker failed
    results: list[MicroResult] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    text: str | None = None              # the edited work, when an editor's edit passed


@dataclass
class PairResult:
    """Two micro agents run in parallel on one task for the Lead."""

    first: MicroResult
    second: MicroResult
    agree: bool = False
    summary: str = ""


@dataclass
class ToolContext:
    """What a micro tool may look at, given by the host and never shown to the model: the tool
    results of the sub-agent's current turn and of the whole run (novous_steps ToolResult items,
    with .tool, .content, .args and .agent), each tool's spec, and the names of every known tool."""

    turn: list = field(default_factory=list)
    run: list = field(default_factory=list)
    tool_spec: Callable[[str], Any] = lambda name: None
    known_tools: list[str] = field(default_factory=list)


Ask = Callable[[list[dict[str, str]], dict[str, Any]], dict[str, Any]]


class MicroHost(Protocol):
    """What Novous (or any host) gives the component. The skill methods are needed only by micro agents that
    run skill commands (workers and testers)."""

    default_model: str

    def ask_for(self, model: str) -> Ask: ...                 # a schema-forced model call
    def call_tool(self, name: str, args: dict[str, Any]) -> str: ...
    def tool_spec(self, name: str) -> Any: ...                # novous_steps ToolSpec or None
    def tool_exists(self, name: str) -> bool: ...
    # The "## Skills" text with the exact call of each of these commands.
    def skill_prompt(self, skills: list[str], commands: list[str]) -> str: ...
    # Run one skill command for micro agent micro_id: the run_skill result JSON {status, result, problem?, ...}.
    def run_skill(self, micro_id: str, skills: list[str], commands: list[str], script: str, command: str,
                  args: Any) -> str: ...


# Checks a definition's skills and commands: (skills, commands) -> problems.
SkillCheck = Callable[[list[str], list[str]], list[str]]
