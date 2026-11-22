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
New RAG-Memory routes pass through too; for example, `GET /api/rag/coverage?base_id=`
gives the folder report behind the Knowledge tab's folder tree.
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

## Stopping with Novous

Novous registers itself as the daemon's **owner** (`POST /api/rag/owner`) and checks the
registration every 10 seconds.

- **When Novous stops,** whether through Ctrl+C, closing the terminal or a crash,
  RAG-Memory stops itself about **20 seconds** later.
- **An auto-reload** (`reload=True`) re-registers within that time, so RAG keeps running.
- **A scan in progress** pauses between files and resumes on the next start.
- **To keep RAG-Memory running after Novous exits,** set `NOVOUS_RAG_STOP_WITH_NOVOUS=0`.

## Knowledge tab buttons

| Button | Route | What it does |
|---|---|---|
| **Start RAG** | `POST /api/rag/service/start` | Starts RAG-Memory, or reconnects to it. |
| **Stop RAG** | `POST /api/rag/service/stop` | Stops RAG-Memory. Novous then leaves it off, without auto-starting, until Start RAG. |
| **Open RAG Manager** | `POST /api/rag/manager/open` | Opens the RAG-Memory Manager window. |

All three only work from a browser on the same computer. Under the heading, the tab shows
which implementation Novous uses and whether it stops with Novous.

## MCP

Novous's general MCP client (`mcpServers/`) also connects to
`http://127.0.0.1:8765/mcp`. RAG-Memory's MCP tools then appear in the tool library as
`ragmem_*`. Existing agents keep the four knowledge tools (`get_knowledge_catalog`,
`search_knowledge_branch`, `list_knowledge_branch_documents`,
`read_knowledge_branch_document`), which go through this layer.
