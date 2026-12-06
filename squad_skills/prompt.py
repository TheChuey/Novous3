"""The "## Skills" section Novous puts into an agent's prompt.

The model runs commands written in its own prompt; it does not reliably copy them from a file it is told
to read. So the section holds each skill's "For the agent" text and the exact run_skill call for every
command, built from SKILL.md and the scripts every time the agent is loaded.
"""
from __future__ import annotations

import json

from .contract import Command, Skill

RULES = (
    "Run a skill command with the run_skill tool, exactly as shown below. Never write or copy a skill's code "
    "yourself, and never run it with run_python_code. Novous gives each command this run's assets and the work "
    "so far, and what it writes is saved in this run's output folder, so never pass a folder path unless a "
    "command has an argument that asks for one. The first line of every result is "
    '"RESULT: PASS ..." or "RESULT: BLOCKED ..."; report that line exactly as it was printed, and never write '
    "a RESULT line that no command printed."
)


def call_text(skill: Skill, command: Command) -> str:
    """The exact tool call, as JSON arguments."""
    data: dict[str, object] = {"script": skill.script_path(command.script), "command": command.name}
    args = {param.name: f"<{param.name}>" for param in command.params if param.required}
    if args:
        data["args"] = args
    return f"run_skill {json.dumps(data, ensure_ascii=False)}"


def _signature(command: Command) -> str:
    parts = [param.name if param.required else f"{param.name}={param.default}" for param in command.params]
    return f"{command.name}({', '.join(parts)})"


def skill_text(skill: Skill, only: set[str] | None = None) -> str:
    """One skill's block; ``only`` keeps just those command names (a micro agent runs only its own)."""
    lines = [f"### {skill.name} ({skill.id})", skill.description]
    if skill.for_agent:
        lines += ["", skill.for_agent]
    lines += ["", "Commands:"]
    for command in skill.commands:
        if only is not None and command.name not in only:
            continue
        lines.append(f"- {_signature(command)}: {command.summary or 'no description'}")
        lines.append(f"  {call_text(skill, command)}")
        optional = [param for param in command.params if not param.required]
        if optional:
            lines.append("  Optional args: " + ", ".join(f"{param.name} (default {param.default})" for param in optional))
    return "\n".join(lines)


def prompt_section(skills: list[Skill], commands: list[str] | None = None) -> str:
    """The whole section; "" when the agent has no runnable skill. ``commands`` keeps only those command
    names, and only the skills that have one of them."""
    only = set(commands) if commands is not None else None
    usable = [skill for skill in skills if skill.ok and skill.commands
              and (only is None or any(cmd.name in only for cmd in skill.commands))]
    if not usable:
        return ""
    return "\n\n".join(["## Skills", RULES, *(skill_text(skill, only) for skill in usable)])
