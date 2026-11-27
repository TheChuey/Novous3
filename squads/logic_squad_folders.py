"""Squad folders: one folder per squad under ``library/squads/<id>/``.

A squad folder holds the squad's lead (``.md``), its sub-agents (``.yaml``) and ``squad.json``.
A ``squad.json`` with a ``pattern`` key is the squad's full definition, and that alone makes it a
squad. One with only ``name`` and ``description`` is a folder not yet saved as a squad.

This module does folder and file work only and imports nothing from the registry at module level.
``orchestration`` reads definitions from here, and ``squads.logic_squads`` composes it with the
registry and the agent library."""

import json
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
START, FINISH = "START", "FINISH"
DEFINITION_FILE = "squad.json"
DEFINITION_VERSION = 1

# Ranges for per-node settings and run limits a pipeline may override.
NODE_LIMITS = {"max_calls": (1, 20), "timeout_s": (10, 3600)}
PIPELINE_LIMITS = {
    "max_cycles": (1, 50),
    "max_invalid_retries": (0, 5),
    "lead_timeout_s": (10, 1800),
    "run_timeout_s": (60, 21600),
}


# --- Pipelines ---------------------------------------------------------------------------

def derive_linear_pipeline(members: list[str]) -> dict[str, Any]:
    """START -> m1 -> ... -> mN -> FINISH, for a squad without a drawn pipeline."""
    chain = [START, *members, FINISH]
    return {
        "nodes": [{"agent": member} for member in members],
        "edges": [[source, target] for source, target in zip(chain, chain[1:])],
        "limits": {},
        "layout": {},
    }


