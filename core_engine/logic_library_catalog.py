"""Library catalog: scan the agent library (``library/``, including subfolders) for primary
agents (``*.md``) and sub-agents (``*.yaml``) together with the extra folders/files listed in
``library/library_paths.json``, flag definitions that are new since the last sync, and edit
that JSON. The two catalogs are two views (by kind) of the same folder and sources file.

``sync_libraries_on_startup()`` runs when the server starts: it registers every definition
it finds, logs new ones, load errors, missing tools and id clashes, and records what it saw
in a hidden index (``library/.library_index.json``, ``library/.subagent_index.json``)
so the next sync can tell what is new. Lookups never depend on the index; it only drives
the ``new``/``removed`` flags.
"""

import json
import logging
import threading
from datetime import datetime
from pathlib import Path

import yaml

from core_engine import logic_library_sources as library_sources
from core_engine.logic_core_engine import agent_library, parse_yaml_frontmatter, tool_catalog

logger = logging.getLogger("uvicorn.error")


class LibraryCatalog:
    """One definition library: ``kind`` is ``"library"`` (Markdown) or ``"subagent"`` (YAML)."""

    def __init__(self, kind: str):
        if kind not in ("library", "subagent"):
            raise ValueError(f"Unknown library kind: {kind}")
        self.kind = kind
        self.suffix = ".md" if kind == "library" else ".yaml"
        self.folder = "library/"
        self._lock = threading.Lock()

    # Roots are read from agent_library on every call so tests can point them elsewhere.
    @property
    def root(self) -> Path:
        return agent_library.LIBRARY_ROOT

    @property
    def config_file(self) -> Path:
        return agent_library.library_paths_file

    @property
    def index_file(self) -> Path:
        return self.root / (".library_index.json" if self.kind == "library" else ".subagent_index.json")

    # --- Extra source paths ---------------------------------------------------------

    @staticmethod
    def _describe_source(raw: str) -> dict:
        """Status of one extra source and how many agents (.md) and sub-agents (.yaml) it supplies."""
        resolved = library_sources.resolve_source(raw)
        agents = len(library_sources.source_definition_files(resolved, ".md"))
        subagents = len(library_sources.source_definition_files(resolved, ".yaml"))
        if resolved.is_dir():
            kind = "folder"
        elif resolved.is_file():
            kind = "file" if resolved.suffix.lower() in library_sources.DEFINITION_SUFFIXES else "wrong-type"
        else:
            kind = "missing"
        return {"path": raw, "resolved": resolved.as_posix(), "type": kind,
                "agents": agents, "subagents": subagents, "definitions": agents + subagents}

    def _describe_builtin(self) -> dict:
        agents = len(library_sources.builtin_definition_files(self.root, ".md"))
        subagents = len(library_sources.builtin_definition_files(self.root, ".yaml"))
        return {
            "path": self.root.name, "resolved": self.root.resolve().as_posix(),
            "type": "folder" if self.root.is_dir() else "missing",
            "agents": agents, "subagents": subagents,
            "definitions": agents + subagents, "name": "Built-in", "builtin": True,
            "folders": library_sources.library_folders(self.root),
        }

    def get_paths(self) -> dict:
        """The built-in folder (always first, not removable) followed by this JSON's extra sources."""
        records, error = library_sources.load_source_records(self.config_file)
        builtin = self._describe_builtin()
        return {
            "config": agent_library.display_path(self.config_file),
            "error": error,
            "builtin": builtin,
            "paths": [
                {**self._describe_source(record["path"]), "name": record["name"], "builtin": False}
                for record in records
            ],
        }

    def set_paths(self, paths: list) -> dict:
        """Replace the extra source list, then rescan (definitions it adds stay flagged `new` until
        the next sync). Entries are path strings or ``{"path", "name"}``;
        each must be an existing folder or a .md/.yaml file."""
        cleaned: list = []
        seen: set[str] = set()
        primary = self.root.resolve()
        for value in paths:
            if isinstance(value, dict):
                raw, name = str(value.get("path") or "").strip(), str(value.get("name") or "").strip()
            else:
                raw, name = str(value or "").strip(), ""
            if not raw or raw in seen:
                continue
            resolved = library_sources.resolve_source(raw)
            if resolved == primary:
                continue  # the built-in folder is always scanned
            if not (resolved.is_dir() or (
                    resolved.is_file() and resolved.suffix.lower() in library_sources.DEFINITION_SUFFIXES)):
                raise ValueError(
                    f"'{raw}' is not an existing folder or .md/.yaml file (resolved to {resolved.as_posix()})."
                )
            seen.add(raw)
            cleaned.append({"path": raw, "name": name} if name else raw)

        data: dict = {}
        if self.config_file.is_file():
            try:
                existing = json.loads(self.config_file.read_text(encoding="utf-8-sig") or "{}")
                data = existing if isinstance(existing, dict) else {}
            except ValueError:
                data = {}
        data["paths"] = cleaned
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        self.config_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        return self.scan()

    # --- Scanning -------------------------------------------------------------------

    def _inspect(self, agent_id: str, path: Path) -> dict:
        entry = {
            "id": agent_id,
            "name": agent_id,
            "description": "",
            "path": agent_library.display_path(path),
            "external": not agent_library.is_builtin(path),
            "folder": agent_library.definition_folder(path),
            "source": agent_library.definition_source(path),
            "tools": [],
            "missing_tools": [],
            "error": None,
        }
        try:
            if self.kind == "library":
                profile = agent_library.load_agent_definition_from_md(path)
                meta = parse_yaml_frontmatter(path.read_text(encoding="utf-8"))
                entry.update(name=profile.name, description=profile.description,
                             tools=[str(tool) for tool in profile.tools],
                             environment=str(meta.get("environment") or "workspace"))
            else:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError("Sub-agent definition must be a YAML mapping.")
                declared = str(data.get("id") or agent_id)
                if declared != agent_id:
                    raise ValueError(f"Sub-agent id '{declared}' does not match file name '{path.name}'.")
                tools = data.get("tools") if isinstance(data.get("tools"), list) else []
                entry.update(name=str(data.get("name") or agent_id),
                             description=str(data.get("description") or ""),
                             tools=[str(tool) for tool in tools])
        except Exception as exc:  # a broken file is reported, never fatal to the scan
            entry["error"] = str(exc)
        if entry["tools"]:
            try:
                entry["missing_tools"] = tool_catalog.unknown_tool_names(entry["tools"])
            except Exception:
                pass
        return entry

    def _read_index(self) -> dict:
        try:
            data = json.loads(self.index_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def scan(self) -> dict:
        """Every definition across all sources, with ``new`` set for ones the last sync did not see."""
        files, duplicates = library_sources.definition_files(
            self.root, agent_library.source_config_files, self.suffix)
        copies = library_sources.definition_copies(self.root, self.suffix)
        index = self._read_index()
        known = index.get("known") if isinstance(index.get("known"), dict) else {}
        definitions = []
        for agent_id, path in sorted(files.items()):
            entry = self._inspect(agent_id, path)
            entry["new"] = agent_id not in known
            entry["copies"] = [agent_library.display_path(copy) for copy in copies.get(agent_id, [])]
            definitions.append(entry)
        return {
            "kind": self.kind,
            "folder": self.folder,
            "count": len(definitions),
            "definitions": definitions,
            "new": [entry["id"] for entry in definitions if entry["new"]],
            "removed": sorted(set(known) - set(files)),
            "errors": {entry["id"]: entry["error"] for entry in definitions if entry["error"]},
            "missing_tools": {entry["id"]: entry["missing_tools"] for entry in definitions if entry["missing_tools"]},
            "duplicates": [
                {"id": dup["id"], "used": agent_library.display_path(dup["used"]),
                 "ignored": agent_library.display_path(dup["ignored"])}
                for dup in duplicates
            ],
            "sources": self.get_paths(),
            "last_sync": index.get("synced_at"),
        }

    def sync(self) -> dict:
        """Scan, then record the current definitions as known so later scans flag only newer files."""
        with self._lock:
            result = self.scan()
            synced_at = datetime.now().isoformat(timespec="seconds")
            index = {"synced_at": synced_at,
                     "known": {entry["id"]: entry["path"] for entry in result["definitions"]}}
            try:
                self.index_file.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
            except OSError as exc:
                result["index_error"] = str(exc)
            result["synced_at"] = synced_at
            return result


library_catalog = LibraryCatalog("library")
subagent_catalog = LibraryCatalog("subagent")


def all_sources() -> dict:
    """The built-in library, then the extra sources from library_paths.json. Each entry counts
    the agents and sub-agents it supplies; ``config`` names the JSON it is listed in."""
    listing = library_catalog.get_paths()
    sources = [{**listing["builtin"], "config": "library"}]
    sources += [{**source, "config": "library"} for source in listing["paths"]]
    errors = [listing["error"]] if listing["error"] else []
    return {"sources": sources, "errors": errors,
            "configs": {"library": listing["config"], "subagent": listing["config"]}}


def _log_sync(label: str, result: dict) -> None:
    external = sum(1 for entry in result["definitions"] if entry["external"])
    logger.info("%s: %d definition(s) registered (%d from extra paths).", label, result["count"], external)
    if result["new"]:
        logger.info("%s: new since last start: %s", label, ", ".join(result["new"]))
    if result["removed"]:
        logger.info("%s: no longer present: %s", label, ", ".join(result["removed"]))
    for agent_id, error in result["errors"].items():
        logger.warning("%s: '%s' failed to load: %s", label, agent_id, error)
    for agent_id, missing in result["missing_tools"].items():
        logger.warning("%s: '%s' references unknown tools: %s", label, agent_id, ", ".join(missing))
    for dup in result["duplicates"]:
        logger.warning("%s: duplicate id '%s' - using %s, ignoring %s", label, dup["id"], dup["used"], dup["ignored"])
    sources = result["sources"]
    if sources["error"]:
        logger.warning("%s: %s", label, sources["error"])
    for source in sources["paths"]:
        if source["type"] in ("missing", "wrong-type"):
            logger.warning("%s: extra path '%s' is %s.", label, source["path"],
                           "missing" if source["type"] == "missing" else f"not a {result['folder']} definition file")


def sync_libraries_on_startup() -> dict:
    """Register library/ agents and sub-agents (plus extra paths) and log the outcome."""
    results = {}
    try:
        moved = agent_library.migrate_legacy_sources()
        if moved:
            logger.info("Library sources: moved %s from subAgentLibrary/subagent_paths.json into library_paths.json.",
                        ", ".join(moved))
    except OSError as exc:
        logger.warning("Library sources: could not migrate subAgentLibrary/subagent_paths.json: %s", exc)
    for label, catalog in (("Agent library", library_catalog), ("Sub-agent library", subagent_catalog)):
        try:
            results[catalog.kind] = catalog.sync()
            _log_sync(label, results[catalog.kind])
        except Exception as exc:
            logger.exception("%s sync failed: %s", label, exc)
    return results
