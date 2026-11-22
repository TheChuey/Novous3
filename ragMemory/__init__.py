"""Novous's doorway to the standalone RAG-Memory application (default ``C:\\Rag-memory``).

The engine, knowledge data, MCP server and manager window live in that application;
this package only forwards Novous's calls to its daemon (see ``interface_ragMemory``).
"""

from ragMemory.interface_ragMemory import (
    add_source,
    add_text,
    configure,
    connection_info,
    ensure_running,
    list_documents,
    list_knowledge_sources,
    read_document,
    resolve_target,
    router,
    scan_status,
    search_knowledge,
    selected_source_id,
    start_document_scanner,
    start_scan,
)

__all__ = [
    "add_source",
    "add_text",
    "configure",
    "connection_info",
    "ensure_running",
    "list_documents",
    "list_knowledge_sources",
    "read_document",
    "resolve_target",
    "router",
    "scan_status",
    "search_knowledge",
    "selected_source_id",
    "start_document_scanner",
    "start_scan",
]
