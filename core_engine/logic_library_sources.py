"""Where agent definitions live: the built-in ``library/`` folder plus any extra folders or
single files listed in ``library/library_paths.json``.

The built-in library is one folder for both kinds, organised in subfolders
(``squads/<squad>/``, ``agents/<name>/``, ``uncategorized/`` ...) and scanned recursively.
The same id may exist in several built-in folders ("copies", e.g. a sub-agent copied into
every folder that uses it): listings use the first copy in path order, and a lookup made
inside ``prefer_folder(folder)`` takes that folder's copy first ("nearest copy wins").

The sources JSON looks like::

    {"paths": ["E:/shared/agents", {"path": "../squad-packs", "name": "Squad packs"}]}

A source listed in **either** file supplies both kinds: ``*.md`` files are primary agents and
``*.yaml`` files are sub-agents. Relative entries resolve against the repo root;
``%VARS%``/``$VARS`` and ``~`` expand. Folders are scanned recursively (hidden folders,
``__pycache__``, ``node_modules``, ``venv``, ``.git`` and the micro agent folders ``micro_agents``
and ``micro`` are skipped), and from an extra source
only files that look like definitions count: Markdown that opens with a ``---`` frontmatter
block, YAML that is a mapping with a ``prompt`` key. In the built-in library every YAML file
counts (so a broken one is reported) and Markdown needs the frontmatter (so a README is not an
agent). The built-in library always wins an id clash with a source; after it, sources and
files are taken in order. The JSON is re-read on every lookup, so edits apply without a restart.

This module has no dependency on the agent runtime so the editor can use it too.
"""

import json
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
LIBRARY_PATHS_FILE = "library_paths.json"
SUBAGENT_PATHS_FILE = "subagent_paths.json"
DEFINITION_SUFFIXES = (".md", ".yaml")
DEFAULT_FOLDER = "uncategorized"
_FOLDER_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
# micro_agents (library/micro_agents/) and micro (library/squads/<id>/micro/) hold micro agent
# definitions, which are YAML too but are not sub-agents (micro_agents component). skills-for-agents
# (library/skills-for-agents/) holds skills: SKILL.md has frontmatter but is not an agent (squad_skills component).
PRUNED_DIRS = frozenset({"__pycache__", "node_modules", "venv", ".venv", ".git", "micro_agents", "micro",
                         "skills-for-agents"})
MAX_DEFINITION_BYTES = 1_000_000

# path -> (mtime, size, looks like a definition)
_definition_check_cache: dict[Path, tuple[float, int, bool]] = {}

# The folder whose copies win lookups in the current run (see prefer_folder).
_NEAR_DIR: ContextVar[Path | None] = ContextVar("library_near_dir", default=None)


@contextmanager
def prefer_folder(folder: Path | None):
    """Within this block, ``find_definition`` takes a definition from ``folder`` before any other
    copy. Used so an agent's or squad's own copy of a sub-agent is the one that runs."""
    token = _NEAR_DIR.set(folder.resolve() if folder else None)
    try:
        yield
    finally:
        _NEAR_DIR.reset(token)


def preferred_folder() -> Path | None:
    return _NEAR_DIR.get()


def _config_list(config_files) -> list[Path]:
    return [config_files] if isinstance(config_files, Path) else list(config_files)


def load_source_records(config_file: Path) -> tuple[list[dict], str | None]:
    """``[{"path", "name"}]`` from a sources JSON and a load error, if any. Entries may be plain
    path strings or ``{"path": ..., "name": ...}`` objects. A missing file is not an error."""
    if not config_file.is_file():
        return [], None
    try:
        data = json.loads(config_file.read_text(encoding="utf-8-sig") or "{}")
    except (OSError, ValueError) as exc:
        return [], f"Could not read {config_file.name}: {exc}"
    if not isinstance(data, dict) or not isinstance(data.get("paths", []), list):
        return [], f'{config_file.name} must be an object like {{"paths": ["C:/my/agents"]}}.'
    records = []
    for entry in data.get("paths", []):
        raw = entry.get("path") if isinstance(entry, dict) else entry
        name = entry.get("name") if isinstance(entry, dict) else ""
        if isinstance(raw, str) and raw.strip():
            records.append({"path": raw.strip(), "name": str(name or "").strip()})
    return records, None


