"""Compatibility and safety checks for the opt-in flat skill catalog."""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

import server
from core_engine.logic_core_engine import OPT_IN_FLAT_SKILL_TOOLS, apply_model_limits
from core_engine.schemas_core_engine import AgentProfile
from micro_agents import interface as micro
from orchestration import logic_orchestration as orch
from squad_skills import interface as sk
from tests.test_squad_skills import make_skill

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / "library" / "skills-for-agents"
FLAT = ROOT / "skills"


def test_catalog_covers_every_legacy_skill_and_copies_its_files():
    legacy = sk.all_skills(LEGACY)
    entries = sk.flat_entries(FLAT)
    assert {entry["id"] for entry in entries} == set(legacy)
    for entry in entries:
        skill = legacy[entry["id"]]
        assert skill.id in sk.flat_document(FLAT, entry)
        sk.flat_build_skill(FLAT, entry, skill)
        slug = skill.id.replace("/", "-")
        for field, prefix, original in (
                ("scripts", f"skills/scripts_skills/{slug}/scripts/", Path(skill.folder) / "scripts"),
                ("assets", f"skills/assets/{slug}/assets/", Path(skill.folder) / "assets")):
            for name in entry[field]:
                assert (ROOT / name).read_bytes() == (original / name.removeprefix(prefix)).read_bytes()


def test_catalog_tools_filter_and_reject_invalid_paths():
    entries = json.loads(orch.read_skill_toc("microagent", "validation"))["skills"]
    assert entries and all("microagent" in entry["roles"] and "validation" in entry["id"] for entry in entries)
    entry = entries[0]
    assert json.loads(orch.read_skill_doc(entry["doc"]))["id"] == entry["id"]
    assert all(item["skill"] == entry["id"]
               for item in json.loads(orch.list_skill_assets(entry["id"]))["files"])
    with pytest.raises(ValueError):
        sk.flat_path_inside(FLAT, "skills/assets/../../server.py", "assets")
    with pytest.raises(ValueError):
        orch.read_skill_doc("../../server.py")
    with pytest.raises(ValueError):
        orch.read_skill_toc("unknown")


