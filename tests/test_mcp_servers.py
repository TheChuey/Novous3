"""MCP client hub: discovery, schema-to-signature, coercion, envelopes, catalog sync, routes.

A tiny FastMCP server (written to a temp folder, run over stdio) stands in for a real
application; nothing here touches the user's MCP servers or RAG data.
"""

import inspect
import json
import sys
import textwrap

import pytest
from fastapi.testclient import TestClient

from core_engine.logic_core_engine import tool_catalog
from mcpServers.logic_mcpServers import McpConfigStore, McpHub, mcp_hub

TINY_SERVER = textwrap.dedent('''
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("tiny")

    @mcp.tool()
    def add(a: int, b: int, note: str = "") -> int:
        """Add two integers."""
        return a + b

    @mcp.tool()
    def describe(text: str, shout: bool = False) -> str:
        """Return a JSON description of the text."""
        import json
        return json.dumps({"text": text.upper() if shout else text, "length": len(text)})

    @mcp.tool()
    def explode() -> str:
        """Always fails."""
        raise ValueError("boom")

    if __name__ == "__main__":
        mcp.run()
''')


@pytest.fixture
def tiny_server(tmp_path):
    script = tmp_path / "tiny_server.py"
    script.write_text(TINY_SERVER, encoding="utf-8")
    return {"id": "tiny", "name": "Tiny", "transport": "stdio", "command": sys.executable,
            "args": [str(script)], "tool_prefix": "tiny", "timeout_seconds": 30}


@pytest.fixture
def hub(tmp_path, tiny_server):
    store = McpConfigStore(tmp_path / "servers.json", tmp_path / "none.json")
    store.add(tiny_server)
    hub = McpHub(store)
    yield hub
    hub.shutdown()


def test_config_store_validates_and_persists(tmp_path):
    store = McpConfigStore(tmp_path / "servers.json", tmp_path / "none.json")
    with pytest.raises(ValueError, match="url"):
        store.add({"name": "Bad", "transport": "streamable_http", "url": "localhost"})
    with pytest.raises(ValueError, match="transport"):
        store.add({"name": "Bad", "transport": "carrier-pigeon"})
    server = store.add({"name": "My App", "url": "http://127.0.0.1:9/mcp"})
    assert (server["id"], server["transport"], server["tool_prefix"]) == ("my-app", "streamable_http", "my_app")
    with pytest.raises(ValueError, match="already exists"):
        store.add({"name": "My App", "url": "http://127.0.0.1:9/mcp"})
    assert store.update("my-app", {"enabled": False})["enabled"] is False
    assert [item["id"] for item in McpConfigStore(store.path, store.example).load()] == ["my-app"]
    store.remove("my-app")
    assert store.load() == []


def test_discovers_tools_and_calls_them_with_coerced_arguments(hub):
    status = hub.refresh()
    assert status[0]["state"] == "connected", status
    tools = {tool["name"]: tool for tool in hub.tools()}
    assert set(tools) == {"add", "describe", "explode"}
    assert tools["add"]["catalog_name"] == "tiny_add"

    add = hub.tool_function(tools["add"])
    assert str(inspect.signature(add)) == "(a, b, note='')"
    assert add is hub.tool_function(tools["add"])  # stable object for the catalog
    envelope = json.loads(add(a="2", b="3"))  # models send strings
    assert envelope["ok"] is True and envelope["result"] == 5
    assert (envelope["server"], envelope["tool"]) == ("tiny", "add")

    describe = hub.tool_function(tools["describe"])
    assert json.loads(describe(text="hi", shout="true"))["result"] == {"text": "HI", "length": 2}


def test_failures_return_an_error_envelope_and_raise_for_agents(hub):
    hub.refresh()
    envelope = hub.call_tool("tiny", "explode")
    assert envelope["ok"] is False and "boom" in envelope["error"]
    explode = hub.tool_function(next(tool for tool in hub.tools() if tool["name"] == "explode"))
    with pytest.raises(RuntimeError, match="boom"):
        explode()
    unknown = hub.call_tool("nope", "x")
    assert (unknown["ok"], unknown["server"], unknown["error"]) == (False, "nope", "No MCP server 'nope'.")


def test_unreachable_server_is_reported_without_blocking(tmp_path):
    store = McpConfigStore(tmp_path / "servers.json", tmp_path / "none.json")
    store.add({"id": "down", "name": "Down", "url": "http://127.0.0.1:9/mcp", "connect_timeout_seconds": 3})
    hub = McpHub(store)
    try:
        status = hub.refresh()
        assert status[0]["state"] == "error" and status[0]["error"]
        assert hub.tools() == []
        assert hub.call_tool("down", "anything")["ok"] is False
    finally:
        hub.shutdown()


def test_catalog_gains_and_drops_mcp_tools(tiny_server):
    mcp_hub.store.add(tiny_server)
    try:
        mcp_hub.refresh()
        tool_catalog.load_tools()
        meta = tool_catalog.registry["tiny_add"]
        assert meta["provider"] == "mcp:tiny"
        assert tool_catalog.tool_parameters("tiny_add")[0]["name"] == "a"
        mcp_hub.store.update("tiny", {"enabled": False})
        mcp_hub.refresh()
        tool_catalog.load_tools()
        assert "tiny_add" not in tool_catalog.registry
        assert "calculator" in tool_catalog.registry  # built-ins untouched
    finally:
        mcp_hub.shutdown()
        mcp_hub.connections.clear()


def test_routes_add_list_and_call(tiny_server):
    from server import app

    client = TestClient(app)
    try:
        added = client.post("/api/mcp/servers", json=tiny_server)
        assert added.status_code == 200, added.text
        assert added.json()["servers"][0]["state"] == "connected"
        tools = client.get("/api/mcp/tools", params={"server_id": "tiny"}).json()["tools"]
        assert {tool["catalog_name"] for tool in tools} == {"tiny_add", "tiny_describe", "tiny_explode"}
        called = client.post("/api/mcp/servers/tiny/tools/add/call", json={"arguments": {"a": 4, "b": 5}})
        assert called.json()["result"] == 9
        disabled = client.post("/api/mcp/servers/tiny/disable").json()["servers"][0]
        assert disabled["state"] == "disabled"
        assert client.delete("/api/mcp/servers/tiny").status_code == 200
        assert client.get("/api/mcp/servers").json()["servers"] == []
    finally:
        mcp_hub.shutdown()
        mcp_hub.connections.clear()
