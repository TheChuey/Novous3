"""MCP client hub: connects Novous to independent MCP servers and exposes their tools.

* ``McpConfigStore``: the server list in ``mcp_servers.json`` (add, edit, remove, enable).
* ``McpHub``: one background asyncio loop; one long-lived ``ClientSession`` per enabled
  server (streamable HTTP or stdio), owned by its own task so the SDK's cancel scopes stay
  in one task. Tools are discovered on connect and cached; ``call_tool`` is synchronous
  for Novous's tool runtime and returns one envelope shape for every server.
* ``tool_function``: wraps one MCP tool as a plain Python callable whose signature is built
  from the tool's input schema, so the ToolCatalog and ``Agent.act`` treat it like any other
  tool (argument binding, string-to-type coercion, telemetry).

Nothing here knows about any particular server; RAG-Memory is just the first entry.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import keyword
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

LOGGER = logging.getLogger(__name__)

COMPONENT_ROOT = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("MCP_SERVERS_CONFIG") or COMPONENT_ROOT / "mcp_servers.json")
EXAMPLE_PATH = COMPONENT_ROOT / "mcp_servers.example.json"
DEFAULT_TIMEOUT = 120.0
CONNECT_TIMEOUT = 20.0
TRANSPORTS = {"streamable_http", "stdio"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-") or "server"


def _identifier(text: str) -> str:
    name = re.sub(r"\W+", "_", str(text)).strip("_") or "arg"
    if name[0].isdigit() or keyword.iskeyword(name):
        name = f"arg_{name}"
    return name


def resolve_secret(value: str) -> str:
    """``env:NAME`` reads an environment variable; ``keyring:service:name`` reads Windows
    Credential Manager (via keyring); anything else is used literally. A scheme word may
    come first, so ``Bearer keyring:RagMemory:home-pc`` becomes ``Bearer <token>``."""
    text = str(value or "")
    scheme, _, rest = text.partition(" ")
    if rest and rest.startswith(("env:", "keyring:")):
        return f"{scheme} {resolve_secret(rest)}"
    if text.startswith("env:"):
        return os.environ.get(text[4:], "")
    if text.startswith("keyring:"):
        parts = text[8:].split(":", 1)
        service, name = (parts if len(parts) == 2 else ("RagMemory", parts[0]))
        try:
            import keyring

            return keyring.get_password(service, name) or ""
        except Exception:
            return ""
    return text


# --- configuration --------------------------------------------------------------------

class McpConfigStore:
    """``mcp_servers.json``: ``{"servers": [McpServerConfig, ...]}`` (gitignored; seeded from the example)."""

    def __init__(self, path: Path = CONFIG_PATH, example: Path = EXAMPLE_PATH):
        self.path = Path(path)
        self.example = Path(example)
        self._lock = threading.RLock()

    def load(self) -> list[dict[str, Any]]:
        with self._lock:
            if not self.path.exists() and self.example.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.example, self.path)
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return []
            servers = data.get("servers") if isinstance(data, dict) else None
            return [self._normalize(item) for item in servers or [] if isinstance(item, dict)]

    def _write(self, servers: list[dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump({"servers": servers}, handle, indent=2)
                handle.write("\n")
            os.replace(temp, self.path)
        except Exception:
            Path(temp).unlink(missing_ok=True)
            raise

    @staticmethod
    def _normalize(item: dict[str, Any]) -> dict[str, Any]:
        server = dict(item)
        server["id"] = _slug(server.get("id") or server.get("name") or "server")
        server.setdefault("name", server["id"])
        server["enabled"] = bool(server.get("enabled", True))
        server["transport"] = server.get("transport") or ("stdio" if server.get("command") else "streamable_http")
        server.setdefault("tool_prefix", re.sub(r"[^A-Za-z0-9]+", "_", server["id"]).strip("_"))
        return server

    def validate(self, server: dict[str, Any]) -> dict[str, Any]:
        server = self._normalize(server)
        if server["transport"] not in TRANSPORTS:
            raise ValueError(f"transport must be one of {sorted(TRANSPORTS)}.")
        if server["transport"] == "streamable_http" and not str(server.get("url", "")).startswith(("http://", "https://")):
            raise ValueError("A streamable_http server needs an http(s):// url.")
        if server["transport"] == "stdio" and not str(server.get("command", "")).strip():
            raise ValueError("A stdio server needs a command.")
        if not re.fullmatch(r"[A-Za-z0-9_]*", str(server.get("tool_prefix", ""))):
            raise ValueError("tool_prefix may only contain letters, digits and underscores.")
        for key in ("headers", "env"):
            if key in server and not isinstance(server[key], dict):
                raise ValueError(f"{key} must be an object of strings.")
        if "args" in server and not isinstance(server["args"], list):
            raise ValueError("args must be a list of strings.")
        return server

    def get(self, server_id: str) -> dict[str, Any]:
        for server in self.load():
            if server["id"] == server_id:
                return server
        raise KeyError(f"No MCP server '{server_id}'.")

    def add(self, server: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            servers = self.load()
            server = self.validate(server)
            if any(item["id"] == server["id"] for item in servers):
                raise ValueError(f"An MCP server with id '{server['id']}' already exists.")
            servers.append(server)
            self._write(servers)
            return server

    def update(self, server_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            servers = self.load()
            for index, item in enumerate(servers):
                if item["id"] == server_id:
                    merged = self.validate({**item, **changes, "id": server_id})
                    servers[index] = merged
                    self._write(servers)
                    return merged
            raise KeyError(f"No MCP server '{server_id}'.")

    def remove(self, server_id: str) -> dict[str, Any]:
        with self._lock:
            servers = self.load()
            for item in servers:
                if item["id"] == server_id:
                    servers.remove(item)
                    self._write(servers)
                    return item
            raise KeyError(f"No MCP server '{server_id}'.")


# --- one connection -------------------------------------------------------------------

class _Connection:
    """A long-lived MCP session owned by one asyncio task (opened and closed in that task)."""

    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.session = None
        self.tools: list[Any] = []
        self.server_info: dict[str, Any] = {}
        self.state = "connecting"
        self.error = ""
        self.connected_at = ""
        self._task: asyncio.Task | None = None
        self._ready: asyncio.Event | None = None
        self._closing: asyncio.Event | None = None

    async def open(self) -> None:
        self._ready = asyncio.Event()
        self._closing = asyncio.Event()
        self._task = asyncio.create_task(self._run(), name=f"mcp-{self.config['id']}")
        timeout = float(self.config.get("connect_timeout_seconds") or CONNECT_TIMEOUT)
        try:
            await asyncio.wait_for(self._ready.wait(), timeout)
        except asyncio.TimeoutError:
            self.state, self.error = "error", f"Timed out connecting after {timeout:.0f}s."
            await self.close()
        if self.state != "connected":
            raise ConnectionError(self.error or "MCP server did not connect.")

    async def _run(self) -> None:
        from mcp import ClientSession

        try:
            async with self._transport() as streams:
                read, write = streams[0], streams[1]
                async with ClientSession(read, write) as session:
                    init = await session.initialize()
                    self.server_info = {
                        "name": getattr(init.serverInfo, "name", ""),
                        "version": getattr(init.serverInfo, "version", ""),
                        "protocol": getattr(init, "protocolVersion", ""),
                    }
                    self.tools = list((await session.list_tools()).tools)
                    self.session = session
                    self.state, self.error, self.connected_at = "connected", "", _now()
                    self._ready.set()
                    await self._closing.wait()
        except BaseException as exc:  # noqa: BLE001 - recorded and surfaced as status
            if not isinstance(exc, asyncio.CancelledError):
                self.error = _describe(exc)
                self.state = "error"
                LOGGER.warning("MCP server '%s' failed: %s", self.config.get("id"), self.error)
        finally:
            self.session = None
            if self.state == "connected":
                self.state = "error"
                self.error = self.error or "Connection closed."
            if self._ready is not None:
                self._ready.set()

    def _transport(self):
        config = self.config
        if config["transport"] == "stdio":
            from mcp import StdioServerParameters
            from mcp.client.stdio import stdio_client

            env = {**os.environ, **{key: resolve_secret(value) for key, value in (config.get("env") or {}).items()}}
            params = StdioServerParameters(
                command=config["command"], args=[str(arg) for arg in config.get("args") or []],
                env=env, cwd=config.get("cwd") or None,
            )
            return stdio_client(params)
        headers = {key: resolve_secret(value) for key, value in (config.get("headers") or {}).items()}
        return _http_transport(config["url"], headers, float(config.get("timeout_seconds") or DEFAULT_TIMEOUT))

    async def call(self, name: str, arguments: dict[str, Any], timeout: float):
        if self.session is None:
            raise ConnectionError(self.error or "Not connected.")
        from datetime import timedelta

        return await asyncio.wait_for(
            self.session.call_tool(name, arguments, read_timeout_seconds=timedelta(seconds=timeout)), timeout + 5
        )

    async def close(self) -> None:
        if self._closing is not None:
            self._closing.set()
        if self._task is not None and not self._task.done():
            try:
                await asyncio.wait_for(asyncio.shield(self._task), 5)
            except (asyncio.TimeoutError, Exception):
                self._task.cancel()
        self.state = "disabled" if not self.config.get("enabled", True) else self.state


@asynccontextmanager
async def _http_transport(url: str, headers: dict[str, str], timeout: float):
    """Streamable-HTTP streams for one session (current SDK API, older one as a fallback)."""
    import httpx

    try:
        from mcp.client.streamable_http import streamable_http_client
    except ImportError:  # mcp < 1.24
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(url, headers=headers or None, timeout=timeout) as streams:
            yield streams
        return
    client_timeout = httpx.Timeout(timeout, read=max(timeout, 300.0))
    async with httpx.AsyncClient(headers=headers, timeout=client_timeout, follow_redirects=True) as client:
        async with streamable_http_client(url, http_client=client) as streams:
            yield streams


def _describe(exc: BaseException) -> str:
    """Readable text for SDK errors, which often arrive wrapped in ExceptionGroups."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


