"""The opt-in flat catalog and its checked bridge to the legacy skill contract."""
from __future__ import annotations

import ast
import os
import re
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

from . import library
from .contract import Skill

FENCE = re.compile(r"\A\s*```(?:python|py)?[ \t]*\n(.*?)\n```[ \t]*\s*\Z", re.DOTALL | re.IGNORECASE)
PROTECTED = {".git", ".venv", "venv", "env", "node_modules", "__pycache__"}


def entries(root: Path) -> list[dict[str, Any]]:
    path = root / "TOC_skills.md"
    text = path.read_text(encoding="utf-8-sig")
    data, _, problem = library.split_frontmatter(text)
    if problem:
        raise ValueError(f"{path.name}: {problem}")
    items = data.get("skills")
    if not isinstance(items, list):
        raise ValueError("TOC_skills.md must contain a skills list in its frontmatter.")
    ids, slugs = set(), set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("Each flat skill entry must be a mapping.")
        ident = entry.get("id")
        if not isinstance(ident, str) or len(ident.split("/")) != 3 or not all(
                library.ID_RE.fullmatch(part) for part in ident.split("/")):
            raise ValueError(f"Invalid flat skill ID: {ident!r}.")
        if ident in ids:
            raise ValueError(f"Duplicate flat skill ID: {ident}.")
        ids.add(ident)
        slug = ident.replace("/", "-")
        if slug in slugs:
            raise ValueError(f"Flat skill filename collision: {slug}.")
        slugs.add(slug)
        for field in ("title", "description", "doc", "works_in"):
            if not isinstance(entry.get(field), str) or not entry[field]:
                raise ValueError(f"{ident}: {field} must be non-empty text.")
        for field in ("scripts", "allowed_scripts", "assets", "roles"):
            if not isinstance(entry.get(field), list) or not all(isinstance(item, str) for item in entry[field]):
                raise ValueError(f"{ident}: {field} must be a list of paths or roles.")
    return items


def path_inside(root: Path, name: str, folder: str) -> Path:
    """Resolve a catalog path without allowing traversal or symlinked components."""
    relative = Path(name.replace("\\", "/"))
    if relative.is_absolute() or len(relative.parts) < 3 or relative.parts[:2] != ("skills", folder):
        raise ValueError(f"Invalid {folder} path: {name!r}.")
    if any(part in (".", "..") for part in relative.parts):
        raise ValueError(f"Invalid {folder} path: {name!r}.")
    base = root.resolve()
    path = base.joinpath(*relative.parts[1:])
    for parent in (path, *path.parents):
        if parent == base:
            break
        if parent.is_symlink() or (hasattr(parent, "is_junction") and parent.is_junction()):
            raise ValueError(f"Linked skill paths are not allowed: {name!r}.")
    if not path.resolve().is_relative_to(base):
        raise ValueError(f"Path leaves the skills folder: {name!r}.")
    return path


def document(root: Path, entry: dict[str, Any]) -> str:
    expected = f"skills/skills-{entry['id'].replace('/', '-')}.md"
    if entry["doc"] != expected:
        raise ValueError(f"{entry['id']}: invalid skill document path.")
    path = root / Path(expected).name
    if path.is_symlink():
        raise ValueError(f"Linked skill documents are not allowed: {expected}.")
    return path.read_text(encoding="utf-8")


def build_skill(root: Path, entry: dict[str, Any], legacy: Skill) -> Skill:
    """Use migrated files, but keep the assigned legacy skill's command and role policy."""
    ident = legacy.id
    if entry["id"] != ident or entry["works_in"] != legacy.works_in or entry.get("timeout_s") != legacy.timeout_s:
        raise ValueError(f"{ident}: flat execution settings differ from the legacy skill.")
    slug = ident.replace("/", "-")
    expected = [f"skills/scripts_skills/{slug}/{script}" for script in legacy.scripts]
    if entry["allowed_scripts"] != expected or not all(path in entry["scripts"] for path in expected):
        raise ValueError(f"{ident}: flat script allow-list differs from the legacy skill.")
    for field, folder, prefix in (
            ("scripts", "scripts_skills", f"skills/scripts_skills/{slug}/scripts/"),
            ("assets", "assets", f"skills/assets/{slug}/assets/")):
        for name in entry[field]:
            if not name.startswith(prefix) or not path_inside(root, name, folder).is_file():
                raise ValueError(f"{ident}: missing or invalid {field} file: {name}.")
    commands = []
    for script, name in zip(legacy.scripts, expected):
        path = path_inside(root, name, "scripts_skills")
        if not path.is_file():
            raise FileNotFoundError(f"Flat skill script is missing: {name}.")
        found, problems = library.read_commands(path, script)
        if problems:
            raise ValueError(" ".join(problems))
        commands.extend(found)
    if commands != legacy.commands:
        raise ValueError(f"{ident}: flat command signatures differ from the legacy skill.")
    return replace(legacy, folder=str(root / "scripts_skills" / slug),
                   resource_folder=str(root / "assets" / slug), commands=commands)


def write_python(project: Path, relative_path: str, code: str, overwrite: bool,
                 execute: Callable[[str, float], tuple[str, str, int | None, bool, float | None]]) -> dict[str, Any]:
    """Validate source in-process and in CodeBuilder, then write only within the chosen project."""
    project = Path(project).resolve()
    if not project.is_dir():
        raise ValueError("The chosen project folder must already exist.")
    if not isinstance(code, str) or len(code.encode("utf-8")) > 1_000_000:
        raise ValueError("Python source must be text of at most 1 MB.")
    source = code.replace("\r\n", "\n").replace("\r", "\n")
    match = FENCE.fullmatch(source)
    if match:
        source = match.group(1)
    source = source.rstrip("\n") + "\n"
    given = Path(str(relative_path).replace("\\", "/"))
    if (given.is_absolute() or given.drive or not given.parts or ".." in given.parts
            or given.suffix.lower() != ".py" or any(part.lower() in PROTECTED for part in given.parts)):
        raise ValueError("Use a relative .py path inside the project, outside protected folders.")
    target = project / given
    for path in (target, *target.parents):
        if path == project:
            break
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Linked paths are not allowed for Python files.")
    if not target.resolve().is_relative_to(project):
        raise ValueError("The Python file must remain inside the project folder.")
    try:
        ast.parse(source, filename=str(given))
    except SyntaxError as exc:
        raise ValueError(f"Python syntax error at line {exc.lineno}, column {exc.offset}: {exc.msg}") from exc
    validator = f"import ast\nast.parse({source!r}, filename={str(given)!r})\nprint('validated')"
    stdout, stderr, exit_code, timed_out, _ = execute(validator, 10.0)
    if timed_out or exit_code != 0 or stdout.strip() != "validated":
        raise ValueError(f"Python subprocess validation failed: {stderr.strip() or 'timeout or invalid response'}.")
    target.parent.mkdir(parents=True, exist_ok=True)
    for path in (target, *target.parents):
        if path == project:
            break
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Linked paths are not allowed for Python files.")
    if not target.resolve().is_relative_to(project):
        raise ValueError("The Python file must remain inside the project folder.")
    if not overwrite:
        with target.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(source)
    else:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                             dir=target.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(source)
            os.replace(temporary, target)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
    return {"status": "PASS", "result": "RESULT: PASS write_python_file: syntax verified",
            "command": "write_python_file", "path": given.as_posix(), "executed": False}
