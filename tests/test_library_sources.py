"""The agent library: one library/ folder (agents .md + sub-agents .yaml in subfolders, with
nearest-copy lookups) plus extra sources from library/library_paths.json that the whole app
resolves like built-in ones."""

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core_engine.logic_core_engine import agent_library
from core_engine.logic_library_catalog import library_catalog, subagent_catalog, sync_libraries_on_startup
from editor.logic_editor import editor_files
from core_engine import logic_library_sources as library_sources
from library.interface_library import router as library_router, subagent_router
from orchestration.logic_orchestration import SubAgentRunner, squad_library_folder, squad_registry

AGENT_MD = """---
id: {id}
name: {name}
description: {desc}
mode: chat
environment: workspace
---
# {name}

## role
You help.
"""

SUBAGENT_YAML = """id: {id}
name: {name}
description: {desc}
tools: []
prompt: |
  You work in the background.
"""


@pytest.fixture
def roots(tmp_path, monkeypatch):
    library = tmp_path / "library"
    subagents = library / "squads" / "core"   # sub-agents live in library subfolders
    extra_md = tmp_path / "shared" / "agents"
    extra_yaml = tmp_path / "shared" / "workers"
    for folder in (library, subagents, extra_md, extra_yaml):
        folder.mkdir(parents=True)
    (library / "builtin.md").write_text(AGENT_MD.format(id="builtin", name="Builtin", desc="b"), encoding="utf-8")
    (subagents / "core-worker.yaml").write_text(
        SUBAGENT_YAML.format(id="core-worker", name="Core Worker", desc="c"), encoding="utf-8")
    for owner in (agent_library, editor_files):
        monkeypatch.setattr(owner, "LIBRARY_ROOT", library)
        monkeypatch.setattr(owner, "SUBAGENT_LIBRARY_ROOT", library)
    monkeypatch.setattr(agent_library, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(editor_files, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(agent_library, "LEGACY_SUBAGENT_PATHS_FILE", tmp_path / "subAgentLibrary" / "subagent_paths.json")
    return library, subagents, extra_md, extra_yaml


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(library_router)
    app.include_router(subagent_router)
    return TestClient(app)


def test_extra_folders_are_resolved_everywhere(roots):
    library, subagents, extra_md, extra_yaml = roots
    (extra_md / "outside.md").write_text(AGENT_MD.format(id="outside", name="Outside", desc="o"), encoding="utf-8")
    (extra_yaml / "far-worker.yaml").write_text(
        SUBAGENT_YAML.format(id="far-worker", name="Far Worker", desc="f"), encoding="utf-8")
    (library / "library_paths.json").write_text(
        json.dumps({"paths": [str(extra_md), str(extra_yaml)]}), encoding="utf-8")

    agents = {agent["id"]: agent for agent in agent_library.list_agents("workspace")}
    assert set(agents) == {"builtin", "outside"}
    assert agents["outside"]["external"] is True and agents["builtin"]["external"] is False

    assert agent_library.definition_kind("outside") == "prompt"
    assert agent_library.definition_kind("far-worker") == "subagent"
    assert agent_library.load_agent("outside").name == "Outside"
    meta, prompt = SubAgentRunner().load_agent("far-worker")
    assert meta["name"] == "Far Worker" and "background" in prompt

    catalog = {entry["id"]: entry for entry in squad_registry.list_agent_catalog()["subagents"]}
    assert set(catalog) == {"core-worker", "far-worker"}
    assert catalog["far-worker"]["path"].endswith("shared/workers/far-worker.yaml")

    # The editor can open and save definitions from listed folders, but nothing else there.
    outside_path = str(extra_md / "outside.md")
    assert "Outside" in editor_files.read_file_content(outside_path)["content"]
    (extra_md / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        editor_files.read_file_content(str(extra_md / "notes.txt"))


def test_builtin_folder_wins_an_id_clash(roots):
    library, _, extra_md, _ = roots
    (extra_md / "builtin.md").write_text(AGENT_MD.format(id="builtin", name="Shadow", desc="s"), encoding="utf-8")
    (library / "library_paths.json").write_text(json.dumps({"paths": [str(extra_md)]}), encoding="utf-8")

    assert agent_library.find_library_file("builtin") == library / "builtin.md"
    scan = library_catalog.scan()
    assert scan["duplicates"][0]["id"] == "builtin"
    assert scan["duplicates"][0]["ignored"].endswith("shared/agents/builtin.md")


def test_sync_flags_only_files_added_since_last_sync(roots):
    library, subagents, _, _ = roots
    first = sync_libraries_on_startup()
    assert first["library"]["new"] == ["builtin"]  # nothing seen before the first sync
    assert first["subagent"]["new"] == ["core-worker"]
    assert (library / ".library_index.json").is_file()

    (library / "fresh.md").write_text(AGENT_MD.format(id="fresh", name="Fresh", desc="n"), encoding="utf-8")
    (library / "builtin.md").unlink()
    scan = library_catalog.scan()
    assert scan["new"] == ["fresh"]
    assert scan["removed"] == ["builtin"]

    library_catalog.sync()
    assert library_catalog.scan()["new"] == []


def test_broken_definitions_are_reported_not_fatal(roots):
    _, subagents, _, _ = roots
    (subagents / "broken.yaml").write_text("- just\n- a list\n", encoding="utf-8")
    scan = subagent_catalog.scan()
    assert "broken" in scan["errors"]
    assert {entry["id"] for entry in scan["definitions"]} == {"broken", "core-worker"}


def test_paths_api_validates_saves_and_syncs(roots, client):
    library, _, extra_md, _ = roots
    (extra_md / "outside.md").write_text(AGENT_MD.format(id="outside", name="Outside", desc="o"), encoding="utf-8")

    bad = client.put("/api/library/paths", json={"paths": [str(extra_md / "missing")]})
    assert bad.status_code == 400

    saved = client.put("/api/library/paths", json={"paths": [str(extra_md), str(extra_md)]})
    assert saved.status_code == 200
    assert json.loads((library / "library_paths.json").read_text(encoding="utf-8")) == {"paths": [str(extra_md)]}
    assert "outside" in [entry["id"] for entry in saved.json()["definitions"]]

    listing = client.get("/api/library/paths").json()
    assert listing["builtin"]["builtin"] is True and listing["builtin"]["definitions"] == 2
    assert (listing["builtin"]["agents"], listing["builtin"]["subagents"]) == (1, 1)
    assert listing["paths"][0]["type"] == "folder" and listing["paths"][0]["definitions"] == 1

    named = client.put("/api/library/paths", json={"paths": [{"path": str(extra_md), "name": "Shared"}]})
    assert named.status_code == 200
    assert json.loads((library / "library_paths.json").read_text(encoding="utf-8")) == {
        "paths": [{"path": str(extra_md), "name": "Shared"}]
    }
    assert client.get("/api/library/paths").json()["paths"][0]["name"] == "Shared"
    assert agent_library.find_library_file("outside") is not None

    scan = client.get("/api/subagent-library").json()
    assert scan["kind"] == "subagent" and scan["count"] == 1


def test_single_file_entry_and_external_delete_is_refused(roots):
    library, subagents, extra_md, extra_yaml = roots
    single = extra_yaml / "solo.yaml"
    single.write_text(SUBAGENT_YAML.format(id="solo", name="Solo", desc="s"), encoding="utf-8")
    (library / "library_paths.json").write_text(json.dumps({"paths": [str(single)]}), encoding="utf-8")

    assert agent_library.find_subagent_file("solo") == single.resolve()
    with pytest.raises(ValueError, match="extra folder"):
        squad_registry.delete_subagent("solo")
    assert single.is_file()
    with pytest.raises(FileExistsError):
        squad_registry.create_subagent("solo", "Solo again")


def test_library_code_and_index_files_are_not_editable(roots):
    with pytest.raises(ValueError):
        editor_files.resolve_project_path("library/interface_library.py")
    with pytest.raises(ValueError):
        editor_files.resolve_project_path("library/.library_index.json")


def test_one_source_supplies_both_kinds_from_subfolders(roots, client):
    library, subagents, _, _ = roots
    pack = library.parent / "packs"
    nested = pack / "planning-squad-files"
    nested.mkdir(parents=True)
    (nested / "lead.md").write_text(AGENT_MD.format(id="lead", name="Lead", desc="l"), encoding="utf-8")
    (nested / "worker.yaml").write_text(SUBAGENT_YAML.format(id="worker", name="Worker", desc="w"), encoding="utf-8")
    # Not definitions: no frontmatter, no prompt key, an id that does not match, pruned folders.
    (pack / "README.md").write_text("# Notes\n", encoding="utf-8")
    (nested / "compose.yaml").write_text("services: {}\n", encoding="utf-8")
    (nested / "mismatch.yaml").write_text("id: other\nprompt: x\n", encoding="utf-8")
    for pruned in ("node_modules", ".hidden"):
        (pack / pruned).mkdir()
        (pack / pruned / "ghost.md").write_text(AGENT_MD.format(id="ghost", name="Ghost", desc="g"), encoding="utf-8")
    # Listed only in the agent-library JSON, yet it supplies the .yaml sub-agent too.
    (library / "library_paths.json").write_text(
        json.dumps({"paths": [{"path": str(pack), "name": "Packs"}]}), encoding="utf-8")

    assert set(agent_library.library_files()) == {"builtin", "lead"}
    assert set(agent_library.subagent_files()) == {"core-worker", "worker", "mismatch"}
    assert agent_library.definition_kind("lead") == "prompt"
    assert agent_library.definition_kind("worker") == "subagent"
    assert agent_library.find_library_file("ghost") is None
    assert SubAgentRunner().load_agent("worker")[0]["name"] == "Worker"

    catalog = {entry["id"]: entry for entry in squad_registry.list_agent_catalog()["subagents"]}
    assert set(catalog) == {"core-worker", "worker"}  # the mismatched extra file is skipped, not fatal
    assert catalog["worker"]["external"] is True and catalog["worker"]["source"] == str(pack)

    lead = next(agent for agent in agent_library.list_agents("workspace") if agent["id"] == "lead")
    assert lead["source"] == str(pack)

    nested_path = str(nested / "lead.md")
    assert "Lead" in editor_files.read_file_content(nested_path)["content"]
    editor_files.write_file_content(nested_path, AGENT_MD.format(id="lead", name="Lead Two", desc="l"))
    assert agent_library.load_agent("lead").name == "Lead Two"
    with pytest.raises(ValueError):
        editor_files.read_file_content(str(pack / "node_modules" / "ghost.md"))

    sources = client.get("/api/library/sources").json()["sources"]
    assert [source["builtin"] for source in sources] == [True, False]
    extra = sources[1]
    assert (extra["name"], extra["config"], extra["agents"], extra["subagents"]) == ("Packs", "library", 1, 2)
    scan = client.get("/api/subagent-library").json()
    worker = next(entry for entry in scan["definitions"] if entry["id"] == "worker")
    assert worker["source"] == str(pack) and worker["external"] is True


def test_squad_architect_offers_source_agents_with_their_source(roots):
    from squads.logic_squads import squad_architect

    library, _, extra_md, extra_yaml = roots
    (extra_md / "outside.md").write_text(AGENT_MD.format(id="outside", name="Outside", desc="o"), encoding="utf-8")
    (extra_yaml / "far-worker.yaml").write_text(
        SUBAGENT_YAML.format(id="far-worker", name="Far Worker", desc="f"), encoding="utf-8")
    (library / "library_paths.json").write_text(
        json.dumps({"paths": [{"path": str(extra_md.parent), "name": "Shared"}]}), encoding="utf-8")

    overview = squad_architect.overview()
    nodes = {node["id"]: node for node in overview["agents"]}
    assert nodes["outside"]["kind"] == "agent" and nodes["outside"]["external"] is True
    assert nodes["far-worker"]["kind"] == "subagent" and nodes["far-worker"]["source"] == str(extra_md.parent)
    assert nodes["builtin"]["external"] is False and nodes["builtin"]["source"] == "library"
    assert [source["name"] for source in overview["sources"]] == ["library/ (built-in)", "Shared"]


# --- One library with subfolders --------------------------------------------------------


def test_nested_library_folders_load_both_kinds_and_are_builtin(roots):
    library, subagents, _, _ = roots
    group = library / "agents" / "helper"
    group.mkdir(parents=True)
    (group / "helper.md").write_text(AGENT_MD.format(id="helper", name="Helper", desc="h"), encoding="utf-8")
    (group / "notes.md").write_text("# Not an agent: no frontmatter\n", encoding="utf-8")

    assert set(agent_library.library_files()) == {"builtin", "helper"}
    assert agent_library.subagent_files()["core-worker"] == subagents / "core-worker.yaml"
    helper = next(agent for agent in agent_library.list_agents("workspace") if agent["id"] == "helper")
    assert helper["external"] is False and helper["folder"] == "agents/helper"
    assert helper["source"] == "library"
    worker = next(entry for entry in squad_registry.list_agent_catalog()["subagents"] if entry["id"] == "core-worker")
    assert worker["external"] is False and worker["folder"] == "squads/core"

    # Built-in prompts in subfolders can be deleted (sources cannot).
    assert squad_registry.delete_subagent("core-worker")["path"].endswith("library/squads/core/core-worker.yaml")
    assert not (subagents / "core-worker.yaml").exists()


def test_copies_are_not_duplicates_and_the_nearest_copy_wins(roots):
    library, subagents, _, _ = roots
    other = library / "agents" / "solo"
    other.mkdir(parents=True)
    (other / "core-worker.yaml").write_text(
        "# Copy used by solo\n" + SUBAGENT_YAML.format(id="core-worker", name="Solo Copy", desc="c"), encoding="utf-8")

    scan = subagent_catalog.scan()
    assert scan["duplicates"] == []
    entry = next(item for item in scan["definitions"] if item["id"] == "core-worker")
    assert entry["copies"] == ["library/agents/solo/core-worker.yaml", "library/squads/core/core-worker.yaml"]

    assert agent_library.find_subagent_file("core-worker") == other / "core-worker.yaml"  # first in path order
    with library_sources.prefer_folder(subagents):
        assert agent_library.find_subagent_file("core-worker") == subagents / "core-worker.yaml"
        assert SubAgentRunner().load_agent("core-worker")[0]["name"] == "Core Worker"
    with library_sources.prefer_folder(other):
        assert SubAgentRunner().load_agent("core-worker")[0]["name"] == "Solo Copy"


def test_call_subagent_runs_the_copy_in_the_callers_folder(roots, monkeypatch):
    from core_engine import logic_core_engine
    from tools import logic_tools

    library, subagents, _, _ = roots
    # "zz/caller" sorts after "squads/core", so the listed copy is NOT the caller's.
    caller_folder = library / "zz" / "caller"
    caller_folder.mkdir(parents=True)
    (caller_folder / "caller.md").write_text(AGENT_MD.format(id="caller", name="Caller", desc="c"), encoding="utf-8")
    (caller_folder / "core-worker.yaml").write_text(
        SUBAGENT_YAML.format(id="core-worker", name="Caller Copy", desc="c"), encoding="utf-8")
    assert agent_library.find_subagent_file("core-worker") == subagents / "core-worker.yaml"

    seen = []

    def fake_resolved(subagent_id, task_prompt, parameters):
        seen.append(agent_library.find_subagent_file(subagent_id))
        return "{}"

    monkeypatch.setattr(logic_tools, "_run_subagent_resolved", fake_resolved)
    token = logic_core_engine._CURRENT_AGENT_ID.set("caller")
    try:
        logic_tools._run_subagent("core-worker", "task", "{}")
    finally:
        logic_core_engine._CURRENT_AGENT_ID.reset(token)
    logic_tools._run_subagent("core-worker", "task", "{}")  # no caller: the listed copy

    assert seen == [caller_folder / "core-worker.yaml", subagents / "core-worker.yaml"]
    assert logic_tools._caller_folder("") is None


def test_squad_runs_prefer_the_squad_folder(roots, monkeypatch):
    library, subagents, _, _ = roots
    assert squad_library_folder("core") == subagents  # library/squads/<id>/ exists
    assert squad_library_folder("") is None
    monkeypatch.setattr(squad_registry, "get_squad",
                        lambda squad_id: {"primary_agent": "builtin", "subagents": []} if squad_id == "elsewhere" else None)
    assert squad_library_folder("elsewhere") == library  # falls back to the lead's folder


def test_new_prompts_go_to_the_chosen_folder(roots):
    from core_engine.logic_agent_management import agent_management

    library, _, _, _ = roots
    created = squad_registry.create_subagent("fresh-worker", "Fresh Worker")
    assert created["path"] == "library/uncategorized/fresh-worker.yaml"
    assert created["folder"] == "uncategorized"

    created = squad_registry.create_subagent("planned-worker", "Planned", folder="squads/planning")
    assert (library / "squads" / "planning" / "planned-worker.yaml").is_file()

    made = agent_management.scaffold_agent("planner-two", "Planner Two", folder="squads/planning")
    assert made["path"] == "library/squads/planning/planner-two.md"
    assert agent_library.definition_kind("planner-two") == "prompt"
    assert agent_management.delete_agent("planner-two")["deleted"] is True

    for bad in ("../escape", "C:/abs", "squads/../x", "with space", "a/b/c/d/e"):
        with pytest.raises(ValueError):
            squad_registry.create_subagent("bad-one", "Bad", folder=bad)
    assert agent_library.find_subagent_file("bad-one") is None


def test_folders_endpoint_lists_subfolders_with_counts(roots, client):
    library, _, _, _ = roots
    body = client.get("/api/library/folders").json()
    folders = {folder["path"]: folder for folder in body["folders"]}
    assert body["default"] == "uncategorized" and "uncategorized" in folders
    assert folders["squads/core"]["subagents"] == 1


def test_legacy_subagent_paths_are_merged_once(roots, tmp_path):
    library, _, _, extra_yaml = roots
    legacy = tmp_path / "subAgentLibrary" / "subagent_paths.json"
    legacy.parent.mkdir()
    legacy.write_text(json.dumps({"paths": [{"path": str(extra_yaml), "name": "Workers"}]}), encoding="utf-8")
    (extra_yaml / "far-worker.yaml").write_text(
        SUBAGENT_YAML.format(id="far-worker", name="Far Worker", desc="f"), encoding="utf-8")

    sync_libraries_on_startup()
    assert not legacy.exists()
    assert json.loads((library / "library_paths.json").read_text(encoding="utf-8")) == {
        "paths": [{"path": str(extra_yaml), "name": "Workers"}]}
    assert agent_library.find_subagent_file("far-worker") is not None
