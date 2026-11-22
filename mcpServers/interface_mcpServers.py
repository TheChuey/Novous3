"""MCP doorway: the only entry point into mcpServers for the rest of Novous.

* ``router``: ``/api/mcp/*`` routes to list, add, edit, remove, enable, disable and refresh
  MCP server connections, list their tools and make a test call.
* ``catalog_tools()``: the ToolCatalog's dynamic source; every tool discovered on a
  connected server becomes an agent tool named ``<tool_prefix>_<tool>``, provider
  ``mcp:<server id>``.
* ``start()``: called at Novous startup; connects in the background.
"""

from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool

from mcpServers.logic_mcpServers import mcp_hub

router = APIRouter()


def start() -> None:
    """Connect to every enabled MCP server in the background and refresh the tool catalog after."""
    _install_catalog_listener()
    mcp_hub.start()


def catalog_tools() -> list[tuple[str, str, Callable]]:
    """``(name, provider, function)`` for every tool on a connected server (no network calls)."""
    return [
        (info["catalog_name"], f"mcp:{info['server']}", mcp_hub.tool_function(info))
        for info in mcp_hub.tools()
    ]


def call_tool(server_id: str, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    return mcp_hub.call_tool(server_id, tool, arguments)


_listener_installed = False


def _install_catalog_listener() -> None:
    """After (re)connecting, sync the ToolCatalog so new or removed MCP tools take effect at once."""
    global _listener_installed
    if _listener_installed:
        return

    def sync_catalog() -> None:
        from core_engine.logic_core_engine import tool_catalog

        tool_catalog.load_tools()  # Incremental: only MCP entries are added or dropped.

    mcp_hub.listeners.append(sync_catalog)
    _listener_installed = True


def _not_found(exc: KeyError) -> HTTPException:
    return HTTPException(status_code=404, detail=str(exc.args[0]) if exc.args else str(exc))


@router.get("/api/mcp/servers")
def api_list_servers():
    return {"servers": mcp_hub.status()}


@router.post("/api/mcp/servers")
async def api_add_server(payload: dict):
    try:
        server = mcp_hub.store.add(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await run_in_threadpool(mcp_hub.refresh, server["id"])
    return {"server": server, "servers": mcp_hub.status()}


@router.get("/api/mcp/servers/{server_id}")
def api_get_server(server_id: str):
    try:
        return {"server": mcp_hub.store.get(server_id)}
    except KeyError as exc:
        raise _not_found(exc) from exc


@router.put("/api/mcp/servers/{server_id}")
async def api_update_server(server_id: str, payload: dict):
    try:
        server = mcp_hub.store.update(server_id, payload)
    except KeyError as exc:
        raise _not_found(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    await run_in_threadpool(mcp_hub.refresh, server_id)
    return {"server": server, "servers": mcp_hub.status()}


@router.delete("/api/mcp/servers/{server_id}")
async def api_remove_server(server_id: str):
    try:
        removed = mcp_hub.store.remove(server_id)
    except KeyError as exc:
        raise _not_found(exc) from exc
    await run_in_threadpool(mcp_hub.refresh)
    return {"removed": removed, "servers": mcp_hub.status()}


async def _set_enabled(server_id: str, enabled: bool):
    try:
        mcp_hub.store.update(server_id, {"enabled": enabled})
    except KeyError as exc:
        raise _not_found(exc) from exc
    await run_in_threadpool(mcp_hub.refresh, server_id)
    return {"servers": mcp_hub.status()}


@router.post("/api/mcp/servers/{server_id}/enable")
async def api_enable_server(server_id: str):
    return await _set_enabled(server_id, True)


@router.post("/api/mcp/servers/{server_id}/disable")
async def api_disable_server(server_id: str):
    return await _set_enabled(server_id, False)


@router.post("/api/mcp/servers/{server_id}/refresh")
async def api_refresh_server(server_id: str):
    try:
        mcp_hub.store.get(server_id)
    except KeyError as exc:
        raise _not_found(exc) from exc
    return {"servers": await run_in_threadpool(mcp_hub.refresh, server_id)}


@router.post("/api/mcp/refresh")
async def api_refresh_all():
    return {"servers": await run_in_threadpool(mcp_hub.refresh)}


@router.get("/api/mcp/tools")
def api_list_tools(server_id: str | None = None):
    return {"tools": mcp_hub.tools(server_id)}


@router.post("/api/mcp/servers/{server_id}/tools/{tool}/call")
async def api_call_tool(server_id: str, tool: str, payload: dict | None = None):
    arguments = (payload or {}).get("arguments", payload or {})
    if not isinstance(arguments, dict):
        raise HTTPException(status_code=400, detail="arguments must be a JSON object.")
    return await run_in_threadpool(mcp_hub.call_tool, server_id, tool, arguments)
