"""Squads doorway: FastAPI routes for squad folders (``library/squads/<id>/``)."""

from fastapi import APIRouter, HTTPException

from squads.logic_squad_folders import squad_manager
from squads.logic_squads import squad_architect
from squads.schemas_squad_folders import SquadFolderSave, SquadRenameRequest, SquadRequest

router = APIRouter(tags=["Squad folders"])


def _invoke(func, *args):
    try:
        return func(*args)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/squads")
def api_list_squads():
    return {"squads": _invoke(squad_architect.list_folders)}


@router.get("/api/squads/{squad_id}")
def api_get_squad(squad_id: str):
    return _invoke(squad_architect.folder_detail, squad_id)


@router.post("/api/squads/create")
def api_create_squad(req: SquadRequest):
    return _invoke(squad_architect.create_folder, req.name, req.description)


@router.put("/api/squads/{squad_id}")
def api_save_squad(squad_id: str, req: SquadFolderSave):
    return _invoke(squad_architect.save_folder, squad_id, req)


@router.post("/api/squads/rename")
def api_rename_squad(req: SquadRenameRequest):
    return _invoke(squad_manager.rename_squad, req.name, req.new_name)


@router.post("/api/squads/delete")
def api_delete_squad(req: SquadRequest):
    return _invoke(squad_architect.delete_folder, req.name)
