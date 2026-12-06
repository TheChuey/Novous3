"""Micro agent definitions: YAML files, loaded, validated and saved.

Shared definitions live in library/micro_agents/<id>.yaml; a squad's own in
library/squads/<squad>/micro/<id>.yaml. Files whose name starts with "_" (the template) are not
definitions. The host passes the folders, so this module knows no Novous paths.
"""
from __future__ import annotations

import inspect
import re
from pathlib import Path
from typing import Callable, Iterable

import yaml

from .contract import INPUTS, MAX_COMMANDS, MAX_ITEMS, MAX_TOOLS, ROLES, MicroAgentDef, SkillCheck

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
PROMPT_WARN_CHARS = 800
FIELDS = ("id", "name", "role", "focus", "model", "tools", "always_run", "fail_when", "quotes_from", "input",
          "max_items", "policy", "example", "prompt", "skills", "commands")
QUOTES_FROM = ("any", "evidence")


def parse(text: str) -> dict:
    """The YAML mapping in ``text``; ValueError with a readable message otherwise."""
    try:
        data = yaml.safe_load(text or "")
    except yaml.YAMLError as exc:
        raise ValueError(f"The YAML could not be read: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("A micro agent definition is a YAML mapping (key: value lines).")
    return data


def _names(value) -> list[str] | None:
    """A list of non-empty strings (each once, in order), or None when the value is not one."""
    if value in (None, ""):
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        return None
    return list(dict.fromkeys(item.strip() for item in value))


def validate(data: dict, tool_exists: Callable[[str], bool] | None = None,
             skill_check: SkillCheck | None = None) -> tuple[MicroAgentDef | None, list[str], list[str]]:
    """(definition or None, problems, warnings). A definition with problems cannot be saved or run.
    ``skill_check`` (from the host) checks its skills and commands exist."""
    problems: list[str] = []
    warnings: list[str] = []
    micro_id = str(data.get("id") or "").strip()
    if not ID_RE.match(micro_id):
        problems.append("id: lower-case letters, digits and dashes, starting with a letter or digit (max 64).")
    name = str(data.get("name") or "").strip()
    if not name:
        problems.append("name: give the micro agent a name.")
    role = str(data.get("role") or "checker").strip()
    if role not in ROLES:
        problems.append(f"role: one of {', '.join(ROLES)}.")
    focus = " ".join(str(data.get("focus") or "").split())
    if not focus:
        problems.append("focus: write its one job in one sentence.")
    elif len(focus) > 300:
        warnings.append("focus is long: a micro agent works best with one short job.")
    tools = data.get("tools") or []
    if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools):
        problems.append("tools: a list of tool names, for example [factual_lookup].")
        tools = []
    if len(tools) > MAX_TOOLS:
        problems.append(f"tools: at most {MAX_TOOLS}; a micro agent is super-focused.")
    unknown = [t for t in tools if tool_exists and not tool_exists(t)]
    if unknown:
        problems.append(f"tools: unknown tool{'s' if len(unknown) != 1 else ''} {', '.join(unknown)}.")
    if role == "finder" and not tools:
        problems.append("tools: a finder needs at least one tool.")
    always_run = data.get("always_run") or []
    if not isinstance(always_run, list) or not all(isinstance(t, str) for t in always_run):
        problems.append("always_run: a list of tool names, for example [verify_numbers, check_links].")
        always_run = []
    from .micro_tools import TOOLS as MICRO_TOOLS

    for tool in always_run:
        if tool not in tools:
            problems.append(f"always_run: {tool} must also be in tools.")
        elif tool not in MICRO_TOOLS:
            problems.append(f"always_run: {tool} is not a micro tool; only micro tools can run by themselves.")
        elif not MICRO_TOOLS[tool].can_auto_run:
            problems.append(f"always_run: {tool} needs arguments only the micro agent can give; keep it in tools only.")
    fail_when = data.get("fail_when") or []
    if not isinstance(fail_when, list) or not all(isinstance(rule, str) for rule in fail_when):
        problems.append("fail_when: a list of tool.field rules, for example [check_claimed_tools.invented].")
        fail_when = []
    for rule in fail_when:
        tool, _, key = rule.partition(".")
        if not key or not tool:
            problems.append(f"fail_when: '{rule}' is not tool.field, for example check_claimed_tools.invented.")
        elif tool not in always_run:
            problems.append(f"fail_when: {tool} must be in always_run, so Python has its output before the model answers.")
        elif not re.search(rf"\b{re.escape(key)}\b", inspect.getdoc(MICRO_TOOLS[tool].function) or ""):
            problems.append(f"fail_when: {tool}'s docstring returns no field '{key}'.")
    skills, commands = _names(data.get("skills")), _names(data.get("commands"))
    if skills is None:
        problems.append("skills: a list of skill ids, for example [squad/python-env/requirements].")
        skills = []
    if commands is None:
        problems.append("commands: a list of skill command names, for example [install_requirements].")
        commands = []
    if len(commands) > MAX_COMMANDS:
        problems.append(f"commands: at most {MAX_COMMANDS}; a micro agent does one small job.")
    if role == "worker" and not (skills and commands):
        problems.append("A worker needs skills and the commands it runs (skills: [...], commands: [...]).")
    elif role in ("editor", "finder") and (skills or commands):
        problems.append(f"skills/commands: only a worker or a checker (a tester) runs skill commands, not a {role}.")
    elif bool(skills) != bool(commands):
        problems.append("skills and commands go together: list the skills and the commands to run from them.")
    flat_tools = {"read_skill_toc", "read_skill_doc", "list_skill_assets", "run_skill_script", "write_python_file"}
    if role == "worker" and (set(tools) - flat_tools or always_run):
        warnings.append("A worker only runs its skill commands; its tools are not used.")
    if skills and commands and skill_check is not None and not problems:
        problems.extend(skill_check(skills, commands))
    quotes_from = str(data.get("quotes_from") or "any").strip()
    if quotes_from not in QUOTES_FROM:
        problems.append("quotes_from: any (the item, its evidence or the task) or evidence (only the evidence).")
    elif quotes_from == "evidence" and role != "checker":
        problems.append("quotes_from: evidence applies to checkers only.")
    kind = str(data.get("input") or "work").strip()
    if kind not in INPUTS:
        problems.append(f"input: one of {', '.join(INPUTS)}.")
    try:
        max_items = int(data.get("max_items") or 6)
        if not 1 <= max_items <= MAX_ITEMS:
            raise ValueError
    except (TypeError, ValueError):
        problems.append(f"max_items: a whole number from 1 to {MAX_ITEMS}.")
        max_items = 6
    policy = data.get("policy") or {}
    if not isinstance(policy, dict):
        problems.append("policy: a mapping such as {attempts: 2, on_exhausted: error}.")
        policy = {}
    elif policy:
        attempts = policy.get("attempts", 2)
        if not isinstance(attempts, int) or isinstance(attempts, bool) or not 1 <= attempts <= 5:
            problems.append("policy.attempts: a whole number from 1 to 5.")
        if policy.get("on_exhausted", "error") not in ("error", "fail"):
            problems.append("policy.on_exhausted: error or fail.")
    prompt = str(data.get("prompt") or "")
    if len(prompt) > PROMPT_WARN_CHARS:
        warnings.append(f"The prompt is {len(prompt)} characters; small models follow short prompts (under "
                        f"{PROMPT_WARN_CHARS}) better.")
    if role != "worker" and not str(data.get("example") or "").strip():  # a worker's prompt shows its calls instead
        warnings.append("example: one worked example helps a small model a lot.")
    extra = [key for key in data if key not in FIELDS]
    if extra:
        warnings.append(f"Unknown keys are ignored: {', '.join(map(str, extra))}.")
    if problems:
        return None, problems, warnings
    return MicroAgentDef(id=micro_id, name=name, role=role, focus=focus, model=str(data.get("model") or "").strip(),
                         tools=list(tools), input=kind, max_items=max_items, example=str(data.get("example") or ""),
                         prompt=prompt, policy=dict(policy), always_run=list(always_run),
                         fail_when=list(fail_when), quotes_from=quotes_from, skills=skills,
                         commands=commands), problems, warnings


