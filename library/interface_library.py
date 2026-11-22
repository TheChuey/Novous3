"""Agent-library doorway. ``library/`` holds primary agents (``*.md``) and sub-agents
(``*.yaml``) in subfolders (``squads/<squad>/``, ``agents/<name>/``, ``uncategorized/`` ...);
extra folders/files are listed in ``library/library_paths.json``.

    GET  /api/library          scan agents (``new`` = not seen by the last sync)
    POST /api/library/sync     scan and mark everything as seen
    GET  /api/library/paths    extra paths with their status
    PUT  /api/library/paths    replace the extra paths ({"paths": [...]}), then rescan
    GET  /api/library/sources  the built-in library + extra sources
    GET  /api/library/folders  library subfolders with agent / sub-agent counts

The same routes under ``/api/subagent-library`` give the sub-agent (YAML) view of the same
library and sources file.
"""

from fastapi import APIRouter, HTTPException

from core_engine import logic_library_sources as library_sources
from core_engine.logic_core_engine import agent_library
from core_engine.logic_library_catalog import LibraryCatalog, all_sources, library_catalog, subagent_catalog
from core_engine.schemas_core_engine import LibraryPathsRequest

router = APIRouter(prefix="/api/library", tags=["library"])
subagent_router = APIRouter(prefix="/api/subagent-library", tags=["library"])


def _set_paths(catalog: LibraryCatalog, req: LibraryPathsRequest) -> dict:
    try:
        return catalog.set_paths(
            [entry if isinstance(entry, str) else entry.model_dump() for entry in req.paths]
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


def _mount(target: APIRouter, catalog: LibraryCatalog) -> None:
    target.add_api_route("", catalog.scan, methods=["GET"])
    target.add_api_route("/sync", catalog.sync, methods=["POST"])
    target.add_api_route("/paths", catalog.get_paths, methods=["GET"])

    @target.put("/paths")
    def api_set_paths(req: LibraryPathsRequest):
        return _set_paths(catalog, req)


_mount(router, library_catalog)
_mount(subagent_router, subagent_catalog)


@router.get("/sources")
def api_get_library_sources():
    return all_sources()


@router.get("/folders")
def api_get_library_folders():
    """Subfolders a new agent or sub-agent can be saved in (``uncategorized`` is always offered)."""
    folders = library_sources.library_folders(agent_library.LIBRARY_ROOT)
    if not any(folder["path"] == library_sources.DEFAULT_FOLDER for folder in folders):
        folders.append({"path": library_sources.DEFAULT_FOLDER, "agents": 0, "subagents": 0})
        folders.sort(key=lambda folder: folder["path"].lower())
    return {"root": "library", "default": library_sources.DEFAULT_FOLDER, "folders": folders}
