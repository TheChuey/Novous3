"""Shapes used by the MCP client component (documentation only, like the other schemas_* modules)."""

from typing import Any, Literal, TypedDict


class McpLaunch(TypedDict, total=False):
    """Optional: how to start a server that runs as its own app when it is not reachable."""

    command: str
    args: list[str]
    cwd: str


class McpServerConfig(TypedDict, total=False):
    id: str
    name: str
    enabled: bool
    transport: Literal["streamable_http", "stdio"]
    url: str  # streamable_http
    headers: dict[str, str]  # values may be "env:NAME" or "keyring:service:name"
    command: str  # stdio
    args: list[str]
    env: dict[str, str]
    cwd: str
    tool_prefix: str
    timeout_seconds: float
    launch: McpLaunch
    health_url: str


class McpToolInfo(TypedDict):
    server: str
    name: str  # the server's own tool name
    catalog_name: str  # the name agents use (prefix_name)
    description: str
    input_schema: dict[str, Any]


class McpServerStatus(TypedDict, total=False):
    id: str
    name: str
    enabled: bool
    transport: str
    state: Literal["disabled", "connecting", "connected", "error"]
    error: str
    tools: int
    server_info: dict[str, Any]
    connected_at: str


class McpCallResult(TypedDict):
    """The envelope every MCP tool call returns, whatever the server."""

    ok: bool
    server: str
    tool: str
    result: Any  # parsed JSON when the server returned JSON text, else text / structured content
    error: str
    duration_ms: int
