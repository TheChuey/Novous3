"""An in-memory stand-in for the RAG-Memory daemon's REST API, for Novous's tests.

``interface_ragMemory.configure(url=..., transport=fake.transport)`` points Novous's RAG
doorway at it, so tests exercise the real HTTP client code (error mapping, return shapes)
without a daemon, Ollama or any user data. ``tests/conftest.py`` installs one for every test.
"""

from __future__ import annotations

import json
import uuid
from typing import Any
from urllib.parse import unquote

import httpx

URL = "http://rag.test"
CURRENT: "FakeRagDaemon | None" = None


class FakeRagDaemon:
    def __init__(self) -> None:
        self.bases: list[dict[str, Any]] = []
        self.selected: str | None = None
        self.documents: dict[str, list[dict[str, Any]]] = {}
        self.chunks: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self.search_result: dict[str, Any] = {"knowledge_base_id": "", "knowledge_base": "", "results": []}
        self.search_error: Exception | None = None
        self.scan_job: dict[str, Any] = {"status": "idle"}
        self.calls: list[tuple[str, str, dict, Any]] = []
        self.opened: list[str] = []
        self.owners: list[dict[str, Any]] = []
        self.running = True  # False after /api/rag/shutdown: every request is refused
        self.pid = 4242  # a restarted daemon is a new process: give it a new pid
        self.transport = httpx.MockTransport(self.handle)

    # --- convenience ------------------------------------------------------------------
    def add_base(self, name: str, path: str, base_id: str | None = None, active: bool = True) -> dict[str, Any]:
        base = {"id": base_id or uuid.uuid4().hex, "name": name, "path": path, "active": active,
                "legacy_index": False, "exists": True, "cloud_provider": None, "warnings": [],
                "documents": 0, "chunks": 0}
        self.bases.append(base)
        self.selected = self.selected or base["id"]
        return base

    @property
    def search_calls(self) -> list[dict[str, Any]]:
        return [body for method, path, _params, body in self.calls if path == "/api/rag/search"]

    # --- HTTP -------------------------------------------------------------------------
    @staticmethod
    def _error(status: int, exc: Exception) -> httpx.Response:
        return httpx.Response(status, json={"detail": str(exc)}, headers={"X-Rag-Error": type(exc).__name__})

    def _base(self, base_id: str | None) -> dict[str, Any] | None:
        key = base_id or self.selected
        return next((base for base in self.bases if base["id"] == key), None)

    def _view(self, base: dict[str, Any]) -> dict[str, Any]:
        documents = self.documents.get(base["id"], [])
        return {**base, "selected": base["id"] == self.selected, "documents": len(documents),
                "chunks": sum(item.get("chunks", 0) for item in documents)}

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        params = dict(request.url.params)
        body = json.loads(request.content) if request.content else None
        if not self.running:
            raise httpx.ConnectError("connection refused (fake daemon stopped)", request=request)
        self.calls.append((request.method, path, params, body))
        method = request.method

        if path == "/health":
            return httpx.Response(200, json={"status": "ok", "name": "fake", "version": "test", "pid": self.pid,
                                             "instance_id": "fake-instance", "home": "fake-home",
                                             "owners": self.owners})
        if path == "/api/rag/shutdown":
            self.running = False
            return httpx.Response(200, json={"stopping": True, "pid": self.pid})
        if path == "/api/rag/owner" and method == "POST":
            self.owners = [owner for owner in self.owners if owner["pid"] != body["pid"]] + [body]
            return httpx.Response(200, json={"owners": self.owners, "grace_seconds": body.get("grace_seconds")})
        if path == "/api/rag/bases" and method == "GET":
            return httpx.Response(200, json={"bases": [self._view(base) for base in self.bases]})
        if path == "/api/rag/bases" and method == "POST":
            if not str(body.get("name", "")).strip():
                return self._error(400, ValueError("A knowledge-source name is required."))
            base = self.add_base(body["name"], body["path"])
            self.selected = base["id"]
            return httpx.Response(200, json=self._view(base))
        if path == "/api/rag/selected":
            if not self.selected:
                return self._error(404, ValueError("No knowledge source exists. Add a named source first."))
            return httpx.Response(200, json={"base_id": self.selected})
        if path.startswith("/api/rag/bases/"):
            parts = path.split("/")
            base = self._base(parts[4])
            if base is None:
                return self._error(404, ValueError(f"Unknown knowledge base: {parts[4]}"))
            action = parts[5] if len(parts) > 5 else ""
            if method == "PUT" and not action:
                base["name"] = body["name"]
                return httpx.Response(200, json=self._view(base))
            if method == "DELETE":
                self.bases.remove(base)
                if self.selected == base["id"]:
                    self.selected = self.bases[0]["id"] if self.bases else None
                return httpx.Response(200, json={**base, "deleted": True, "folder_deleted": False})
            if action == "open-folder":
                self.opened.append(base["path"])
                return httpx.Response(200, json={"opened": True, "path": base["path"]})
            if action == "select":
                self.selected = base["id"]
                return httpx.Response(200, json=self._view(base))
        if path == "/api/rag/search":
            if self.search_error is not None:
                status = 400 if isinstance(self.search_error, ValueError) else 502
                return self._error(status, self.search_error)
            if not 1 <= int(body.get("top_k", 5)) <= 20:
                return self._error(400, ValueError("top_k must be between 1 and 20."))
            return httpx.Response(200, json=self.search_result)
        if path == "/api/rag/documents/list":
            base = self._base(params.get("base_id"))
            if base is None:
                return self._error(404, ValueError(f"Unknown knowledge base: {params.get('base_id')}"))
            return httpx.Response(200, json={"documents": self.documents.get(base["id"], [])})
        if path == "/api/rag/documents/read":
            base = self._base(params.get("base_id"))
            key = (base["id"] if base else "", params.get("path", ""))
            if key not in self.chunks:
                return self._error(404, FileNotFoundError(f"Knowledge-base document is not indexed: {key[1]}"))
            return httpx.Response(200, json={"path": key[1], "chunks": len(self.chunks[key]),
                                             "chunks_data": self.chunks[key]})
        if path == "/api/rag/documents" and method == "POST":
            return httpx.Response(200, json={"path": f"manual:{body['title']}", "status": "indexed", "chunks": 1})
        if path == "/api/rag/scan":
            return httpx.Response(200, json=self.scan_job)
        if path == "/api/rag/reindex":
            self.scan_job = {"status": "queued", "base_id": params.get("base_id") or self.selected}
            return httpx.Response(200, json=self.scan_job)
        return httpx.Response(404, json={"detail": f"Fake RAG daemon has no route {method} {path}"})


def install() -> FakeRagDaemon:
    """Point Novous's RAG doorway at a fresh fake daemon (and remember it as CURRENT)."""
    global CURRENT
    from ragMemory import interface_ragMemory

    CURRENT = FakeRagDaemon()
    interface_ragMemory.configure(url=URL, transport=CURRENT.transport)
    _reset_lifecycle(interface_ragMemory)
    return CURRENT


def uninstall() -> None:
    global CURRENT
    from ragMemory import interface_ragMemory

    interface_ragMemory.configure(None)
    _reset_lifecycle(interface_ragMemory)
    CURRENT = None


def _reset_lifecycle(module) -> None:
    module._user_stopped = False
    module._stopping_pids.clear()
    module._learned_instance.clear()
