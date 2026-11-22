# ragMemory: Novous's doorway to RAG-Memory

The RAG engine, its knowledge data, its MCP server and its desktop manager now live in
the standalone **RAG-Memory** application, by default at `C:\Rag-memory`. Read its own
`README.md` for the engine, storage, the manager window and remote access.

This folder keeps only Novous's compatibility layer:

| File | Purpose |
|---|---|
| `interface_ragMemory.py` | Same functions, signatures, return shapes and exception types as before. |
| `__init__.py` | Re-exports the interface. |

The interface functions are `list_knowledge_sources`, `selected_source_id`,
`search_knowledge`, `list_documents`, `read_document`, `add_text`, `add_source`,
`start_scan` and `scan_status`. They now go over REST to the RAG-Memory daemon. The
`/api/rag/*` routes are proxied to the same daemon, so the Knowledge tab works unchanged.
`GET /api/rag/connection` shows which implementation Novous is using.

## Which implementation Novous uses

The first match wins:

1. `configure(home=... | url=..., transport=...)`, used by tests and embedding apps.
2. `NOVOUS_RAG_URL` (plus `NOVOUS_RAG_TOKEN`): any daemon, never auto-started. Use this
   for a remote one.
3. `NOVOUS_RAG_IMPLEMENTATION=<id>`: an entry in the RAG-Memory Manager registry.
4. The registry's **active** implementation (`%APPDATA%\RagMemory\implementations.json`).
5. `C:\Rag-memory` on port 8765. Override it with `NOVOUS_RAG_HOME`.

## Startup

At startup, `server.py` calls `start_document_scanner()`. In the background, that:

1. connects to the daemon;
2. if the daemon isn't running and the target is local, starts it, detached. A
   cross-process launch lock and the daemon's own home lock mean it's never started twice.
3. checks the daemon's identity (`instance_id` or home), so Novous never uses a
   different knowledge base by mistake.

Set `NOVOUS_RAG_AUTOSTART=0` to never start the daemon from Novous. If RAG-Memory is
unreachable, the tools raise a clear `RuntimeError` and the routes return 503. Novous
itself keeps running.

## MCP

Novous's general MCP client (`mcpServers/`) also connects to
`http://127.0.0.1:8765/mcp`. RAG-Memory's MCP tools then appear in the tool library as
`ragmem_*`. Existing agents keep the four knowledge tools (`get_knowledge_catalog`,
`search_knowledge_branch`, `list_knowledge_branch_documents`,
`read_knowledge_branch_document`), which go through this layer.