def normalize_pipeline(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Canonical pipeline shape: nodes keep known keys only, edges are [from, to] lists."""
    raw = raw or {}
    nodes = []
    for node in raw.get("nodes") or []:
        if isinstance(node, dict):
            clean = {"agent": node.get("agent")}
            for key in NODE_LIMITS:
                if node.get(key) is not None:
                    clean[key] = node[key]
            nodes.append(clean)
        else:
            nodes.append(node)
    edges = [list(edge) if isinstance(edge, (list, tuple)) else edge for edge in raw.get("edges") or []]
    limits = raw.get("limits") or {}
    layout = raw.get("layout") or {}
    return {
        "nodes": nodes,
        "edges": edges,
        "limits": dict(limits) if isinstance(limits, dict) else limits,
        "layout": dict(layout) if isinstance(layout, dict) else layout,
    }


def _reachable(pairs: list[tuple[str, str]]) -> set[str]:
    seen, todo = set(), [START]
    while todo:
        current = todo.pop()
        for source, target in pairs:
            if source == current and target not in seen:
                seen.add(target)
                todo.append(target)
    return seen


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_pipeline(pipeline: dict[str, Any], lead: str, members: list[str]) -> list[str]:
    """Every rule a pipeline breaks, as user-facing messages (empty when it is valid)."""
    nodes, edges = pipeline.get("nodes"), pipeline.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return ["The pipeline needs a list of nodes and a list of edges."]
    errors: list[str] = []
    agents: list[str] = []
    for node in nodes:
        agent = node.get("agent") if isinstance(node, dict) else None
        if not isinstance(agent, str) or not agent:
            errors.append("Every pipeline node needs an agent id.")
            continue
        agents.append(agent)
        for key, (low, high) in NODE_LIMITS.items():
            value = node.get(key)
            if value is not None and (not _is_count(value) or not low <= value <= high):
                errors.append(f"Node '{agent}': {key} must be a whole number from {low} to {high}.")
    unique = list(dict.fromkeys(agents))
    repeated = [agent for agent in unique if agents.count(agent) > 1]
    if repeated:
        errors.append(f"An agent can appear only once in the pipeline: {', '.join(repeated)}.")
    if lead and lead in unique:
        errors.append(f"The lead '{lead}' cannot be a pipeline node.")
    strangers = [agent for agent in unique if agent not in members and agent != lead]
    if strangers:
        errors.append(f"Pipeline nodes must be squad members: {', '.join(strangers)}.")

    known = set(unique)
    pairs: list[tuple[str, str]] = []
    for edge in edges:
        if not (isinstance(edge, list) and len(edge) == 2 and all(isinstance(part, str) for part in edge)):
            errors.append("Every pipeline edge must be a [from, to] pair.")
            continue
        source, target = edge
        if target == START:
            errors.append("No edge may lead into START.")
        elif source == FINISH:
            errors.append("No edge may leave FINISH.")
        elif source != START and source not in known:
            errors.append(f"Edge from '{source}', which is not a pipeline node.")
        elif target != FINISH and target not in known:
            errors.append(f"Edge to '{target}', which is not a pipeline node.")
        elif (source, target) in pairs:
            errors.append(f"Duplicate edge {source} -> {target}.")
        else:
            pairs.append((source, target))
    if not any(source == START for source, _ in pairs):
        errors.append("START needs at least one outgoing edge.")
    reachable = _reachable(pairs)
    unreachable = [agent for agent in unique if agent not in reachable]
    if unreachable:
        errors.append(f"Not reachable from START: {', '.join(unreachable)}.")
    if FINISH not in reachable:
        errors.append("FINISH is not reachable from START.")

    limits = pipeline.get("limits", {})
    if not isinstance(limits, dict):
        errors.append("Pipeline limits must be a mapping.")
    else:
        for key, value in limits.items():
            if key not in PIPELINE_LIMITS:
                errors.append(f"Unknown pipeline limit '{key}'; known limits: {', '.join(PIPELINE_LIMITS)}.")
                continue
            low, high = PIPELINE_LIMITS[key]
            if not _is_count(value) or not low <= value <= high:
                errors.append(f"Limit {key} must be a whole number from {low} to {high}.")
    layout = pipeline.get("layout", {})
    if not isinstance(layout, dict) or not all(
        isinstance(point, dict) and all(isinstance(point.get(axis), (int, float)) for axis in ("x", "y"))
        for point in layout.values()
    ):
        errors.append("Pipeline layout must map node ids to {x, y} positions.")
    return list(dict.fromkeys(errors))


# --- Folders -----------------------------------------------------------------------------

class SquadManager:
    """Manage squad folders under ``library/squads``."""

    SQUAD_ROOT = REPO_ROOT / "library" / "squads"
    # Deleted squads are moved here; the library scanner skips dot-folders.
    TRASH_ROOT = REPO_ROOT / "library" / ".trash"
    # Where the former metadata-only squad folders lived.
    LEGACY_ROOT = REPO_ROOT / "workspace" / "squads"
    ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
    _NAME_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9 _-]{0,63}$")

    @staticmethod
    def slug(name: str) -> str:
        return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")

    def _validate_name(self, name: str) -> str:
        name = name.strip()
        if not self._NAME_PATTERN.match(name):
            raise ValueError("Squad name must be 1-64 chars (letters, digits, spaces, '-', '_').")
        return name

    def folder(self, squad_id: str) -> Path:
        """The folder path for a squad id (it may not exist yet)."""
        if not isinstance(squad_id, str) or not self.ID_PATTERN.match(squad_id):
            raise ValueError("Squad ids use lowercase letters, digits, '-' or '_' (max 64).")
        path = self.SQUAD_ROOT / squad_id
        if path.is_symlink():
            raise ValueError("Squad folders cannot be symbolic links.")
        return path

    def _folder_ids(self) -> list[str]:
        if not self.SQUAD_ROOT.is_dir():
            return []
        return sorted(
            (child.name for child in self.SQUAD_ROOT.iterdir()
             if child.is_dir() and not child.is_symlink() and self.ID_PATTERN.match(child.name)),
            key=str.lower,
        )

    def resolve(self, name_or_id: str) -> str | None:
        """A folder id from an id, a name's slug, or a saved display name."""
        value = str(name_or_id or "").strip()
        ids = self._folder_ids()
        if value in ids:
            return value
        if self.slug(value) in ids:
            return self.slug(value)
        for squad_id in ids:
            try:
                data = self.read_definition(squad_id) or {}
            except ValueError:
                continue
            if str(data.get("name", "")).strip().lower() == value.lower():
                return squad_id
        return None

    def read_definition(self, squad_id: str) -> dict[str, Any] | None:
        """The folder's ``squad.json``; None when there is none. Raises ValueError when unreadable."""
        path = self.folder(squad_id) / DEFINITION_FILE
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Could not read {squad_id}/{DEFINITION_FILE}: {exc}") from exc
        if not isinstance(data, dict):
            raise ValueError(f"{squad_id}/{DEFINITION_FILE} must contain a JSON object.")
        data["id"] = squad_id
        return data

    def definitions(self) -> dict[str, dict[str, Any]]:
        """Every folder whose ``squad.json`` is a full squad definition (it has a ``pattern``).
        A folder whose file cannot be read is skipped here and reported by ``list_squads``."""
        found = {}
        for squad_id in self._folder_ids():
            try:
                data = self.read_definition(squad_id)
            except ValueError:
                continue
            if data and data.get("pattern"):
                found[squad_id] = data
        return found

    def write_definition(self, squad_id: str, data: dict[str, Any]) -> dict[str, Any]:
        """Atomically write ``squad.json`` with a stable key order."""
        folder = self.folder(squad_id)
        folder.mkdir(parents=True, exist_ok=True)
        order = ["version", "id", "name", "description", "objective", "pattern", "lead", "members", "pipeline"]
        record = {"version": DEFINITION_VERSION, **data, "id": squad_id}
        ordered = {key: record[key] for key in order if key in record}
        ordered.update({key: value for key, value in record.items() if key not in ordered})
        handle, temporary = tempfile.mkstemp(prefix=".squad.", suffix=".json", dir=folder)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(ordered, stream, indent=2, ensure_ascii=False)
                stream.write("\n")
            os.replace(temporary, folder / DEFINITION_FILE)
        except BaseException:
            if os.path.exists(temporary):
                os.unlink(temporary)
            raise
        return ordered

    def list_squads(self) -> list[dict[str, Any]]:
        squads = []
        for squad_id in self._folder_ids():
            entry = {
                "id": squad_id, "name": squad_id, "description": "",
                "path": f"library/squads/{squad_id}", "pattern": "", "lead": "", "members": 0,
                "has_definition": False, "error": "",
            }
            try:
                data = self.read_definition(squad_id) or {}
            except ValueError as exc:
                data, entry["error"] = {}, str(exc)
            members = data.get("members")
            entry.update({
                "name": str(data.get("name") or squad_id),
                "description": str(data.get("description") or ""),
                "pattern": str(data.get("pattern") or ""),
                "lead": str(data.get("lead") or ""),
                "members": len(members) if isinstance(members, list) else 0,
                "has_definition": bool(data.get("pattern")),
            })
            squads.append(entry)
        return squads

    def create_squad(self, name: str, description: str = "") -> dict[str, Any]:
        """Create a folder with a skeleton ``squad.json`` (not a squad until it is saved)."""
        name = self._validate_name(name)
        squad_id = self.slug(name)
        folder = self.folder(squad_id)
        if folder.exists():
            raise ValueError(f"Squad already exists: {name}")
        folder.mkdir(parents=True)
        meta = self.write_definition(squad_id, {"name": name, "description": description.strip()})
        return {"created": True, "squad": meta}

    def rename_squad(self, name: str, new_name: str) -> dict[str, Any]:
        """Change a squad's display name. The folder id stays, so registry keys and metrics hold."""
        squad_id = self.resolve(name)
        if squad_id is None:
            raise FileNotFoundError(f"Squad not found: {name}")
        new_name = self._validate_name(new_name)
        data = self.read_definition(squad_id) or {}
        data["name"] = new_name
        return {"renamed": True, "squad": self.write_definition(squad_id, data)}

    @staticmethod
    def builtin_ids() -> frozenset[str]:
        from orchestration.logic_orchestration import squad_registry  # lazy: avoids an import cycle

        return frozenset(squad_registry.DEFAULT_DEFINITIONS)

    def delete_squad(self, name: str) -> dict[str, Any]:
        """Move a squad folder to ``library/.trash/<id>-<timestamp>/``; built-in squads are refused."""
        squad_id = self.resolve(name)
        if squad_id is None:
            raise FileNotFoundError(f"Squad not found: {name}")
        if squad_id in self.builtin_ids():
            raise ValueError(f"'{squad_id}' is a built-in squad and cannot be deleted.")
        self.TRASH_ROOT.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        target = self.TRASH_ROOT / f"{squad_id}-{stamp}"
        suffix = 2
        while target.exists():
            target = self.TRASH_ROOT / f"{squad_id}-{stamp}-{suffix}"
            suffix += 1
        shutil.move(str(self.folder(squad_id)), str(target))
        return {"deleted": True, "id": squad_id, "trash": target.relative_to(REPO_ROOT).as_posix()
                if target.is_relative_to(REPO_ROOT) else str(target)}

    def migrate_legacy(self) -> list[str]:
        """Move ``workspace/squads/<x>/squad.json`` into ``library/squads/<x>/`` once each."""
        moved = []
        if not self.LEGACY_ROOT.is_dir():
            return moved
        for child in sorted(self.LEGACY_ROOT.iterdir()):
            source = child / DEFINITION_FILE
            if not child.is_dir() or child.is_symlink() or not source.is_file() or not self.ID_PATTERN.match(child.name):
                continue
            target = self.SQUAD_ROOT / child.name / DEFINITION_FILE
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(target))
            moved.append(child.name)
            if not any(child.iterdir()):
                child.rmdir()
        if self.LEGACY_ROOT.is_dir() and not any(self.LEGACY_ROOT.iterdir()):
            self.LEGACY_ROOT.rmdir()
        return moved


squad_manager = SquadManager()
