"""Skills for agents doorway: the skills in library/skills-for-agents and the folders each squad last used.

The Inventory's Skills for agents section and the Squad folders builder read these routes; agents run
skills with the run_skill tool, never through HTTP.
"""

from pathlib import Path

from fastapi import APIRouter, HTTPException

from orchestration.logic_orchestration import SkillsHost, skills_host, squad_registry

router = APIRouter(tags=["Skills for agents"])


def _invoke(func, *args):
    try:
        return func(*args)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/skills-for-agents")
def api_list_skills():
    """Every kind folder (squad, agents, subagents, micro-agents) with its categories and skills."""
    return {"kinds": skills_host.catalog(), "root": "library/skills-for-agents"}


@router.get("/api/skills-for-agents/{kind}/{category}/{skill}")
def api_get_skill(kind: str, category: str, skill: str):
    """One skill: SKILL.md, its commands and the "## Skills" text an agent with it gets."""
    return _invoke(skills_host.detail, f"{kind}/{category}/{skill}")


@router.get("/api/skills-for-agents/{kind}/{category}/{skill}/code")
def api_skill_code(kind: str, category: str, skill: str):
    """SKILL.md, tests/cases.json and the scripts, shown read-only ("View skill")."""
    return _invoke(skills_host.code, f"{kind}/{category}/{skill}")


@router.post("/api/skills-for-agents/{kind}/{category}/{skill}/test")
def api_test_skill(kind: str, category: str, skill: str):
    """Run the skill's tests/cases.json, each case in throwaway run folders that are deleted afterwards."""
    found = skills_host.skill(f"{kind}/{category}/{skill}")
    if found is None:
        raise HTTPException(status_code=404, detail=f"There is no skill '{kind}/{category}/{skill}'.")
    cases, problems = skills_host.run_cases(found)
    return {"skill": found.id, "cases": cases, "problems": problems,
            "passed": sum(1 for case in cases if case["ok"]), "total": len(cases)}


@router.get("/api/skill-paths/{squad_id}")
def api_skill_paths(squad_id: str):
    """The output folder and assets path the squad's last run used (the windows offer them again), with
    the assets folder's files."""
    if squad_registry.get_squad(squad_id) is None:
        raise HTTPException(status_code=404, detail=f"There is no squad '{squad_id}'.")
    last = skills_host.last_paths(SkillsHost.squad_key(squad_id))
    exists = bool(last["assets"]) and Path(last["assets"]).is_dir()
    return {"squad_id": squad_id, **last, "assets_exists": exists,
            "files": SkillsHost.asset_files(last["assets"]) if exists else []}