def load_source_entries(config_file: Path) -> tuple[list[str], str | None]:
    """Raw path strings from a sources JSON and a load error, if any."""
    records, error = load_source_records(config_file)
    return [record["path"] for record in records], error


def resolve_source(raw: str) -> Path:
    path = Path(os.path.expandvars(raw)).expanduser()
    if not path.is_absolute():
        path = REPO_ROOT / path
    return path.resolve()


def extra_sources(primary_root: Path, config_files) -> list[Path]:
    """Resolved extra sources from every config, without duplicates or the built-in folder itself."""
    primary = primary_root.resolve()
    sources: list[Path] = []
    for config_file in _config_list(config_files):
        entries, _ = load_source_entries(config_file)
        for raw in entries:
            source = resolve_source(raw)
            if source != primary and source not in sources:
                sources.append(source)
    return sources


def looks_like_definition(path: Path) -> bool:
    """Markdown with a ``---`` frontmatter block, or YAML that is a mapping with a ``prompt`` key."""
    try:
        stat = path.stat()
    except OSError:
        return False
    cached = _definition_check_cache.get(path)
    if cached and cached[0] == stat.st_mtime and cached[1] == stat.st_size:
        return cached[2]
    result = False
    if stat.st_size <= MAX_DEFINITION_BYTES:
        try:
            text = path.read_text(encoding="utf-8-sig")
            if path.suffix.lower() == ".md":
                lines = text.splitlines()
                result = bool(lines) and lines[0].strip() == "---" and any(
                    line.strip() == "---" for line in lines[1:])
            else:
                data = yaml.safe_load(text)
                result = isinstance(data, dict) and "prompt" in data
        except (OSError, UnicodeDecodeError, yaml.YAMLError):
            result = False
    _definition_check_cache[path] = (stat.st_mtime, stat.st_size, result)
    return result


def _walk(source: Path, suffix: str) -> list[Path]:
    """Files with ``suffix`` under ``source``, depth-first in a stable order, skipping pruned folders."""
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(source):
        dirnames[:] = sorted(
            (name for name in dirnames if not name.startswith(".") and name not in PRUNED_DIRS),
            key=str.lower,
        )
        for name in sorted(filenames, key=str.lower):
            if name.lower().endswith(suffix) and not name.startswith("."):
                found.append(Path(dirpath) / name)
    return found


def _source_candidates(source: Path, suffix: str) -> list[Path]:
    if source.is_dir():
        return _walk(source, suffix)
    if source.is_file() and source.suffix.lower() == suffix:
        return [source]
    return []


def source_definition_files(source: Path, suffix: str) -> list[Path]:
    """Definition files of one kind that an extra source (folder or single file) contributes."""
    return [path for path in _source_candidates(source, suffix) if looks_like_definition(path)]


def builtin_definition_files(root: Path, suffix: str) -> list[Path]:
    """Files of one kind anywhere in the built-in library (top level first, then subfolders in
    path order). YAML is unfiltered; Markdown needs a frontmatter block."""
    if not root.is_dir():
        return []
    found = _walk(root, suffix)
    if suffix == ".md":
        found = [path for path in found if looks_like_definition(path)]
    return found


def definition_copies(primary_root: Path, suffix: str) -> dict[str, list[Path]]:
    """Ids defined in more than one built-in folder -> every copy, the listed one first."""
    by_id: dict[str, list[Path]] = {}
    for path in builtin_definition_files(primary_root, suffix):
        by_id.setdefault(path.stem, []).append(path)
    return {agent_id: paths for agent_id, paths in by_id.items() if len(paths) > 1}


def definition_files(primary_root: Path, config_files, suffix: str) -> tuple[dict[str, Path], list[dict]]:
    """Map id -> file across all sources (built-in first, then sources in order) and list the
    shadowed duplicates. Copies inside the built-in library are not duplicates (see
    ``definition_copies``); the first copy is the one listed."""
    files: dict[str, Path] = {}
    duplicates: list[dict] = []
    for path in builtin_definition_files(primary_root, suffix):
        files.setdefault(path.stem, path)
    for source in extra_sources(primary_root, config_files):
        for path in source_definition_files(source, suffix):
            if path.stem in files:
                duplicates.append({"id": path.stem, "used": files[path.stem], "ignored": path})
                continue
            files[path.stem] = path
    return files, duplicates