@pytest.fixture
def flat_example(tmp_path, monkeypatch):
    source = '''import os
from pathlib import Path

def build():
    """Copy the skill's own asset."""
    data = (Path(os.environ["NOVOUS_SKILL_DIR"]) / "assets" / "message.txt").read_text()
    Path("result.txt").write_text(data)
    print("RESULT: PASS build: asset copied")
'''
    legacy_root = tmp_path / "legacy"
    original = make_skill(legacy_root, "files", "example", source, kind="squad")
    ident = "squad/files/example"
    skill = sk.all_skills(legacy_root)[ident]
    root = tmp_path / "skills"
    slug = ident.replace("/", "-")
    script_root = root / "scripts_skills" / slug / "scripts"
    script_root.parent.mkdir(parents=True)
    shutil.copytree(original / "scripts", script_root)
    assets = root / "assets" / slug / "assets"
    assets.mkdir(parents=True)
    (assets / "message.txt").write_text("real asset", encoding="utf-8")
    script = f"skills/scripts_skills/{slug}/scripts/tool.py"
    entry = {"id": ident, "title": "Example", "description": "Copy one asset.",
             "doc": f"skills/skills-{slug}.md", "scripts": [script], "allowed_scripts": [script],
             "assets": [f"skills/assets/{slug}/assets/message.txt"],
             "roles": ["squad", "agent", "subagent", "microagent"],
             "works_in": "copy", "timeout_s": 20}
    (root / "TOC_skills.md").write_text("---\n" + yaml.safe_dump({"skills": [entry]}) + "---\n", encoding="utf-8")
    (root / f"skills-{slug}.md").write_text("# Example\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    host = orch.SkillsHost()
    host.flat_root = root
    host.start_run("flat-test", sk.Folders(str(project)))
    monkeypatch.setattr(orch.SkillsHost, "flat_root", root)
    monkeypatch.setattr(orch.SkillsHost, "root", legacy_root)
    orch.skills_host.start_run("flat-micro-test", sk.Folders(str(project)))
    yield host, skill, script, project
    orch.skills_host.end_run("flat-micro-test")
    with orch._tool_evidence_lock:
        orch.TOOL_EVIDENCE.pop("flat-micro-test", None)


def test_flat_execution_uses_copied_assets_and_enforces_permissions(flat_example):
    host, skill, script, project = flat_example
    def call(script_path=script, command="build", timeout=0, allowed=None):
        return json.loads(host.run_flat(script_path, command, {}, timeout, "flat-test", "agent", [skill], allowed))

    assert call()["status"] == "PASS"
    assert (project / "result.txt").read_text() == "real asset"
    assert call(script_path="skills/scripts_skills/other/tool.py")["status"] == "ERROR"
    assert call(command="missing")["status"] == "ERROR"
    assert call(timeout=21)["status"] == "ERROR"
    assert call(allowed=["other"])["status"] == "ERROR"
    assert json.loads(host.run_flat(script, "build", {}, 0, "flat-test", "agent", []))["status"] == "ERROR"
    assert sk.reply_problems("RESULT: PASS imaginary: done", ["RESULT: PASS build: asset copied"])
    assert sk.reply_problems("RESULT: ERROR imaginary: failed", [])


def test_flat_execution_does_not_accept_a_missing_exit_code(flat_example, monkeypatch):
    host, skill, script, _ = flat_example
    monkeypatch.setattr(host, "execute", lambda code, timeout: ("RESULT: PASS build: no exit code", "", None, False, 1))
    result = json.loads(host.run_flat(script, "build", {}, 0, "flat-test", "agent", [skill]))
    assert result["status"] == "ERROR"
    assert "exit code" in result["problem"]


def test_flat_execution_preserves_a_real_error_line(flat_example, monkeypatch):
    host, skill, script, _ = flat_example
    monkeypatch.setattr(host, "execute", lambda code, timeout: ("RESULT: ERROR build: failed", "", 1, False, 1))
    result = json.loads(host.run_flat(script, "build", {}, 0, "flat-test", "agent", [skill]))
    assert result["status"] == "ERROR"
    assert result["result"] == "RESULT: ERROR build: failed"


def test_micro_flat_tool_records_real_evidence(flat_example):
    _, skill, script, _ = flat_example
    definition = micro.MicroAgentDef(id="micro-test", name="Micro", tools=["run_skill_script"],
                                     skills=[skill.id], commands=["build"])
    host = orch.micro_host.for_run("flat-micro-test", "member", []).for_micro(definition)
    result = json.loads(host.call_tool("run_skill_script", {"script": script, "command": "build"}))
    assert result["status"] == "PASS"
    evidence = orch.tool_results("flat-micro-test")
    assert evidence[-1].agent == "micro:micro-test"
    assert evidence[-1].tool == "run_skill_script"
    assert json.loads(evidence[-1].content)["result"].startswith("RESULT: PASS")


def test_micro_worker_can_use_flat_script_and_python_writer(flat_example, monkeypatch):
    _, skill, _, project = flat_example
    definition = micro.MicroAgentDef(
        id="micro-worker", name="Worker", role="worker", focus="Build a file.",
        tools=["run_skill_script", "write_python_file"], skills=[skill.id], commands=["build"],
    )
    replies = iter([
        {"script": f"{skill.id}/scripts/tool.py", "command": "build", "args": {}},
        {"tool": "write_python_file", "args": {"relative_path": "worker.py", "code": "print('hello')"}},
    ])
    monkeypatch.setattr(orch.micro_host, "ask_for", lambda model: lambda messages, schema: next(replies))
    host = orch.micro_host.for_run("flat-micro-test", "member", [])
    result = micro.run_micro(definition, [micro.MicroItem("task", "Build the file.")], host, "Build the file.")
    assert result.status == "pass", result.items
    assert (project / "worker.py").read_text(encoding="utf-8") == "print('hello')\n"
    assert [item.tool for item in orch.tool_results("flat-micro-test")][-2:] == [
        "run_skill_script", "write_python_file"]


def test_asset_listing_includes_shared_drop_ins(flat_example):
    assets = orch.skills_host.flat_root / "assets"
    (assets / "shared-logo.svg").write_text("<svg/>", encoding="utf-8")
    files = json.loads(orch.list_skill_assets())["files"]
    assert any(item["path"] == "skills/assets/shared-logo.svg" and not item["skill"] for item in files)


@pytest.mark.parametrize("ident,command,args,expected", [
    ("subagents/files/project-assets", "copy_templates", {"name": "readme"}, "README.md"),
    ("squad/project/project-setup", "start_project", {"name": "test-project", "packages": "none"}, "project.json"),
])
def test_real_migrated_skills_run_in_their_original_execution_modes(tmp_path, ident, command, args, expected):
    entry = next(item for item in sk.flat_entries(FLAT) if item["id"] == ident)
    root = tmp_path / "skills"
    root.mkdir()
    for name in entry["scripts"] + entry["assets"]:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    (root / "TOC_skills.md").write_text("---\n" + yaml.safe_dump({"skills": [entry]}) + "---\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    host = orch.SkillsHost()
    host.flat_root = root
    host.start_run("real-flat-test", sk.Folders(str(project)))
    legacy = sk.all_skills(LEGACY)[ident]
    result = json.loads(host.run_flat(entry["allowed_scripts"][0], command, args, 0,
                                      "real-flat-test", "agent", [legacy]))
    assert result["status"] == "PASS", result
    assert (project / expected).is_file()


@pytest.mark.parametrize("ident", [
    "subagents/code-checks/python-project",
    "subagents/files/project-assets",
    "squad/documents/markdown-report",
    "squad/project/project-setup",
    "squad/apps/pywebview-webpage",
    "squad/web-design/design-profiles",
])
def test_migrated_skills_pass_their_existing_cases(tmp_path, ident):
    entry = next(item for item in sk.flat_entries(FLAT) if item["id"] == ident)
    legacy = sk.all_skills(LEGACY)[ident]
    root = tmp_path / "skills"
    for name in entry["scripts"] + entry["assets"]:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    flat = sk.flat_build_skill(root, entry, legacy)
    shutil.copytree(Path(legacy.folder) / "tests", Path(flat.folder) / "tests")
    results, problems = sk.run_cases(flat, orch.SkillsHost.execute)
    assert not problems
    assert results and all(case["ok"] for case in results), results


def test_existing_skill_routes_and_inventory_remain_available():
    client = TestClient(server.app)
    response = client.get("/api/skills-for-agents")
    assert response.status_code == 200
    assert {kind["id"] for kind in response.json()["kinds"]} == {"squad", "agents", "subagents", "micro-agents"}
    assert client.get("/api/skills-for-agents/squad/project/project-setup").status_code == 200
    assert client.get("/inventory").status_code == 200


def test_python_writer_validates_without_executing_and_enforces_boundaries(flat_example):
    host, _, _, project = flat_example
    content = "```python\r\nraise RuntimeError('must not execute')\r\n```\r\n"
    result = json.loads(host.write_flat_python("src/demo.py", content, False, "flat-test", "agent"))
    assert result["status"] == "PASS" and result["executed"] is False
    assert (project / "src" / "demo.py").read_bytes() == b"raise RuntimeError('must not execute')\n"
    invalid = json.loads(host.write_flat_python("bad.py", "def bad(:\n pass", False, "flat-test", "agent"))
    assert invalid["status"] == "ERROR" and "line 1" in invalid["problem"]
    assert not (project / "bad.py").exists()
    for path in ("../escape.py", ".venv/a.py", "src/demo.py"):
        assert json.loads(host.write_flat_python(path, "print(1)", False, "flat-test", "agent"))["status"] == "ERROR"
    assert json.loads(host.write_flat_python("src/demo.py", "print(2)", True, "flat-test", "agent"))["status"] == "PASS"


def test_flat_tools_are_opt_in_even_for_an_unrestricted_agent(monkeypatch):
    monkeypatch.setattr(orch.model_profiles, "effective", lambda _: {"max_tools": None, "num_ctx": 4096})
    agent = SimpleNamespace()
    apply_model_limits(agent, AgentProfile(mode="agent", tools=[]), "test")
    assert not (set(agent.tools) & OPT_IN_FLAT_SKILL_TOOLS)
    apply_model_limits(agent, AgentProfile(mode="agent", tools=["read_skill_toc"]), "test")
    assert "read_skill_toc" in agent.tools
