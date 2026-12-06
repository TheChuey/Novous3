"""Checks in Python: is a call allowed, and does a reply quote only RESULT lines a command printed?"""
from __future__ import annotations

import json
import re
from typing import Any, Iterable

from .contract import Skill, SkillCall

ROOT_PREFIXES = ("library/skills-for-agents/", "skills-for-agents/", "library/squad-skills/")
PLACEHOLDER_RE = re.compile(r"^\s*<[^<>]*>\s*$")
ANY_RESULT_RE = re.compile(r"RESULT:\s*(PASS|BLOCKED|ERROR)\b[ \t]*([A-Za-z_][A-Za-z0-9_]*)?[^\r\n]*")


def normalise_script(script: str) -> str:
    """The script as the prompt shows it: forward slashes, no leading ./ or library/skills-for-agents/."""
    text = str(script or "").strip().strip("\"'`").replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    lower = text.lower()
    for prefix in ROOT_PREFIXES:
        index = lower.find(prefix)
        if index >= 0:
            return text[index + len(prefix):]
    return text


def parse_args(args: Any) -> tuple[dict[str, Any], list[str]]:
    """run_skill's args: an object, a JSON object text, or nothing."""
    if args in (None, "", {}):
        return {}, []
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            return {}, ['"args" must be a JSON object such as {"files": "README.md"}, or left out.']
    if not isinstance(args, dict):
        return {}, ['"args" must be a JSON object such as {"files": "README.md"}, or left out.']
    bad = [key for key, value in args.items() if not isinstance(value, (str, int, float, bool))]
    if bad:
        return {}, [f"argument values must be text, numbers or true/false: {', '.join(map(str, bad))}."]
    return {str(key): value for key, value in args.items()}, []


def _scripts_text(skills: Iterable[Skill]) -> str:
    return "; ".join(f"{skill.script_path(cmd.script)} ({cmd.name})" for skill in skills for cmd in skill.commands)


def check_call(skills: list[Skill], script: str, command: str, args: Any = None) -> tuple[SkillCall | None, list[str]]:
    """The call when the agent may make it: the skill is one of its own and has no problems, the script
    is listed in its SKILL.md, the command is one of the script's public functions, and the arguments
    are that function's (required ones given, no placeholders left)."""
    path = normalise_script(script)
    skill = next((item for item in skills if path.startswith(f"{item.id}/")), None)
    if skill is None:
        mine = _scripts_text(skills)
        return None, [f'"{script}" is not a script of your skills.'
                      + (f" Your skill commands: {mine}." if mine else " You have no skills.")]
    if skill.problems:
        return None, [f"The skill {skill.id} cannot run until its problems are fixed: {'; '.join(skill.problems)}"]
    rel = path[len(skill.id) + 1:]
    if rel not in skill.scripts:
        return None, [f'"{rel}" is not one of the scripts of {skill.id}: {", ".join(skill.scripts)}.']
    name = str(command or "").strip().removesuffix("()")
    found = skill.command(rel, name)
    if found is None:
        names = ", ".join(cmd.name for cmd in skill.commands if cmd.script == rel)
        return None, [f'"{name}" is not a command of {skill.script_path(rel)}. Its commands: {names}.']
    values, problems = parse_args(args)
    if problems:
        return None, problems
    known = {param.name for param in found.params}
    unknown = sorted(set(values) - known)
    if unknown:
        allowed = ", ".join(sorted(known)) or "none"
        return None, [f"{name} takes no argument {', '.join(unknown)}; its arguments: {allowed}."]
    missing = [param.name for param in found.params if param.required and param.name not in values]
    if missing:
        return None, [f"{name} needs the argument{'s' if len(missing) != 1 else ''} {', '.join(missing)}."]
    placeholders = [key for key, value in values.items() if isinstance(value, str) and PLACEHOLDER_RE.match(value)]
    if placeholders:
        return None, [f"{', '.join(placeholders)} still {'is a placeholder' if len(placeholders) == 1 else 'are placeholders'}"
                      " in angle brackets: give the real value."]
    return SkillCall(skill, found, values), []


def result_lines(text: str) -> list[tuple[str, str, str]]:
    """Every RESULT line in a text: (status, command or "", the whole line)."""
    return [(match.group(1), match.group(2) or "", match.group(0).strip())
            for match in ANY_RESULT_RE.finditer(str(text or ""))]


def reply_problems(reply: str, printed: Iterable[str]) -> list[str]:
    """RESULT lines the reply quotes that no command printed: the status and the command name of each
    quoted line must match a line a command really printed in this task. Only the head is compared,
    so an honest reply that shortens or rewords the summary is never failed."""
    real = [line for text in printed for line in result_lines(text)]
    problems = []
    for status, command, line in result_lines(reply):
        same = [item for item in real if item[0] == status and (not command or item[1] == command)]
        if same:
            continue
        other = next((item for item in real if command and item[1] == command), None)
        if other:
            problems.append(f'Your reply says "{line}", but {command} printed "{other[2]}".')
        elif real:
            problems.append(f'Your reply says "{line}", but no command printed that; '
                            f"the commands printed: {'; '.join(item[2] for item in real)}.")
        else:
            problems.append(f'Your reply says "{line}", but no skill command ran in this task.')
    return problems
