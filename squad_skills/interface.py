"""The one module Novous imports from this component: ``from squad_skills import interface as squad_skills``.

Library (library/skills-for-agents/<kind>/<category>/<skill>/):
    scan(root) -> [Kind], all_skills(root) -> {id: Skill}, find(root, ids, agent_kind) -> (skills, unknown, refused),
    allowed_kinds(agent_kind), source_files(skill) -> [(label, path)], stray_folders(root)
Calls:
    check_call(skills, script, command, args) -> (SkillCall | None, problems)
    run_staged(call, run_folders, execute) -> SkillResult    input/ and output/ filled, command run, results copied back
                                            (a works_in: output-folder skill runs in the run's output folder itself)
    build_call(call, folders) -> code       the host runs it (Novous: CodeBuilder) in a separate process
    read_result(stdout, stderr, exit_code, timed_out, seconds, call) -> SkillResult
Agents:
    prompt_section(skills, commands=None) -> the "## Skills" text for an agent's prompt (only those commands)
    reply_problems(reply, printed outputs) -> RESULT lines the reply quotes that no command printed
    command_problems(skills, names) -> names that are not one command of these skills (missing or ambiguous)
    find_command(skills, name) -> (Skill, Command) | None    "name" or "<skill-id>:name"
Tests:
    run_cases(skill, execute) -> (case results, problems)   tests/cases.json in throwaway folders
The windows the host shows when a run starts:
    PICK_FOLDER_SCRIPT, pick_folder_args(title, initial), read_picked(stdout) -> (folder | None, message)
    ASK_PATH_SCRIPT, ask_path_args(title, prompt, initial, none_label), read_path(stdout) -> (answered, path, message)
The windows a member opens in its own turn (built-in tools):
    check_destination(path, forbidden_roots) -> {ok, folder, exists, holds, lines, problem}   never creates it
    CHOOSE_DESTINATION_SCRIPT, choose_destination_args(title, prompt, initial, forbidden),
        read_destination(stdout) -> (folder | None, message)      check, then "Create here" / "Use this folder"
    ASK_CHOICE_SCRIPT, ask_choice_args(title, question, options, initial), read_choice(stdout) -> (answer | None,
        message); parse_options(text) -> [options]; match_option(answer, options) -> option | None

The host gives the component what it needs (where the skills are, how to run code, the folders); the
component never imports Novous.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

from . import checks, destination, flat, library, prompt, runner
from .contract import (ALLOWED_KINDS, BLOCKED, DEFAULT_TIMEOUT_S, ERROR, KINDS, MAX_TIMEOUT_S, PASS, RUNNABLE_KINDS,
                       WORK_FOLDERS, WORKS_IN, Category, Command, Folders, Kind, Param, Skill, SkillCall, SkillResult)

PACKAGE_DIR = Path(__file__).resolve().parent
PICK_FOLDER_SCRIPT = PACKAGE_DIR / "scripts" / "pick_folder.py"
ASK_PATH_SCRIPT = PACKAGE_DIR / "scripts" / "ask_path.py"
CHOOSE_DESTINATION_SCRIPT = PACKAGE_DIR / "scripts" / "choose_destination.py"
ASK_CHOICE_SCRIPT = PACKAGE_DIR / "scripts" / "ask_choice.py"

__all__ = ["ALLOWED_KINDS", "ASK_CHOICE_SCRIPT", "ASK_PATH_SCRIPT", "BLOCKED", "CHOOSE_DESTINATION_SCRIPT",
           "DEFAULT_TIMEOUT_S", "ERROR", "KINDS", "MAX_TIMEOUT_S",
           "PASS", "PICK_FOLDER_SCRIPT", "RUNNABLE_KINDS", "WORK_FOLDERS", "WORKS_IN", "Category", "Command", "Folders",
           "Kind", "Param", "Skill", "SkillCall", "SkillResult", "all_skills", "allowed_kinds", "ask_choice_args",
           "ask_path_args", "build_call", "check_call", "check_destination", "choose_destination_args",
           "command_problems", "find", "find_command", "load_skill", "match_option", "normalise_script",
           "parse_options", "pick_folder_args", "prompt_section", "read_choice", "read_destination", "read_path",
           "read_picked", "read_result", "reply_problems",
           "result_lines", "run_cases", "run_staged", "scan", "skill_ids", "source_files", "stray_folders"]

check_destination = destination.check_destination

scan = library.scan
all_skills = library.all_skills
load_skill = library.load_skill
stray_folders = library.stray_folders
run_staged = runner.run_staged
StageError = runner.StageError
check_call = checks.check_call
normalise_script = checks.normalise_script
reply_problems = checks.reply_problems
result_lines = checks.result_lines
build_call = runner.build_call
read_result = runner.read_result
flat_entries = flat.entries
flat_document = flat.document
flat_path_inside = flat.path_inside
flat_build_skill = flat.build_skill
flat_write_python = flat.write_python
prompt_section = prompt.prompt_section
call_text = prompt.call_text                # call_text(skill, command) -> 'run_skill {"script": ..., "command": ...}'


def skill_ids(value) -> list[str]:
    """The skill ids an agent file lists under skills: (strings only, each once, in order)."""
    items = value if isinstance(value, list) else [value] if isinstance(value, str) else []
    ids = [" ".join(str(item).split()).strip("/") for item in items if isinstance(item, str) and str(item).strip()]
    return list(dict.fromkeys(ids))


def allowed_kinds(agent_kind: str) -> tuple[str, ...]:
    """The kind folders an agent may take skills from: "subagent" (YAML) or "agent" (Markdown)."""
    return ALLOWED_KINDS.get(agent_kind, ())


def find(root: Path, ids: Iterable[str], agent_kind: str = "") -> tuple[list[Skill], list[str], list[str]]:
    """(the skills with these ids that this kind of agent may use, in order; the ids no skill has; the ids
    of skills in a kind folder this agent may not use). No agent_kind: every runnable kind is allowed."""
    known = library.all_skills(root)
    wanted = skill_ids(list(ids))
    allowed = allowed_kinds(agent_kind) if agent_kind else RUNNABLE_KINDS
    found = [known[item] for item in wanted if item in known]
    return ([skill for skill in found if skill.kind in allowed], [item for item in wanted if item not in known],
            [skill.id for skill in found if skill.kind not in allowed])


def find_command(skills: Iterable[Skill], name: str) -> tuple[Skill, Command] | None:
    """The one command called ``name`` among these skills ("<skill-id>:<command>" picks the skill); None
    when no skill has it or more than one does."""
    text = str(name or "").strip().removesuffix("()")
    skill_id, _, command = text.rpartition(":")
    found = [(skill, cmd) for skill in skills for cmd in skill.commands
             if cmd.name == command and (not skill_id or skill.id == skill_id.strip("/"))]
    return found[0] if len(found) == 1 else None


def command_problems(skills: Iterable[Skill], names: Iterable[str]) -> list[str]:
    """Why each name is not exactly one command of these skills (an agent's required_commands, a micro
    agent's commands); [] when all are."""
    skills = list(skills)
    problems = []
    for name in names:
        if find_command(skills, name) is not None:
            continue
        command = str(name or "").strip().rpartition(":")[2]
        owners = [skill.id for skill in skills if any(cmd.name == command for cmd in skill.commands)]
        if len(owners) > 1:
            problems.append(f"{name}: more than one skill has this command ({', '.join(owners)}); "
                            f"write it as <skill-id>:{command}.")
        else:
            mine = ", ".join(cmd.name for skill in skills for cmd in skill.commands) or "none"
            problems.append(f"{name}: not a command of these skills (their commands: {mine}).")
    return problems


def run_cases(skill: Skill, execute: runner.Execute) -> tuple[list[dict], list[str]]:
    """Run tests/cases.json; each case gets fresh throwaway run folders (deleted afterwards) and goes through
    the skill's input/ and output/ working folders like a real call."""
    results, problems = runner.run_cases(skill, execute, checks.check_call)
    return [result.as_dict() for result in results], problems


def source_files(skill: Skill) -> list[tuple[str, Path]]:
    """SKILL.md first, then each script, for "View skill"."""
    folder = Path(skill.folder)
    files = [(f"{skill.id}/{library.SKILL_FILE}", folder / library.SKILL_FILE)]
    files += [(f"{skill.id}/tests/cases.json", folder / "tests" / "cases.json")]
    files += [(skill.script_path(script), folder / script) for script in skill.scripts]
    return [(label, path) for label, path in files if path.is_file()]


def pick_folder_args(title: str, initial: str = "") -> list[str]:
    """The arguments for PICK_FOLDER_SCRIPT (the host chooses the interpreter)."""
    return [str(PICK_FOLDER_SCRIPT), "--title", str(title), "--initial", str(initial or "")]


def read_picked(stdout: str) -> tuple[str | None, str]:
    """(the chosen folder or None, a message) from the picker's JSON line."""
    line = next((item for item in reversed(str(stdout or "").splitlines()) if item.strip().startswith("{")), "")
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None, "The folder window gave no answer."
    if data.get("status") == "chosen" and str(data.get("folder") or "").strip():
        return str(data["folder"]), ""
    if data.get("status") == "cancelled":
        return None, "No output folder was chosen."
    return None, str(data.get("message") or "The folder window failed.")


def ask_path_args(title: str, prompt: str, initial: str = "", none_label: str = "") -> list[str]:
    """The arguments for ASK_PATH_SCRIPT, the window where the user types (or browses to) a folder path.
    none_label names the button for going without a folder ("No assets" when empty)."""
    args = [str(ASK_PATH_SCRIPT), "--title", str(title), "--prompt", str(prompt), "--initial", str(initial or "")]
    return args + (["--none-label", str(none_label)] if none_label else [])


def choose_destination_args(title: str, prompt: str, initial: str = "", forbidden: Iterable[str] = ()) -> list[str]:
    """The arguments for CHOOSE_DESTINATION_SCRIPT, the window that checks a project folder and confirms it."""
    args = [str(CHOOSE_DESTINATION_SCRIPT), "--title", str(title), "--prompt", str(prompt), "--initial", str(initial or "")]
    for root in forbidden:
        args += ["--forbidden", str(root)]
    return args


def read_destination(stdout: str) -> tuple[str | None, str]:
    """(the confirmed folder or None, a message) from the destination window's JSON line."""
    line = next((item for item in reversed(str(stdout or "").splitlines()) if item.strip().startswith("{")), "")
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None, "The project folder window gave no answer."
    if data.get("status") == "chosen" and str(data.get("folder") or "").strip():
        return str(data["folder"]), ""
    if data.get("status") == "cancelled":
        return None, "The project folder window was closed; no folder was chosen or made."
    return None, str(data.get("message") or "The project folder window failed.")


def parse_options(text) -> list[str]:
    """The options of a question, from one comma-separated text (or a list): trimmed, in order, no repeats."""
    items = text if isinstance(text, (list, tuple)) else str(text or "").split(",")
    options: list[str] = []
    for item in items:
        value = " ".join(str(item).split()).strip("\"'`")
        if value and value.lower() not in (option.lower() for option in options):
            options.append(value)
    return options


def match_option(answer, options: Iterable[str]) -> str | None:
    """The option an answer names (case and spaces ignored), or None."""
    wanted = " ".join(str(answer or "").split()).strip("\"'`").lower()
    return next((option for option in options if option.lower() == wanted), None)


def ask_choice_args(title: str, question: str, options: Iterable[str], initial: str = "") -> list[str]:
    """The arguments for ASK_CHOICE_SCRIPT, the window with one radio button per option."""
    args = [str(ASK_CHOICE_SCRIPT), "--title", str(title), "--question", str(question), "--initial", str(initial or "")]
    for option in options:
        args += ["--option", str(option)]
    return args


def read_choice(stdout: str) -> tuple[str | None, str]:
    """(the chosen option or None, a message) from the question window's JSON line."""
    line = next((item for item in reversed(str(stdout or "").splitlines()) if item.strip().startswith("{")), "")
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return None, "The question window gave no answer."
    if data.get("status") == "chosen" and str(data.get("answer") or "").strip():
        return str(data["answer"]), ""
    if data.get("status") == "cancelled":
        return None, "The question window was closed without an answer."
    return None, str(data.get("message") or "The question window failed.")


def read_path(stdout: str) -> tuple[bool, str, str]:
    """(answered, the path or "" for none, a message) from the path window's JSON line. answered is False when
    the window was closed, cancelled or failed."""
    line = next((item for item in reversed(str(stdout or "").splitlines()) if item.strip().startswith("{")), "")
    try:
        data = json.loads(line)
    except json.JSONDecodeError:
        return False, "", "The path window gave no answer."
    if data.get("status") == "chosen" and str(data.get("path") or "").strip():
        return True, str(data["path"]), ""
    if data.get("status") == "none":
        return True, "", "No assets for this run."
    if data.get("status") == "cancelled":
        return False, "", "The assets window was closed without an answer."
    return False, "", str(data.get("message") or "The path window failed.")