def _content_result(result) -> Any:
    """Turn an MCP CallToolResult into plain data: JSON when the text is JSON."""
    structured = getattr(result, "structuredContent", None)
    texts = [item.text for item in getattr(result, "content", []) or [] if getattr(item, "type", "") == "text"]
    other = [item.model_dump() for item in getattr(result, "content", []) or [] if getattr(item, "type", "") != "text"]
    if len(texts) == 1 and not other:
        try:
            return json.loads(texts[0])
        except ValueError:
            return texts[0]
    if texts or other:
        return {"text": "\n".join(texts), "content": other} if other else "\n".join(texts)
    if structured is not None:
        return structured.get("result", structured) if isinstance(structured, dict) else structured
    return None


# --- the hub --------------------------------------------------------------------------

class McpHub:
    """All MCP connections, on one background event loop."""

    def __init__(self, store: McpConfigStore | None = None):
        self.store = store or McpConfigStore()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self.connections: dict[str, _Connection] = {}
        self._functions: dict[tuple, Callable] = {}
        self.listeners: list[Callable[[], None]] = []

    # loop plumbing
    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None or not self._thread or not self._thread.is_alive():
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-hub", daemon=True)
                self._thread.start()
            return self._loop

    def _run(self, coro, timeout: float):
        future = asyncio.run_coroutine_threadsafe(coro, self._ensure_loop())
        try:
            return future.result(timeout)
        except BaseException:
            future.cancel()
            raise

    def _notify(self) -> None:
        for listener in list(self.listeners):
            try:
                listener()
            except Exception:
                LOGGER.exception("MCP tool listener failed.")

    # lifecycle
    def start(self, retries: int = 12, retry_seconds: float = 10.0) -> None:
        """Connect every enabled server in the background; never blocks Novous startup.

        Servers that are not up yet (for example an app Novous itself is starting) are
        retried every ``retry_seconds`` for a while; their tools join the catalog on success.
        """

        def connect_with_retries() -> None:
            self.refresh()
            for _attempt in range(retries):
                failed = [item["id"] for item in self.status() if item["enabled"] and item["state"] == "error"]
                if not failed:
                    return
                time.sleep(retry_seconds)
                for server_id in failed:
                    connection = self.connections.get(server_id)
                    if connection is None or connection.state == "error":
                        self.refresh(server_id)

        threading.Thread(target=connect_with_retries, name="mcp-hub-start", daemon=True).start()

    def refresh(self, server_id: str | None = None) -> list[dict[str, Any]]:
        """(Re)connect one or all servers from the current config and rediscover their tools."""
        servers = self.store.load()
        wanted = {server["id"]: server for server in servers if server_id in (None, server["id"])}
        if server_id is None:
            for stale in set(self.connections) - set(wanted):
                self._disconnect(stale)
        for server in wanted.values():
            self._disconnect(server["id"])
            if server.get("enabled", True):
                self._connect(server)
        self._notify()
        return self.status()

    def _connect(self, server: dict[str, Any]) -> _Connection:
        connection = _Connection(server)
        self.connections[server["id"]] = connection
        try:
            self._run(connection.open(), CONNECT_TIMEOUT + 10)
        except Exception as exc:  # noqa: BLE001
            if server.get("launch") and self._launch(server):
                connection = _Connection(server)
                self.connections[server["id"]] = connection
                try:
                    self._run(connection.open(), CONNECT_TIMEOUT + 10)
                except Exception as retry_exc:  # noqa: BLE001
                    connection.state, connection.error = "error", connection.error or _describe(retry_exc)
            else:
                connection.state, connection.error = "error", connection.error or _describe(exc)
        return connection

    def _launch(self, server: dict[str, Any]) -> bool:
        """Start a server's own app (generic ``launch`` command), then wait for ``health_url``."""
        launch = server.get("launch") or {}
        command = [str(launch.get("command", ""))] + [str(arg) for arg in launch.get("args") or []]
        if not command[0]:
            return False
        flags = 0
        if os.name == "nt":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            subprocess.Popen(command, cwd=launch.get("cwd") or None, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
                             close_fds=True)
        except OSError as exc:
            LOGGER.warning("Could not launch MCP server '%s': %s", server["id"], exc)
            return False
        health_url = server.get("health_url")
        if not health_url:
            time.sleep(3)
            return True
        import httpx

        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                if httpx.get(health_url, timeout=2).status_code < 500:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        return False

    def _disconnect(self, server_id: str) -> None:
        connection = self.connections.pop(server_id, None)
        if connection is not None:
            try:
                self._run(connection.close(), 10)
            except Exception:  # noqa: BLE001
                pass

    def shutdown(self) -> None:
        for server_id in list(self.connections):
            self._disconnect(server_id)
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._loop.stop)

    # queries
    def status(self) -> list[dict[str, Any]]:
        statuses = []
        for server in self.store.load():
            connection = self.connections.get(server["id"])
            if not server.get("enabled", True):
                state, error, tools, info, since = "disabled", "", 0, {}, ""
            elif connection is None:
                state, error, tools, info, since = "connecting", "", 0, {}, ""
            else:
                state, error = connection.state, connection.error
                tools, info, since = len(connection.tools), connection.server_info, connection.connected_at
            statuses.append({
                "id": server["id"], "name": server.get("name", server["id"]), "enabled": server.get("enabled", True),
                "transport": server["transport"], "url": server.get("url", ""), "command": server.get("command", ""),
                "tool_prefix": server.get("tool_prefix", ""), "state": state, "error": error, "tools": tools,
                "server_info": info, "connected_at": since,
            })
        return statuses

    def tools(self, server_id: str | None = None) -> list[dict[str, Any]]:
        listed = []
        for sid, connection in list(self.connections.items()):
            if server_id not in (None, sid) or connection.state != "connected":
                continue
            prefix = connection.config.get("tool_prefix", "")
            for tool in connection.tools:
                listed.append({
                    "server": sid,
                    "name": tool.name,
                    "catalog_name": f"{prefix}_{tool.name}" if prefix else tool.name,
                    "description": tool.description or "",
                    "input_schema": copy.deepcopy(tool.inputSchema or {"type": "object", "properties": {}}),
                })
        return listed

    # calls
    def call_tool(self, server_id: str, tool: str, arguments: dict[str, Any] | None = None,
                  timeout: float | None = None) -> dict[str, Any]:
        """Call one tool; always returns the envelope ``{ok, server, tool, result, error, duration_ms}``."""
        started = time.perf_counter()
        arguments = dict(arguments or {})

        def envelope(ok: bool, result: Any = None, error: str = "") -> dict[str, Any]:
            return {"ok": ok, "server": server_id, "tool": tool, "result": result, "error": error,
                    "duration_ms": int((time.perf_counter() - started) * 1000)}

        connection = self.connections.get(server_id)
        if connection is None:
            try:
                config = self.store.get(server_id)
            except KeyError as exc:
                return envelope(False, error=str(exc.args[0]) if exc.args else str(exc))
            if not config.get("enabled", True):
                return envelope(False, error=f"MCP server '{server_id}' is disabled.")
            connection = self._connect(config)
        limit = float(timeout or connection.config.get("timeout_seconds") or DEFAULT_TIMEOUT)
        for attempt in range(2):
            if connection.state != "connected":
                connection = self._connect(connection.config)
                if connection.state != "connected":
                    return envelope(False, error=f"MCP server '{server_id}' is not connected: {connection.error}")
            try:
                result = self._run(connection.call(tool, arguments, limit), limit + 10)
            except Exception as exc:  # noqa: BLE001 - one reconnect, then report
                if attempt == 0:
                    connection.state = "error"
                    connection.error = _describe(exc)
                    continue
                return envelope(False, error=_describe(exc))
            data = _content_result(result)
            if getattr(result, "isError", False):
                return envelope(False, result=data, error=data if isinstance(data, str) else json.dumps(data))
            return envelope(True, result=data)
        return envelope(False, error="MCP call failed.")

    # tool functions for the ToolCatalog
    def tool_function(self, info: dict[str, Any]) -> Callable:
        """A stable Python callable for one discovered tool (same object while its schema is unchanged)."""
        schema = info["input_schema"] or {}
        key = (info["server"], info["name"], info["catalog_name"], json.dumps(schema, sort_keys=True), info["description"])
        with self._lock:
            if key not in self._functions:
                self._functions[key] = make_tool_function(self, info)
            return self._functions[key]