def to_yaml(defn: MicroAgentDef) -> str:
    """A definition as YAML, in the field order of the template; empty optional fields left out."""
    data = {"id": defn.id, "name": defn.name, "role": defn.role, "focus": defn.focus}
    if defn.model:
        data["model"] = defn.model
    data["tools"] = defn.tools
    if defn.always_run:
        data["always_run"] = defn.always_run
    if defn.fail_when:
        data["fail_when"] = defn.fail_when
    if defn.quotes_from != "any":
        data["quotes_from"] = defn.quotes_from
    if defn.skills:
        data["skills"] = defn.skills
        data["commands"] = defn.commands
    data.update({"input": defn.input, "max_items": defn.max_items})
    if defn.policy:
        data["policy"] = defn.policy
    if defn.example:
        data["example"] = defn.example
    if defn.prompt:
        data["prompt"] = defn.prompt

    dumper = type("Dumper", (yaml.SafeDumper,), {})  # multi-line text as readable "|" blocks
    dumper.add_representer(str, lambda d, value: d.represent_scalar(
        "tag:yaml.org,2002:str", value, style="|" if "\n" in value else None))
    return yaml.dump(data, Dumper=dumper, sort_keys=False, allow_unicode=True, width=100)


def load_all(roots: Iterable[Path], tool_exists: Callable[[str], bool] | None = None,
             skill_check: SkillCheck | None = None) -> dict[str, MicroAgentDef]:
    """Every valid definition in the folders; a later folder's definition replaces an earlier one's."""
    found: dict[str, MicroAgentDef] = {}
    for root in roots:
        root = Path(root)
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*.yaml")):
            if path.name.startswith("_"):
                continue
            try:
                defn, problems, _ = validate(parse(path.read_text(encoding="utf-8")), tool_exists, skill_check)
            except (OSError, ValueError):
                continue
            if defn is not None and defn.id == path.stem:
                defn.path = str(path)
                found[defn.id] = defn
    return found


def save(text: str, root: Path, tool_exists: Callable[[str], bool] | None = None,
         skill_check: SkillCheck | None = None) -> tuple[MicroAgentDef, list[str]]:
    """Validate YAML text and write it to <root>/<id>.yaml as written. ValueError lists the problems."""
    defn, problems, warnings = validate(parse(text), tool_exists, skill_check)
    if defn is None:
        raise ValueError("\n".join(problems))
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{defn.id}.yaml"
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    defn.path = str(path)
    return defn, warnings


def delete(micro_id: str, root: Path) -> bool:
    if not ID_RE.match(str(micro_id or "")):
        return False
    path = Path(root) / f"{micro_id}.yaml"
    if not path.is_file():
        return False
    path.unlink()
    return True
