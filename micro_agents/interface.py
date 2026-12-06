"""The micro-agent interface: the one module Novous imports from this component.

Definitions:   load(roots, tool_exists, skill_check), get(micro_id, roots, tool_exists, skill_check),
               validate_text(text, tool_exists, skill_check), save_text(text, root, tool_exists, skill_check),
               delete(micro_id, root), to_yaml(defn), template_text()
               (skill_check(skills, commands) -> problems: the host checks a worker's or tester's skills)
Prompts:       build_prompt(defn, specs)
Micro tools:   MICRO_TOOLS, MICRO_TOOL_CATEGORIES, micro_tool_spec(name), call_micro_tool(name, args, ctx),
               micro_tool_signature(name), micro_tool_source(name), ToolContext
Running:       items_for(defn, work, task, tool_results, known_tools), run_micro(defn, items, host, task),
               run_group(defns, host, work, task, tool_results, known_tools),
               run_pair(defns, host, task, work, tool_results, known_tools)

The host (contract.MicroHost) gives the component its model call, tool call and tool specs; the
component imports only the standard library, PyYAML and novous_steps.interface.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Iterable

from . import definitions, micro_tools, runner
from .contract import (ERROR, FAIL, INPUTS, MAX_COMMANDS, PASS, ROLES, UNCLEAR, GroupResult, MicroAgentDef, MicroHost,
                       MicroItem, MicroResult, PairResult, SkillCheck, ToolContext)
from .prompt import ANSWER_SCHEMAS, GENERIC_PROMPT, build_prompt, command_prompt

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_FILE = "_template.yaml"

__all__ = ["ANSWER_SCHEMAS", "ERROR", "FAIL", "GENERIC_PROMPT", "INPUTS", "MAX_COMMANDS", "PASS", "ROLES", "UNCLEAR",
           "GroupResult", "SkillCheck",
           "MicroAgentDef", "MicroHost", "MicroItem", "MicroResult", "PairResult", "build_prompt", "command_prompt", "delete", "get",
           "items_for", "load", "run_group", "run_micro", "run_pair", "save_text", "template_text", "to_yaml",
           "validate_text"]

load = definitions.load_all
to_yaml = definitions.to_yaml
delete = definitions.delete
items_for = runner.split_items
run_micro = runner.run_micro
run_group = runner.run_group
run_pair = runner.run_pair
MICRO_TOOLS = micro_tools.TOOLS            # name -> MicroTool (category, function, params, auto_args)
MICRO_TOOL_CATEGORIES = micro_tools.CATEGORIES
micro_tool_spec = micro_tools.spec_of
call_micro_tool = micro_tools.call          # call_micro_tool(name, args, ctx)
micro_tool_signature = micro_tools.signature
micro_tool_source = micro_tools.source      # for "View Python code"


def get(micro_id: str, roots: Iterable[Path], tool_exists: Callable[[str], bool] | None = None,
        skill_check: SkillCheck | None = None) -> MicroAgentDef | None:
    return definitions.load_all(roots, tool_exists, skill_check).get(str(micro_id or ""))


def validate_text(text: str, tool_exists: Callable[[str], bool] | None = None,
                  skill_check: SkillCheck | None = None) -> dict:
    """{"ok", "problems", "warnings", "definition"} for YAML text, without saving it."""
    try:
        defn, problems, warnings = definitions.validate(definitions.parse(text), tool_exists, skill_check)
    except ValueError as exc:
        return {"ok": False, "problems": [str(exc)], "warnings": [], "definition": None}
    return {"ok": defn is not None, "problems": problems, "warnings": warnings, "definition": defn}


def save_text(text: str, root: Path, tool_exists: Callable[[str], bool] | None = None,
              skill_check: SkillCheck | None = None) -> tuple[MicroAgentDef, list[str]]:
    return definitions.save(text, root, tool_exists, skill_check)


def template_text(library_root: Path) -> str:
    """The generic micro agent definition users start from (library/micro_agents/_template.yaml)."""
    path = Path(library_root) / TEMPLATE_FILE
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return ("id: my-micro-agent\nname: My micro agent\nrole: checker\nfocus: Check one thing.\ntools: []\n"
            "input: work\nmax_items: 6\n")
