"""Shared test fixtures."""

import pytest

from orchestration.logic_orchestration import squad_registry
from modelProfiles.logic_modelProfiles import model_profiles
from scratchpadMemory.logic_scratchpadMemory import code_scratchpad, scratchpad, squad_scratchpad


@pytest.fixture(autouse=True)
def isolated_code_scratchpad(tmp_path, monkeypatch):
    """Keep every test away from the real code scratchpad file."""
    path = tmp_path / "code_scratchpad.json"
    monkeypatch.setattr(code_scratchpad, "CODE_SCRATCHPAD_PATH", path)
    return path


@pytest.fixture(autouse=True)
def isolated_squad_scratchpad(tmp_path, monkeypatch):
    """Keep squad run scratchpads away from real user data."""
    monkeypatch.setattr(squad_scratchpad, "PATH", tmp_path / "squad_scratchpad.json")
    monkeypatch.setattr(squad_scratchpad, "_active", set())


@pytest.fixture(autouse=True)
def isolated_model_profiles(tmp_path, monkeypatch):
    """Keep tests off the real model profile file and away from a running Ollama."""
    monkeypatch.setattr(model_profiles, "PROFILES_PATH", tmp_path / "model_profiles.json")
    monkeypatch.setattr(model_profiles, "_fetch_facts", lambda model: None)
    model_profiles._facts.clear()


@pytest.fixture(autouse=True)
def isolated_agent_scratchpad(tmp_path, monkeypatch):
    """Keep every test away from the real agent scratchpad (reads, maps, sub-agent results)."""
    path = tmp_path / "scratchpad.json"
    monkeypatch.setattr(scratchpad, "SCRATCHPAD_PATH", path)
    return path


@pytest.fixture(autouse=True)
def isolated_squad_registry(tmp_path, monkeypatch):
    """Keep every test away from the real squad definitions and metrics files."""
    monkeypatch.setattr(squad_registry, "SQUADS_PATH", tmp_path / "orchestration_squads.json")
    monkeypatch.setattr(squad_registry, "METRICS_PATH", tmp_path / "orchestration_squad_metrics.json")


@pytest.fixture(autouse=True)
def isolated_squad_folders(tmp_path, monkeypatch):
    """Keep squad folders (library/squads, its trash and the legacy workspace/squads) away from
    real data, so the registry never reads a real squad.json during a test."""
    from squads.logic_squad_folders import squad_manager

    monkeypatch.setattr(squad_manager, "SQUAD_ROOT", tmp_path / "library" / "squads")
    monkeypatch.setattr(squad_manager, "TRASH_ROOT", tmp_path / "library" / ".trash")
    monkeypatch.setattr(squad_manager, "LEGACY_ROOT", tmp_path / "workspace" / "squads")


@pytest.fixture(autouse=True)
def isolated_test_suites(tmp_path, monkeypatch):
    """Keep saved test suites and their run history out of the real data directory."""
    from test_environment import logic_test_suites

    monkeypatch.setattr(logic_test_suites, "SUITES_ROOT", tmp_path / "saved_test_suites")


@pytest.fixture(autouse=True)
def fake_rag(tmp_path, monkeypatch):
    """Point Novous's RAG doorway at an in-memory fake daemon: no test touches the real
    RAG-Memory application, its knowledge data, or starts a daemon."""
    from tests import rag_fake_daemon

    monkeypatch.setenv("NOVOUS_RAG_AUTOSTART", "0")
    monkeypatch.setenv("RAG_MEMORY_REGISTRY", str(tmp_path / "rag_registry.json"))
    fake = rag_fake_daemon.install()
    yield fake
    rag_fake_daemon.uninstall()


@pytest.fixture(autouse=True)
def isolated_mcp_servers(tmp_path, monkeypatch):
    """Keep tests off the real MCP server list and away from live MCP connections."""
    from mcpServers.logic_mcpServers import McpConfigStore, mcp_hub

    monkeypatch.setattr(mcp_hub, "store", McpConfigStore(tmp_path / "mcp_servers.json", tmp_path / "none.json"))
    monkeypatch.setattr(mcp_hub, "start", lambda: None)
    monkeypatch.setattr(mcp_hub, "connections", {})
