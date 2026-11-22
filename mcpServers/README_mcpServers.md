# mcpServers: Novous's MCP client

Novous connects to independent applications through the
[Model Context Protocol](https://modelcontextprotocol.io). Each application runs its own MCP
server. This component discovers that server's tools and registers them in the ToolCatalog.
From then on, agents use them like any built-in tool.

## Files

| File | Purpose |
|---|---|
| `interface_mcpServers.py` | The doorway: `/api/mcp/*` routes, `catalog_tools()` for the ToolCatalog, and `start()`. |
| `logic_mcpServers.py` | `McpConfigStore` (the server list) and `McpHub` (connections, discovery, calls). |
| `schemas_mcpServers.py` | The config, status, tool and call-result shapes. |
| `mcp_servers.json` | Your server list. It is gitignored because it holds local URLs and secret references. On first run it is copied from `mcp_servers.example.json`. |

## Adding a server

Add the server from the **MCP Servers** tab, or add an entry to `mcp_servers.json`:

```json
{"id": "rag-memory", "name": "RAG-Memory", "enabled": true,
 "transport": "streamable_http", "url": "http://127.0.0.1:8765/mcp",
 "tool_prefix": "ragmem", "timeout_seconds": 180}
```

The two transport types use different fields:

- **`streamable_http`** uses `url`. It can also take `headers`. A header value can be a literal, `env:NAME`, or `keyring:service:name`, which reads Windows Credential Manager.
- **`stdio`** uses `command`, `args`, `env` and `cwd`.

Two more fields are optional:

- **`launch` (`{command, args, cwd}`) and `health_url`:** if the server isn't reachable, Novous starts it detached and waits for it.
- **`tool_prefix`:** agents see `<tool_prefix>_<tool>`, for example `ragmem_search_knowledge`. The provider is `mcp:<id>`.

None of this is specific to RAG-Memory. A new MCP-enabled application needs only a new entry, with no change to the agent runtime.

## How a call works

1. **Connecting.** At startup, `start()` connects every enabled server in the background. A server that is down never blocks Novous; its status shows the error.
2. **Wrapping tools.** Each tool's input schema becomes a Python signature. That keeps `Agent.act`'s argument checks working.
3. **Converting arguments.** Models send string arguments. The wrapper converts them to the types the schema declares, such as integers and booleans.
4. **The result.** Every call returns one envelope, whatever the server:
   `{"ok", "server", "tool", "result", "error", "duration_ms"}`.
   `result` is the parsed JSON when the server returned JSON text.
5. **Failures.** A failed call raises, so it shows up in the agent's tool statistics. A dropped connection is reconnected once before the call is reported as failed.

## Routes

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/mcp/servers` | Status of every server: state, error, tool count, server info. |
| POST | `/api/mcp/servers` | Add a server. |
| GET, PUT, DELETE | `/api/mcp/servers/{id}` | Read, edit or remove a server. |
| POST | `/api/mcp/servers/{id}/enable`, `/disable`, `/refresh` | Change one server's state, or reconnect it. |
| POST | `/api/mcp/refresh` | Reconnect all servers. |
| GET | `/api/mcp/tools?server_id=` | Discovered tools, with their catalog names and schemas. |
| POST | `/api/mcp/servers/{id}/tools/{tool}/call` | Test call. The body is `{"arguments": {...}}`; it returns the envelope. |
