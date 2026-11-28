"""Squad folders (library/squads/<id>/): pipelines, the one-call save with rollback, trash-based
delete, migration of the legacy metadata folders, and how the registry treats folder squads."""

import json

import pytest
import yaml
from fastapi.testclient import TestClient

from core_engine.logic_core_engine import agent_library
from orchestration.logic_orchestration import squad_registry
from server import app
from squads.logic_squad_folders import derive_linear_pipeline, squad_manager, validate_pipeline
from squads.logic_squads import squad_architect
from squads.schemas_squad_folders import PipelineDraft, SquadFolderSave


@pytest.fixture
def library(tmp_path, monkeypatch):
    library = tmp_path / "library"
    (library / "squads").mkdir(parents=True)
    monkeypatch.setattr(agent_library, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(agent_library, "LIBRARY_ROOT", library)
    monkeypatch.setattr(agent_library, "SUBAGENT_LIBRARY_ROOT", library)
    assert squad_manager.SQUAD_ROOT == library / "squads"  # set by the conftest fixture
    return library


def make_draft(**overrides) -> SquadFolderSave:
    data = {
        "name": "Research",
        "description": "Finds sources and writes a report.",
        "objective": "Answer research questions with a sourced report.",
        "lead": {"agent_id": "research-lead", "name": "Research Lead", "description": "Coordinates the squad",
                 "prompt": "# Research Lead\n\n## Role\nYou lead the research squad."},
        "members": [
            {"agent_id": "researcher", "name": "Researcher", "description": "gathers sources",
             "tools": ["read_file"], "prompt": "# Researcher\n\n## Role\nFind sources."},
            {"agent_id": "writer", "name": "Writer", "description": "writes the report",
             "prompt": "# Writer\n\n## Role\nWrite the report."},
        ],
    }
    data.update(overrides)
    return SquadFolderSave(**data)


def snapshot(folder):
    return {path.name: path.read_bytes() for path in sorted(folder.iterdir()) if path.is_file()}


# --- Pipelines --------------------------------------------------------------------------

def test_linear_and_rework_pipelines_are_valid():
    pipeline = derive_linear_pipeline(["a", "b"])
    assert pipeline["edges"] == [["START", "a"], ["a", "b"], ["b", "FINISH"]]
    assert validate_pipeline(pipeline, "lead", ["a", "b"]) == []
    pipeline["edges"].append(["b", "a"])
    assert validate_pipeline(pipeline, "lead", ["a", "b"]) == []


@pytest.mark.parametrize("change, message", [
    (lambda p: p["edges"].remove(["START", "a"]), "START needs at least one outgoing edge"),
    (lambda p: p["nodes"].append({"agent": "c"}), "Not reachable from START: c"),
    (lambda p: p["edges"].remove(["b", "FINISH"]), "FINISH is not reachable"),
    (lambda p: p["edges"].append(["a", "START"]), "No edge may lead into START"),
    (lambda p: p["edges"].append(["FINISH", "a"]), "No edge may leave FINISH"),
    (lambda p: p["nodes"].append({"agent": "a"}), "only once in the pipeline: a"),
    (lambda p: p["nodes"].append({"agent": "lead"}), "The lead 'lead' cannot be a pipeline node"),
    (lambda p: p["nodes"].append({"agent": "stranger"}), "must be squad members: stranger"),
    (lambda p: p["edges"].append(["a", "ghost"]), "Edge to 'ghost'"),
    (lambda p: p["limits"].update(max_cycles=0), "max_cycles must be a whole number from 1 to 50"),
    (lambda p: p["limits"].update(speed=3), "Unknown pipeline limit 'speed'"),
    (lambda p: p["nodes"][0].update(timeout_s=5), "timeout_s must be a whole number from 10 to 3600"),
])
def test_each_pipeline_rule_is_reported(change, message):
    pipeline = derive_linear_pipeline(["a", "b"])
    change(pipeline)
    errors = validate_pipeline(pipeline, "lead", ["a", "b", "c"])
    assert any(message in error for error in errors), errors


# --- Save ------------------------------------------------------------------------------

def test_save_writes_lead_members_and_definition(library):
    result = squad_architect.save_folder("research", make_draft())
    folder = library / "squads" / "research"

    definition = json.loads((folder / "squad.json").read_text(encoding="utf-8"))
    assert definition["pattern"] == "lead"
    assert definition["lead"] == "research-lead"
    assert definition["members"] == ["researcher", "writer"]
    assert definition["pipeline"]["edges"] == [["START", "researcher"], ["researcher", "writer"], ["writer", "FINISH"]]

    lead = agent_library.load_agent_definition_from_md(folder / "research-lead.md")
    assert (lead.id, lead.name, lead.mode, lead.tools) == ("research-lead", "Research Lead", "agent", [])
    researcher = yaml.safe_load((folder / "researcher.yaml").read_text(encoding="utf-8"))
    assert researcher["type"] == "subagent"
    assert researcher["tools"] == ["read_file"]
    assert researcher["prompt"].startswith("# Researcher")
    assert "write_squad_scratchpad" not in researcher["tools"]

    squad = squad_registry.get_squad("research")
    assert squad["default_pattern"] == "lead"
    assert squad["definition"] == "folder"
    assert (squad["primary_agent"], squad["subagents"]) == ("research-lead", ["researcher", "writer"])
    assert not squad_registry.SQUADS_PATH.exists(), "folder squads are not copied into the registry file"
    assert result["pipeline_errors"] == []
    assert result["nodes"]["researcher"]["in_folder"] is True
    assert result["nodes"]["researcher"]["tools"] == ["read_file"]


def test_second_save_updates_agents_and_keeps_omitted_prompts(library):
    squad_architect.save_folder("research", make_draft())
    draft = make_draft()
    draft.lead.prompt = "# Research Lead\n\n## Role\nRevised."
    draft.members[0].prompt = None  # keep the researcher's prompt
    draft.members[0].tools = []
    draft.members[1].description = "writes and edits the report"
    squad_architect.save_folder("research", draft)

    folder = library / "squads" / "research"
    assert "Revised." in (folder / "research-lead.md").read_text(encoding="utf-8")
    researcher = yaml.safe_load((folder / "researcher.yaml").read_text(encoding="utf-8"))
    assert researcher["prompt"].startswith("# Researcher")
    assert researcher["tools"] == []
    writer = yaml.safe_load((folder / "writer.yaml").read_text(encoding="utf-8"))
    assert writer["description"] == "writes and edits the report"


def test_agents_removed_in_a_save_move_to_the_trash(library):
    squad_architect.save_folder("research", make_draft())
    folder = library / "squads" / "research"
    draft = make_draft(
        lead={"agent_id": "desk-lead", "name": "Desk Lead", "prompt": "# Desk Lead\n\n## Role\nLead."},
        members=[make_draft().members[0]],
    )
    draft.members[0].prompt = None

    result = squad_architect.save_folder("research", draft)

    moved = {entry["file"]: entry for entry in result["removed_files"]}
    assert set(moved) == {"research-lead.md", "writer.yaml"}
    assert all("trash" in entry and "kept" not in entry for entry in moved.values())
    assert not (folder / "research-lead.md").exists() and not (folder / "writer.yaml").exists()
    assert (folder / "researcher.yaml").is_file() and (folder / "desk-lead.md").is_file()
    trashed = sorted(path.name for path in squad_manager.TRASH_ROOT.iterdir())
    assert any(name.startswith("research-writer-") and name.endswith(".yaml") for name in trashed)
    assert any(name.startswith("research-research-lead-") and name.endswith(".md") for name in trashed)
    assert squad_registry.get_squad("research")["primary_agent"] == "desk-lead"


def test_a_removed_agent_another_squad_uses_keeps_its_file(library):
    squad_architect.save_folder("research", make_draft())
    squad_registry.create_squad("Other", "", "", ["writer"])
    draft = make_draft(members=[make_draft().members[0]])
    draft.members[0].prompt = None

    result = squad_architect.save_folder("research", draft)

    assert result["removed_files"] == [{"agent_id": "writer", "file": "writer.yaml", "kept": "squad 'other' still uses it"}]
    assert (library / "squads" / "research" / "writer.yaml").is_file()


def test_the_tools_section_preview_is_what_a_save_writes(library):
    from squad_developement import agent_design

    squad_architect.save_folder("research", make_draft())
    prompt = yaml.safe_load((library / "squads" / "research" / "researcher.yaml").read_text(encoding="utf-8"))["prompt"]
    saved = prompt[prompt.index("## Available Tools"):].strip()

    assert agent_design.tools_section(["read_file"]) == saved
    assert agent_design.tools_section(["read_file", "read_file", "call_subagent"]) == saved
    assert agent_design.tools_section([]) == ""
    with pytest.raises(ValueError, match="Invalid tool names"):
        agent_design.tools_section(["bad name"])
    client = TestClient(app)
    assert client.get("/api/squad-development/tools-section", params={"names": "read_file"}).json()["content"] == saved


def renamed(draft, index, new_id, old_id):
    """Rename a saved agent in a draft (index None is the Lead) and keep its saved prompt."""
    agent = draft.lead if index is None else draft.members[index]
    agent.agent_id, agent.renamed_from, agent.prompt = new_id, old_id, None
    return draft


def test_a_saved_agent_can_be_renamed(library):
    squad_architect.save_folder("research", make_draft())
    folder = library / "squads" / "research"
    # A setting the builder does not edit comes along with the rename.
    data = yaml.safe_load((folder / "researcher.yaml").read_text(encoding="utf-8"))
    (folder / "researcher.yaml").write_text(yaml.safe_dump({**data, "temperature": 0.2}, sort_keys=False), encoding="utf-8")
    draft = renamed(renamed(make_draft(), None, "desk-lead", "research-lead"), 0, "scout", "researcher")

    result = squad_architect.save_folder("research", draft)

    scout = yaml.safe_load((folder / "scout.yaml").read_text(encoding="utf-8"))
    assert (scout["id"], scout["name"], scout["temperature"], scout["tools"]) == ("scout", "Researcher", 0.2, ["read_file"])
    assert scout["prompt"].startswith("# Researcher")
    lead = agent_library.load_agent_definition_from_md(folder / "desk-lead.md")
    assert (lead.id, lead.name) == ("desk-lead", "Research Lead")
    assert "You lead the research squad." in (folder / "desk-lead.md").read_text(encoding="utf-8")
    assert not (folder / "researcher.yaml").exists() and not (folder / "research-lead.md").exists()
    assert {entry["file"] for entry in result["removed_files"]} == {"research-lead.md", "researcher.yaml"}
    assert all("trash" in entry for entry in result["removed_files"])
    definition = json.loads((folder / "squad.json").read_text(encoding="utf-8"))
    assert (definition["lead"], definition["members"]) == ("desk-lead", ["scout", "writer"])
    assert result["nodes"]["scout"]["in_folder"] is True


@pytest.mark.parametrize("change, message", [
    (lambda d: renamed(d, 0, "scout", "ghost"), "'ghost' has no file in this squad's folder"),
    (lambda d: renamed(d, 0, "scout", "writer"), "'writer' is still an agent in this squad"),
    (lambda d: renamed(renamed(d, 0, "scout", "researcher"), 1, "editor", "researcher"), "renamed twice"),
    (lambda d: renamed(d, 0, "writer-2", "writer"), "'writer' is still an agent"),
    (lambda d: renamed(d, None, "researcher", "research-lead"), "Each agent id may appear once|already"),
])
def test_renames_that_cannot_work_are_refused_before_writing(library, change, message):
    squad_architect.save_folder("research", make_draft())
    folder = library / "squads" / "research"
    before = snapshot(folder)
    with pytest.raises(ValueError, match=message):
        squad_architect.save_folder("research", change(make_draft()))
    assert snapshot(folder) == before


def test_an_agent_another_squad_uses_keeps_its_id(library):
    squad_architect.save_folder("research", make_draft())
    squad_registry.create_squad("Other", "", "", ["researcher"])
    with pytest.raises(ValueError, match="squad 'other' also uses 'researcher', so it keeps its id"):
        squad_architect.save_folder("research", renamed(make_draft(), 0, "scout", "researcher"))


def test_a_failed_rename_leaves_the_old_file(library, monkeypatch):
    squad_architect.save_folder("research", make_draft())
    folder = library / "squads" / "research"
    before = snapshot(folder)
    monkeypatch.setattr(squad_registry, "_validate_definition", lambda *args: (_ for _ in ()).throw(RuntimeError("no")))
    with pytest.raises(RuntimeError):
        squad_architect.save_folder("research", renamed(make_draft(), 0, "scout", "researcher"))
    assert snapshot(folder) == before


def test_a_builder_draft_is_kept_until_the_squad_is_saved(library):
    squad_manager.create_squad("Research")
    assert squad_architect.folder_detail("research")["draft"] is None
    version = squad_architect.folder_detail("research")["version"]
    assert len(version) == 12

    kept = squad_manager.write_draft("research", {"name": "Research", "members": [{"agent_id": "a"}]}, base=version)
    detail = squad_architect.folder_detail("research")
    assert detail["draft"]["data"]["members"] == [{"agent_id": "a"}]
    assert detail["draft"]["base"] == version and detail["draft"]["saved_at"] == kept["saved_at"]
    assert (library / "squads" / "research" / ".builder-draft.json").is_file()
    assert squad_manager.list_squads()[0]["id"] == "research", "the draft file is not a squad or an agent"

    result = squad_architect.save_folder("research", make_draft())
    assert result["draft"] is None, "a successful save replaces the draft"
    assert result["version"] != version
    assert not (library / "squads" / "research" / ".builder-draft.json").exists()


def test_builder_drafts_are_checked(library):
    with pytest.raises(FileNotFoundError):
        squad_manager.write_draft("missing", {})
    squad_manager.create_squad("Research")
    with pytest.raises(ValueError, match="JSON object"):
        squad_manager.write_draft("research", ["not", "an", "object"])
    with pytest.raises(ValueError, match="larger than 2 MB"):
        squad_manager.write_draft("research", {"text": "x" * 2_100_000})
    (library / "squads" / "research" / ".builder-draft.json").write_text("{broken", encoding="utf-8")
    assert squad_manager.read_draft("research") is None, "an unreadable draft is ignored"
    assert squad_manager.delete_draft("research") is True
    assert squad_manager.delete_draft("research") is False


def test_a_failed_save_keeps_the_draft(library, monkeypatch):
    squad_manager.create_squad("Research")
    squad_manager.write_draft("research", {"name": "Research"})
    draft = make_draft()
    draft.members[1].prompt = None  # a new agent without a prompt is refused
    with pytest.raises(ValueError):
        squad_architect.save_folder("research", draft)
    assert squad_manager.read_draft("research")["data"] == {"name": "Research"}


def test_failed_save_restores_every_file(library, monkeypatch):
    squad_architect.save_folder("research", make_draft())
    folder = library / "squads" / "research"
    before = snapshot(folder)

    draft = make_draft()
    draft.lead.prompt = "# Changed"
    draft.members.append(draft.members[1].model_copy(update={"agent_id": "editor", "name": "Editor"}))

    def boom(*args):
        raise RuntimeError("catalog check failed")

    monkeypatch.setattr(squad_registry, "_validate_definition", boom)
    with pytest.raises(RuntimeError, match="catalog check failed"):
        squad_architect.save_folder("research", draft)
    assert snapshot(folder) == before
    assert not (folder / "editor.yaml").exists()


def test_failed_first_save_leaves_no_folder(library, monkeypatch):
    monkeypatch.setattr(squad_registry, "_validate_definition", lambda *args: (_ for _ in ()).throw(RuntimeError("no")))
    with pytest.raises(RuntimeError):
        squad_architect.save_folder("fresh", make_draft())
    assert not (library / "squads" / "fresh").exists()


@pytest.mark.parametrize("prepare, change, message", [
    (lambda lib: (lib / "uncategorized").mkdir() or (lib / "uncategorized" / "writer.yaml").write_text(
        "id: writer\nname: Writer\nprompt: x\n", encoding="utf-8"), None, "already used by"),
    (lambda lib: (lib / "research-lead.yaml").write_text("id: research-lead\nprompt: x\n", encoding="utf-8"),
     None, r"it must be an agent \(\.md\)"),
    (None, lambda d: d.members[0].tools.append("call_subagent"), "call_subagent is not allowed"),
    (None, lambda d: d.members[0].tools.append("not_a_tool"), "unregistered tools not_a_tool"),
    (None, lambda d: setattr(d.members[1], "prompt", None), "a new agent needs a prompt"),
    (None, lambda d: setattr(d.lead, "name", 'The "Lead"'), "cannot contain double quotes"),
    (None, lambda d: d.members.append(d.members[0]), "Each agent id may appear once"),
    (None, lambda d: setattr(d, "pipeline", PipelineDraft(nodes=[{"agent": "researcher"}, {"agent": "writer"}],
                                                          edges=[["START", "researcher"]])), "FINISH is not reachable"),
])
def test_invalid_drafts_are_refused_before_writing(library, prepare, change, message):
    if prepare:
        prepare(library)
    draft = make_draft()
    if change:
        change(draft)
    draft = SquadFolderSave(**draft.model_dump())
    with pytest.raises(ValueError, match=message):
        squad_architect.save_folder("research", draft)
    assert not (library / "squads" / "research").exists()


def test_code_squad_cannot_be_redefined(library):
    with pytest.raises(ValueError, match="its own plan/build/test/fix pipeline"):
        squad_architect.save_folder("code-squad", make_draft())


# --- Registry -----------------------------------------------------------------------------

def test_registry_routes_folder_squad_changes_to_squad_folders(library):
    squad_architect.save_folder("research", make_draft())

    with pytest.raises(ValueError, match="change its lead, members or pattern in Squad folders"):
        squad_registry.update_squad("research", subagents=["writer"])
    renamed = squad_registry.update_squad("research", name="Research Desk", subagents=["researcher", "writer"])
    assert renamed["name"] == "Research Desk"
    assert json.loads((library / "squads" / "research" / "squad.json").read_text(encoding="utf-8"))["name"] == "Research Desk"
    with pytest.raises(ValueError, match="delete it from Squad folders"):
        squad_registry.delete_squad("research")
    with pytest.raises(ValueError, match="defined in a squad folder"):
        squad_registry.create_squad("Other", "", "", ["writer"], "lead")


def test_label_only_folder_is_not_a_squad_but_renames_a_registry_squad(library):
    squad_manager.create_squad("Planning")
    assert all(item["squad_id"] != "planning" for item in squad_registry.list_squads()), \
        "a label-only squad.json does not make a squad by itself"

    squad_architect.save_folder("research", make_draft())  # provides the writer sub-agent
    squad_registry.create_squad("Notes", "", "", ["writer"])
    (library / "squads" / "notes").mkdir()
    (library / "squads" / "notes" / "squad.json").write_text('{"name": "Notes Desk"}', encoding="utf-8")
    squad = squad_registry.get_squad("notes")
    assert (squad["name"], squad["definition"], squad["default_pattern"]) == ("Notes Desk", "registry", "sequential")


# --- Delete, rename, migrate --------------------------------------------------------------

def test_delete_moves_the_folder_to_trash_and_drops_metrics(library):
    squad_architect.save_folder("research", make_draft())
    squad_registry.record_squad_run("research", True, 10)

    result = squad_architect.delete_folder("research")

    assert result["deleted"] is True and result["unregistered"] is True
    assert not (library / "squads" / "research").exists()
    trashed = list(squad_manager.TRASH_ROOT.glob("research-*"))
    assert len(trashed) == 1 and (trashed[0] / "researcher.yaml").is_file()
    assert squad_registry.get_squad("research") is None
    assert "research" not in json.loads(squad_registry.METRICS_PATH.read_text(encoding="utf-8"))


def test_delete_refuses_built_in_squads_and_shared_agents(library):
    (library / "squads" / "rag-squad").mkdir()
    with pytest.raises(ValueError, match="built-in squad"):
        squad_architect.delete_folder("rag-squad")

    squad_architect.save_folder("research", make_draft())
    squad_registry.create_squad("Other", "", "", ["writer"])
    with pytest.raises(ValueError, match="other uses writer"):
        squad_architect.delete_folder("research")
    assert (library / "squads" / "research").is_dir()


def test_rename_changes_only_the_display_name(library):
    squad_manager.create_squad("Research Team", "notes")
    result = squad_manager.rename_squad("Research Team", "Review Team")
    assert result["squad"]["id"] == "research-team"
    assert result["squad"]["name"] == "Review Team"
    assert squad_manager.resolve("Review Team") == "research-team"
    assert (library / "squads" / "research-team" / "squad.json").is_file()


def test_legacy_metadata_folders_move_into_the_library():
    legacy = squad_manager.LEGACY_ROOT
    (legacy / "planner").mkdir(parents=True)
    (legacy / "planner" / "squad.json").write_text('{"name": "Planner", "id": "planner"}', encoding="utf-8")
    (legacy / "kept").mkdir()
    (legacy / "kept" / "squad.json").write_text('{"name": "Old"}', encoding="utf-8")
    (squad_manager.SQUAD_ROOT / "kept").mkdir(parents=True)
    (squad_manager.SQUAD_ROOT / "kept" / "squad.json").write_text('{"name": "New"}', encoding="utf-8")

    assert squad_manager.migrate_legacy() == ["planner"]
    assert squad_manager.read_definition("planner")["name"] == "Planner"
    assert squad_manager.read_definition("kept")["name"] == "New"
    assert not (legacy / "planner").exists()
    assert (legacy / "kept" / "squad.json").is_file(), "an existing target is never overwritten"


# --- API --------------------------------------------------------------------------------

def test_squad_folder_api_round_trip(library):
    client = TestClient(app)
    body = make_draft().model_dump()

    response = client.put("/api/squads/research", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["squad"]["pattern"] == "lead"

    response = client.get("/api/squads/research")
    assert response.status_code == 200
    assert set(response.json()["nodes"]) == {"research-lead", "researcher", "writer"}

    listed = {item["id"]: item for item in client.get("/api/squads").json()["squads"]}
    assert listed["research"]["registered"] is True and listed["research"]["pattern"] == "lead"

    body["members"][0]["tools"] = ["call_subagent"]
    assert client.put("/api/squads/research", json=body).status_code == 400
    assert client.get("/api/squads/missing").status_code == 404

    kept = client.put("/api/squads/research/draft", json={"data": {"name": "Unfinished"}, "base": "abc"})
    assert kept.status_code == 200 and kept.json()["base"] == "abc"
    assert client.get("/api/squads/research").json()["draft"]["data"] == {"name": "Unfinished"}
    assert client.put("/api/squads/missing/draft", json={"data": {}}).status_code == 404
    assert client.put("/api/squads/research/draft", json={"data": []}).status_code == 422
    assert client.put("/api/squads/Bad%20Id/draft", json={"data": {}}).status_code == 400
    assert client.delete("/api/squads/research/draft").json() == {"deleted": True}
    assert client.get("/api/squads/research").json()["draft"] is None
    assert client.post("/api/squads/delete", json={"name": "research"}).status_code == 200
