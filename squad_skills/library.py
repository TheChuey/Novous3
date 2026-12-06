"""Find the skills: <root>/<kind>/<category>/<skill>/SKILL.md, with their commands read from the scripts.

The kinds are squad, agents, subagents and micro-agents (KIND.md: a title line and a paragraph). A category
is a folder inside a kind with an optional CATEGORY.md. A skill is a folder in a category with a SKILL.md:
YAML frontmatter, then "## How it works" (for people) and "## For the agent" (put into the agent's prompt),
plus scripts/, assets/ (files the scripts use), and the input/ and output/ working folders. Its commands are
the public top-level functions of the scripts SKILL.md lists; the scripts are read with ast and never
imported here. Folders whose name starts with "_" or "." (such as _template) are skipped.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

import yaml

from .contract import DEFAULT_TIMEOUT_S, KINDS, MAX_TIMEOUT_S, WORKS_IN, Category, Command, Kind, Param, Skill

ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
FIELDS = ("id", "name", "kind", "category", "description", "scripts", "timeout_s", "works_in")
SKILL_FILE, CATEGORY_FILE, KIND_FILE = "SKILL.md", "CATEGORY.md", "KIND.md"


def _skipped(path: Path) -> bool:
    return path.name.startswith(("_", ".")) or path.name == "__pycache__"


def split_frontmatter(text: str) -> tuple[dict[str, Any], str, str]:
    """(frontmatter, body, problem): the YAML between the first two '---' lines, and the rest."""
    text = text.replace("\r\n", "\n").lstrip("﻿")
    if not text.startswith("---\n"):
        return {}, text, "SKILL.md must start with a '---' frontmatter block."
    end = text.find("\n---", 4)
    if end < 0:
        return {}, text, "SKILL.md's frontmatter has no closing '---' line."
    try:
        data = yaml.safe_load(text[4:end]) or {}
    except yaml.YAMLError as exc:
        return {}, text[end + 4:], f"SKILL.md's frontmatter is not valid YAML: {exc}"
    if not isinstance(data, dict):
        return {}, text[end + 4:], "SKILL.md's frontmatter must be a mapping of fields."
    return data, text[end + 4:].lstrip("\n"), ""


def sections(body: str) -> dict[str, str]:
    """The '## ' sections of a Markdown body, by lower-case heading."""
    found: dict[str, list[str]] = {}
    current = None
    for line in body.splitlines():
        if line.startswith("## "):
            current = line[3:].strip().lower()
            found[current] = []
        elif current is not None:
            found[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in found.items()}


def _default_text(node: ast.expr) -> str:
    try:
        return ast.unparse(node)
    except Exception:  # pragma: no cover - ast.unparse handles every expression node
        return "..."


def read_commands(path: Path, script: str) -> tuple[list[Command], list[str]]:
    """The public top-level functions of one script, without importing it."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except SyntaxError as exc:
        return [], [f"{script} does not compile: line {exc.lineno}: {exc.msg}"]
    except (OSError, UnicodeDecodeError) as exc:
        return [], [f"{script} cannot be read: {exc}"]
    commands = []
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
            continue
        args = node.args
        positional = args.posonlyargs + args.args
        defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
        params = [Param(arg.arg, default is None, None if default is None else _default_text(default))
                  for arg, default in zip(positional, defaults)]
        params += [Param(arg.arg, default is None, None if default is None else _default_text(default))
                   for arg, default in zip(args.kwonlyargs, args.kw_defaults)]
        doc = ast.get_docstring(node) or ""
        commands.append(Command(node.name, script, tuple(params), doc.strip().splitlines()[0] if doc.strip() else "",
                                doc))
    return commands, []


def category_info(folder: Path, file: str = CATEGORY_FILE) -> tuple[str, str]:
    """(name, description) from CATEGORY.md (or KIND.md): its '# ' title and the text below it."""
    path = folder / file
    if not path.is_file():
        return folder.name.replace("-", " ").capitalize(), ""
    lines = path.read_text(encoding="utf-8").replace("\r\n", "\n").strip().splitlines()
    name = folder.name.replace("-", " ").capitalize()
    if lines and lines[0].startswith("# "):
        name, lines = lines[0][2:].strip() or name, lines[1:]
    return name, " ".join(" ".join(lines).split())