def _coerce(value: Any, spec: dict[str, Any]) -> Any:
    """Models send strings; give the server the type its schema asks for."""
    if not isinstance(value, str):
        return value
    kind = spec.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), None)
    text = value.strip()
    try:
        if kind == "integer":
            return int(float(text))
        if kind == "number":
            return float(text)
        if kind == "boolean":
            return text.lower() in {"true", "1", "yes", "y", "on"}
        if kind in {"object", "array"}:
            return json.loads(text)
    except ValueError:
        return value
    return value


def make_tool_function(hub: McpHub, info: dict[str, Any]) -> Callable:
    schema = info["input_schema"] or {}
    properties: dict[str, dict] = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    names = {_identifier(name): name for name in properties}
    ordered = sorted(names.items(), key=lambda item: item[1] not in required)
    parameters = []
    for python_name, original in ordered:
        spec = properties[original]
        default = inspect.Parameter.empty if original in required else spec.get("default", None)
        parameters.append(inspect.Parameter(python_name, inspect.Parameter.POSITIONAL_OR_KEYWORD, default=default))

    server_id, tool_name = info["server"], info["name"]

    def mcp_tool(**kwargs):
        arguments = {}
        for python_name, value in kwargs.items():
            original = names.get(python_name, python_name)
            if value is None and original not in required:
                continue
            arguments[original] = _coerce(value, properties.get(original, {}))
        result = hub.call_tool(server_id, tool_name, arguments)
        if not result["ok"]:
            raise RuntimeError(f"MCP {server_id}/{tool_name}: {result['error']}")
        return json.dumps(result, ensure_ascii=False, indent=2, default=str)

    mcp_tool.__name__ = info["catalog_name"]
    mcp_tool.__qualname__ = info["catalog_name"]
    description = (info["description"] or f"MCP tool {tool_name} from {server_id}.").strip()
    mcp_tool.__doc__ = " ".join(description.split())
    mcp_tool.__signature__ = inspect.Signature(parameters)
    mcp_tool.input_schema = schema
    mcp_tool.mcp_server = server_id
    mcp_tool.mcp_tool = tool_name
    # Only real descriptions; empty ones fall back to Novous's shared parameter wording.
    mcp_tool.parameter_descriptions = {
        python_name: str(properties[original].get("description") or "")
        for python_name, original in names.items()
    }
    mcp_tool.parameter_types = {
        python_name: properties[original].get("type", "string") for python_name, original in names.items()
    }
    return mcp_tool


mcp_hub = McpHub()