def find_definition(primary_root: Path, config_files, suffix: str, agent_id: str) -> Path | None:
    """The file defining ``agent_id``: the preferred folder's copy (see ``prefer_folder``), then
    the built-in library (top level, then subfolders), then each source in order."""
    near = preferred_folder()
    if near is not None:
        candidate = near / f"{agent_id}{suffix}"
        if candidate.is_file():
            return candidate
    candidate = primary_root / f"{agent_id}{suffix}"
    if candidate.is_file():
        return candidate
    for path in builtin_definition_files(primary_root, suffix):
        if path.stem == agent_id:
            return path
    for source in extra_sources(primary_root, config_files):
        for path in _source_candidates(source, suffix):
            if path.stem == agent_id and looks_like_definition(path):
                return path
    return None


def _under_source(resolved: Path, source: Path) -> bool:
    if source.is_file():
        return resolved == source
    try:
        relative = resolved.relative_to(source)
    except ValueError:
        return False
    return not any(part.startswith(".") or part in PRUNED_DIRS for part in relative.parts[:-1])


def is_inside_sources(path: Path, primary_root: Path, config_files, suffix: str) -> bool:
    """True when ``path`` is a ``suffix`` file inside an extra source (used by the editor)."""
    resolved = path.resolve()
    if resolved.suffix.lower() != suffix:
        return False
    return any(_under_source(resolved, source) for source in extra_sources(primary_root, config_files))


def is_inside_builtin(path: Path, primary_root: Path) -> bool:
    """True when ``path`` lies anywhere inside the built-in library folder."""
    try:
        path.resolve().relative_to(primary_root.resolve())
    except ValueError:
        return False
    return True


def builtin_folder(path: Path, primary_root: Path) -> str:
    """The library subfolder a built-in file sits in (``""`` at the top level)."""
    try:
        relative = path.resolve().parent.relative_to(primary_root.resolve())
    except ValueError:
        return ""
    return "" if str(relative) == "." else relative.as_posix()


def source_for(path: Path, primary_root: Path, config_files) -> str:
    """The source a definition file came from: the built-in folder's name, else the raw entry."""
    resolved = path.resolve()
    if is_inside_builtin(resolved, primary_root):
        return primary_root.name
    for config_file in _config_list(config_files):
        entries, _ = load_source_entries(config_file)
        for raw in entries:
            if _under_source(resolved, resolve_source(raw)):
                return raw
    return ""


def display_path(path: Path, repo_root: Path = REPO_ROOT) -> str:
    """Repo-relative POSIX path when inside the repo, else the absolute POSIX path."""
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def validate_folder(folder: str | None) -> str:
    """A library subfolder as a clean relative POSIX path (default ``uncategorized``).
    Each segment is letters, digits, ``-`` or ``_``; no absolute paths or ``..``."""
    raw = str(folder or "").strip().replace("\\", "/").strip("/")
    if not raw:
        return DEFAULT_FOLDER
    segments = raw.split("/")
    if len(segments) > 4 or not all(_FOLDER_SEGMENT.match(segment) for segment in segments):
        raise ValueError(
            f"Invalid library folder '{folder}'. Use names made of letters, digits, '-' or '_', "
            "separated by '/', e.g. squads/planning."
        )
    return "/".join(segments)


def library_folders(primary_root: Path) -> list[dict]:
    """Every subfolder of the built-in library with how many agents and sub-agents it holds."""
    counts: dict[str, dict] = {}
    if primary_root.is_dir():
        for dirpath, dirnames, _ in os.walk(primary_root):
            dirnames[:] = sorted(
                (name for name in dirnames if not name.startswith(".") and name not in PRUNED_DIRS),
                key=str.lower,
            )
            relative = Path(dirpath).relative_to(primary_root).as_posix()
            if relative != ".":
                counts[relative] = {"path": relative, "agents": 0, "subagents": 0}
        for suffix, key in ((".md", "agents"), (".yaml", "subagents")):
            for path in builtin_definition_files(primary_root, suffix):
                folder = builtin_folder(path, primary_root)
                if folder in counts:
                    counts[folder][key] += 1
    return sorted(counts.values(), key=lambda entry: entry["path"].lower())
