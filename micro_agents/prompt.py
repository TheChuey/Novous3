"""The generic micro agent prompt, filled from a definition, and each role's answer schema.

A definition usually sets only name, focus, tools, input and example; the rules that keep a small
model honest (one job, evidence only, exact quotes, "unclear" instead of a guess, JSON only) are in
the generic prompt. A definition may write its own prompt with the same {slots}.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .contract import MicroAgentDef

GENERIC_PROMPT = """# {name}

## Your one job
{focus}

## What you receive
One item at a time: {input_description}. {tools_line}

## Rules
- Do only your one job. Ignore everything else in the item.
- Use only the item and your tool results, never your own memory.
- Quote the exact words your answer rests on.
- If you cannot decide from the evidence, answer "unclear". Never guess.
- Keep your reason to one sentence.

## Example
{example}

## Answer
Reply with JSON only, in this shape: {answer_shape}"""

INPUT_DESCRIPTIONS = {
    "work": "the sub-agent's whole result",
    "claims": "one sentence from the sub-agent's result that states a fact (a name, a number, a date or a quote)",
    "tool_calls": "the sub-agent's result together with one tool result it was given; check the result reports that "
                  "tool result faithfully",
    "code": "one block of code from the sub-agent's result, with the task it was written for",
    "task": "the task to carry out",
}

ANSWER_SCHEMAS: dict[str, dict[str, Any]] = {
    "checker": {"type": "object", "required": ["verdict", "reason", "quotes"], "properties": {
        "verdict": {"type": "string", "enum": ["pass", "fail", "unclear"]},
        "reason": {"type": "string"},
        "quotes": {"type": "array", "items": {"type": "string"}}}},
    "editor": {"type": "object", "required": ["text", "changes"], "properties": {
        "text": {"type": "string"},
        "changes": {"type": "array", "items": {"type": "string"}}}},
    "finder": {"type": "object", "required": ["answer", "quotes"], "properties": {
        "answer": {"type": "string"},
        "quotes": {"type": "array", "items": {"type": "string"}}}},
    # A worker (or a tester) running one skill command: the run_skill call itself.
    "worker": {"type": "object", "required": ["script", "command", "args"], "properties": {
        "script": {"type": "string"},
        "command": {"type": "string"},
        "args": {"type": "object"}}},
}

ANSWER_SHAPES = {
    "checker": '{"verdict": "pass" | "fail" | "unclear", "reason": "one sentence", "quotes": ["exact words from the item or evidence"]}',
    "editor": '{"text": "the whole item, edited", "changes": ["one line per change"]}',
    "finder": '{"answer": "...", "quotes": ["exact words from the tool result"]}',
    "worker": '{"script": "the script exactly as shown", "command": "the command", "args": {"name": "value"}}',
}

# What a micro agent that runs skill commands (a worker, or a checker with commands) is told while it runs
# them; a tester is then given the generic prompt to judge the result.
COMMAND_PROMPT = """# {name}

## Your one job
{focus}

{skills}

## Rules
- Run only your own command, exactly as shown above: copy its script and command, and fill any <argument>
  with the value the task or the work gives. Leave args as {{}} when the call shows none.
- Never write a RESULT line yourself: Novous runs the command and reads its RESULT line.

## Answer
Reply with JSON only, in this shape: {answer_shape}"""

SLOT = re.compile(r"\{(name|focus|input_description|tools_line|example|answer_shape)\}")


def answer_shape(defn: MicroAgentDef) -> str:
    """The answer shape the micro agent is shown; a checker whose quotes must come from the evidence is told so."""
    shape = ANSWER_SHAPES[defn.role]
    if defn.role == "checker" and defn.quotes_from == "evidence":
        shape = shape.replace("exact words from the item or evidence", "exact words from the Evidence, not from the item")
    return shape


def tools_line(defn: MicroAgentDef, specs: dict[str, Any] | None = None) -> str:
    """What the micro agent is told about its tools: the ones Python already ran for it (their results
    are in the Evidence) and the ones it may still call once."""
    if not defn.tools:
        return "You have no tools: decide from the item alone."
    ran = [tool for tool in defn.tools if tool in defn.always_run]
    left = [tool for tool in defn.tools if tool not in defn.always_run]
    parts = []
    for tool in left:
        spec = (specs or {}).get(tool)
        summary = getattr(spec, "summary", "") if spec is not None else ""
        parts.append(f"{tool}" + (f" ({summary.rstrip('.')})" if summary else ""))
    lines = []
    if ran:
        lines.append(f"Python already ran {', '.join(ran)} for you; their results are in the Evidence.")
    if parts:
        lines.append(f"You may call {' or '.join(parts)} once to find more evidence.")
    return " ".join(lines)


def build_prompt(defn: MicroAgentDef, specs: dict[str, Any] | None = None) -> str:
    """The definition's prompt (or the generic one) with its {slots} filled. Other braces stay as they are."""
    values = {
        "name": defn.name,
        "focus": defn.focus,
        "input_description": INPUT_DESCRIPTIONS.get(defn.input, defn.input),
        "tools_line": tools_line(defn, specs),
        "example": defn.example.strip() or "(none)",
        "answer_shape": answer_shape(defn),
    }
    return SLOT.sub(lambda match: values[match.group(1)], defn.prompt.strip() or GENERIC_PROMPT)


def item_message(defn: MicroAgentDef, label: str, text: str, evidence: str = "", task: str = "",
                 then: str = "") -> str:
    """The user message for one item; ``then`` replaces the closing "Reply with JSON" line."""
    parts = [f"Item ({label}):\n{text}"]
    if task:
        parts.insert(0, f"Task the work was for:\n{task}")
    if evidence:
        parts.append(f"Evidence:\n{evidence}")
    parts.append(then or f"Reply with JSON only: {answer_shape(defn)}")
    return "\n\n".join(parts)


def command_prompt(defn: MicroAgentDef, skills_text: str) -> str:
    """The system prompt while a micro agent runs its skill commands."""
    return (COMMAND_PROMPT.replace("{name}", defn.name).replace("{focus}", defn.focus)
            .replace("{skills}", skills_text.strip() or "## Skills\n(none could be loaded)")
            .replace("{answer_shape}", ANSWER_SHAPES["worker"]).replace("{{}}", "{}"))


def command_message(command: str, task: str = "", work: str = "", done: list[str] | None = None) -> str:
    """The user message asking for one command; ``done`` lists the RESULT lines of the commands it already ran."""
    parts = []
    if task:
        parts.append(f"Task the work was for:\n{task}")
    if work:
        parts.append(f"The sub-agent's result:\n{work}")
    if done:
        parts.append("Commands you already ran:\n" + "\n".join(f"- {line}" for line in done))
    parts.append(f"Run your command {command} now. Reply with JSON only: {ANSWER_SHAPES['worker']}")
    return "\n\n".join(parts)


def schema_text(role: str) -> str:
    return json.dumps(ANSWER_SCHEMAS[role])