def load_skill(folder: Path, category: str, kind: str = "") -> Skill:
    """One skill folder, with every problem found; a skill with problems is listed but cannot run."""
    folder = Path(folder).resolve()
    skill = Skill(id="/".join(part for part in (kind, category, folder.name) if part), name=folder.name,
                  category=category, folder=str(folder), kind=kind)
    path = folder / SKILL_FILE
    if not path.is_file():
        skill.problems.append(f"{SKILL_FILE} is missing.")
        return skill
    skill.markdown = path.read_text(encoding="utf-8")
    data, body, problem = split_frontmatter(skill.markdown)
    if problem:
        skill.problems.append(problem)
    unknown = sorted(set(data) - set(FIELDS))
    if unknown:
        skill.problems.append(f"Unknown frontmatter fields: {', '.join(unknown)} (allowed: {', '.join(FIELDS)}).")
    if not ID_RE.match(folder.name):
        skill.problems.append(f"The folder name {folder.name!r} must be lower-case letters, digits and hyphens.")
    if data.get("id") not in (None, folder.name):
        skill.problems.append(f"id {data.get('id')!r} must equal the folder name {folder.name!r}.")
    if data.get("category") not in (None, category):
        skill.problems.append(f"category {data.get('category')!r} must equal the category folder {category!r}.")
    if data.get("kind") not in (None, kind):
        skill.problems.append(f"kind {data.get('kind')!r} must equal the kind folder {kind!r}.")
    skill.name = " ".join(str(data.get("name") or folder.name).split())
    skill.description = " ".join(str(data.get("description") or "").split())
    if not skill.description:
        skill.problems.append("description is empty: say in one sentence what the skill does.")
    timeout = data.get("timeout_s", DEFAULT_TIMEOUT_S)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= MAX_TIMEOUT_S:
        skill.problems.append(f"timeout_s must be a whole number of seconds from 1 to {MAX_TIMEOUT_S}.")
    else:
        skill.timeout_s = timeout
    works_in = str(data.get("works_in") or "copy").strip()
    if works_in not in WORKS_IN:
        skill.problems.append(f"works_in must be one of {', '.join(WORKS_IN)}, not {works_in!r}.")
    else:
        skill.works_in = works_in
    scripts = data.get("scripts") or []
    if not isinstance(scripts, list) or not scripts or not all(isinstance(item, str) for item in scripts):
        skill.problems.append("scripts must list at least one script, for example [scripts/checks.py].")
        scripts = []
    for script in scripts:
        rel = script.replace("\\", "/").strip()
        rel = rel[2:] if rel.startswith("./") else rel
        target = (folder / rel).resolve()
        if not rel.endswith(".py") or not target.is_relative_to(folder):
            skill.problems.append(f"{script!r} must be a .py file inside the skill folder.")
            continue
        if not target.is_file():
            skill.problems.append(f"{rel} is listed in scripts but does not exist.")
            continue
        skill.scripts.append(rel)
        commands, problems = read_commands(target, rel)
        skill.commands += commands
        skill.problems += problems
        if not commands and not problems:
            skill.problems.append(f"{rel} has no public function to call.")
    parts = sections(body)
    skill.how, skill.for_agent = parts.get("how it works", ""), parts.get("for the agent", "")
    if not skill.for_agent:
        skill.problems.append('SKILL.md needs a "## For the agent" section: what the agent should know to use it.')
    return skill


def scan_categories(folder: Path, kind: str) -> list[Category]:
    """The categories inside one kind folder, with their skills, in name order."""
    categories = []
    for category in sorted(path for path in folder.iterdir() if path.is_dir() and not _skipped(path)):
        name, description = category_info(category)
        skills = [load_skill(skill, category.name, kind) for skill in sorted(category.iterdir())
                  if skill.is_dir() and not _skipped(skill) and (skill / SKILL_FILE).is_file()]
        categories.append(Category(category.name, name, description, skills))
    return categories


def scan(root: Path) -> list[Kind]:
    """The kind folders under the root, in KINDS order (a missing one is listed empty), with their skills."""
    root = Path(root)
    kinds = []
    for kind in KINDS:
        folder = root / kind
        name, description = category_info(folder, KIND_FILE) if folder.is_dir() else (kind.capitalize(), "")
        kinds.append(Kind(kind, name, description, scan_categories(folder, kind) if folder.is_dir() else []))
    return kinds


def stray_folders(root: Path) -> list[str]:
    """Folders at the top of the root that are not kinds (their skills are never found)."""
    root = Path(root)
    return sorted(path.name for path in root.iterdir() if path.is_dir() and not _skipped(path)
                  and path.name not in KINDS) if root.is_dir() else []


def all_skills(root: Path) -> dict[str, Skill]:
    return {skill.id: skill for kind in scan(root) for category in kind.categories for skill in category.skills}
