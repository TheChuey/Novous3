"""RAG doorway: Novous's compatibility layer for the standalone RAG-Memory application.

The RAG engine, its knowledge data, its MCP server and its desktop manager live in their
own application (by default ``C:\\Rag-memory``), which runs as a background daemon. This
module keeps the functions and routes Novous has always used, with the same signatures,
return shapes and exception types, and forwards them to that daemon over REST:

* Python functions for tools and orchestration: ``list_knowledge_sources``,
  ``selected_source_id``, ``search_knowledge``, ``list_documents``, ``read_document``,
  ``add_text``, ``add_source``, ``start_scan``, ``scan_status``.
* ``router``: ``/api/rag/*`` proxied to the daemon, so the Knowledge tab works unchanged,
  plus ``GET /api/rag/connection`` (which implementation Novous is using, and its health).
* ``start_document_scanner``: called at Novous startup; connects to the daemon in the
  background and starts it (detached, once) when it is not running.

Which implementation is used (first match wins):

1. ``configure(...)`` (tests and embedding applications);
2. ``NOVOUS_RAG_URL`` (+ ``NOVOUS_RAG_TOKEN``): any daemon, never auto-started;
3. ``NOVOUS_RAG_IMPLEMENTATION``: an id from the RAG-Memory Manager registry;
4. the registry's active implementation (``%APPDATA%\\RagMemory\\implementations.json``);
5. ``C:\\Rag-memory`` on port 8765.

Set ``NOVOUS_RAG_AUTOSTART=0`` to never start a daemon from Novous.

Lifetime: Novous registers itself as the local daemon's owner, so RAG-Memory stops about
20 seconds after Novous stops (an auto-reload comes back sooner and keeps it running).
Set ``NOVOUS_RAG_STOP_WITH_NOVOUS=0`` to leave RAG-Memory running after Novous exits.
``stop_service`` / ``start_service`` (the Knowledge tab's Stop RAG / Start RAG buttons)
stop it on demand; after a stop Novous does not auto-start it again until Start.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

LOGGER = logging.getLogger(__name__)

DEFAULT_HOME = Path(os.environ.get("NOVOUS_RAG_HOME") or r"C:\Rag-memory")
DEFAULT_PORT = 8765
REGISTRY_ENV = "RAG_MEMORY_REGISTRY"
KEYRING_SERVICE = "RagMemory"
LONG_TIMEOUT = 180.0  # Searches and text additions wait on Ollama embeddings.
SHORT_TIMEOUT = 30.0
_EXCEPTIONS: dict[str, type[Exception]] = {
    "ValueError": ValueError,
    "FileNotFoundError": FileNotFoundError,
    "RuntimeError": RuntimeError,
    "KeyError": ValueError,
    "PermissionError": PermissionError,
    "TypeError": ValueError,
}

router = APIRouter()


@dataclass(frozen=True)
class RagTarget:
    """Where the RAG daemon is and how to reach (and, for local ones, start) it."""

    id: str
    name: str
    kind: str  # "local" (startable), "remote" or "url" (connect only)
    url: str
    folder: str = ""
    home: str = ""
    port: int = DEFAULT_PORT
    python: str = ""
    instance_id: str = ""
    token: str = ""
    source: str = "default"

    def public(self) -> dict[str, Any]:
        info = asdict(self)
        info["token"] = bool(self.token)
        return info


_lock = threading.RLock()
_override: RagTarget | None = None
_transport: httpx.BaseTransport | None = None
_client: httpx.Client | None = None
_client_key: tuple | None = None
_learned_instance: dict[str, str] = {}
_startup_thread: threading.Thread | None = None
_keeper_thread: threading.Thread | None = None
_user_stopped = False  # Stop RAG was clicked: no auto-start until Start RAG.
OWNER_GRACE_SECONDS = 20.0
KEEPER_INTERVAL_SECONDS = 10.0


# --- target resolution ---------------------------------------------------------------

def _registry_path() -> Path:
    override = os.environ.get(REGISTRY_ENV)
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "RagMemory" / "implementations.json"


def _read_registry() -> dict[str, Any]:
    try:
        data = json.loads(_registry_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _keyring_token(ref: str) -> str:
    if not ref:
        return ""
    try:
        import keyring

        return keyring.get_password(KEYRING_SERVICE, ref) or ""
    except Exception:
        return ""


def _manifest_port(folder: str | Path) -> int:
    try:
        manifest = json.loads((Path(folder) / "ragmemory.json").read_text(encoding="utf-8"))
        return int(manifest.get("default_port") or DEFAULT_PORT)
    except (OSError, ValueError, TypeError, AttributeError):
        return DEFAULT_PORT


def _target_from_entry(entry: dict[str, Any], source: str) -> RagTarget:
    kind = "remote" if entry.get("kind") == "remote" else "local"
    port = int(entry.get("port") or DEFAULT_PORT)
    url = str(entry.get("url", "")).rstrip("/") if kind == "remote" else f"http://127.0.0.1:{port}"
    folder = str(entry.get("path") or "")
    return RagTarget(
        id=str(entry.get("id") or ""),
        name=str(entry.get("name") or entry.get("id") or "RAG-Memory"),
        kind=kind,
        url=url,
        folder=folder,
        home=str(entry.get("home") or folder),
        port=port,
        python=str(entry.get("python") or ""),
        instance_id=str(entry.get("instance_id") or ""),
        token=_keyring_token(str(entry.get("token_ref") or "")) if kind == "remote" else "",
        source=source,
    )


def resolve_target() -> RagTarget:
    """The implementation Novous talks to right now (see the module docstring for the order)."""
    with _lock:
        if _override is not None:
            return _override
    url = os.environ.get("NOVOUS_RAG_URL", "").strip()
    if url:
        return RagTarget(id="env", name="NOVOUS_RAG_URL", kind="url", url=url.rstrip("/"),
                         token=os.environ.get("NOVOUS_RAG_TOKEN", ""), source="env")
    registry = _read_registry()
    entries = [item for item in registry.get("implementations", []) if isinstance(item, dict)]
    wanted = os.environ.get("NOVOUS_RAG_IMPLEMENTATION", "").strip()
    if wanted:
        for entry in entries:
            if entry.get("id") == wanted:
                return _target_from_entry(entry, "env:NOVOUS_RAG_IMPLEMENTATION")
        LOGGER.warning("NOVOUS_RAG_IMPLEMENTATION=%s is not in the RAG-Memory registry.", wanted)
    for entry in entries:
        if entry.get("id") == registry.get("active"):
            return _target_from_entry(entry, "registry")
    home = DEFAULT_HOME
    port = _manifest_port(home)
    return RagTarget(id="default", name=home.name, kind="local", url=f"http://127.0.0.1:{port}",
                     folder=str(home), home=str(home), port=port, source="default")


def configure(
    home: str | Path | None = None,
    url: str | None = None,
    transport: httpx.BaseTransport | None = None,
    token: str = "",
) -> dict[str, Any]:
    """Point the doorway at an implementation; with no arguments, go back to automatic resolution.

    ``home``: a local implementation folder (its manifest gives the port). ``url``: any
    daemon (connect only). ``transport``: an httpx transport, so tests can use a fake daemon.
    """
    global _override, _transport
    with _lock:
        if url:
            _override = RagTarget(id="configured", name="configured", kind="url", url=url.rstrip("/"),
                                  token=token, source="configure")
        elif home:
            home = Path(home)
            port = _manifest_port(home)
            _override = RagTarget(id="configured", name=home.name, kind="local", url=f"http://127.0.0.1:{port}",
                                  folder=str(home), home=str(home), port=port, token=token, source="configure")
        else:
            _override = None
        _transport = transport
        _reset_client()
    return resolve_target().public()


def _reset_client() -> None:
    global _client, _client_key
    if _client is not None:
        _client.close()
    _client = None
    _client_key = None


def _http(target: RagTarget) -> httpx.Client:
    global _client, _client_key
    key = (target.url, target.token, id(_transport))
    with _lock:
        if _client is None or _client_key != key:
            _reset_client()
            headers = {"Authorization": f"Bearer {target.token}"} if target.token else {}
            _client = httpx.Client(base_url=target.url, headers=headers, timeout=SHORT_TIMEOUT, transport=_transport)
            _client_key = key
        return _client


# --- health, identity and auto-start --------------------------------------------------

def _health(target: RagTarget, timeout: float = 2.0) -> dict[str, Any] | None:
    try:
        response = _http(target).get("/health", timeout=timeout)
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("status") == "ok" else None


def _identity_problem(target: RagTarget, health: dict[str, Any]) -> str:
    expected = target.instance_id or _learned_instance.get(target.url, "")
    if expected:
        if health.get("instance_id") != expected:
            return (f"{target.url} is serving a different knowledge base (instance {health.get('instance_id')}, "
                    f"home {health.get('home')}); expected instance {expected}.")
        return ""
    if target.kind == "local" and target.home:
        try:
            if Path(str(health.get("home", ""))).resolve() != Path(target.home).resolve():
                return f"{target.url} is serving {health.get('home')}, not {target.home}."
        except OSError:
            return ""
    return ""


def _autostart_allowed(target: RagTarget) -> bool:
    return target.kind == "local" and os.environ.get("NOVOUS_RAG_AUTOSTART", "1") != "0" and _transport is None


class _LaunchLock:
    """Cross-process lock so concurrent Novous workers never launch the daemon twice."""

    def __init__(self, target: RagTarget):
        self.path = _registry_path().parent / f"launch-{target.id or 'default'}.lock"
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(self.path, "a+")
        deadline = time.monotonic() + 60
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() > deadline:
                    raise RuntimeError(f"Timed out waiting for the RAG launch lock {self.path}.")
                time.sleep(0.25)

    def __exit__(self, *_exc):
        try:
            if os.name == "nt":
                import msvcrt

                self.handle.seek(0)
                try:
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
        finally:
            self.handle.close()


def _spawn(target: RagTarget) -> int:
    folder = Path(target.folder or target.home)
    try:
        manifest = json.loads((folder / "ragmemory.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"{folder} is not a RAG-Memory implementation (no valid ragmemory.json).") from exc
    module = str(manifest.get("launch_module") or "rag_memory.launcher")
    python = target.python or sys.executable
    if Path(python).name.lower() == "pythonw.exe":
        python = str(Path(python).with_name("python.exe"))
    command = [python, "-m", module, "serve", "--home", target.home or str(folder), "--port", str(target.port)]
    log_dir = Path(target.home or folder) / "data" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    env = {key: value for key, value in os.environ.items() if key not in {"RAG_HOME", "PYTHONPATH"}}
    env["PYTHONUNBUFFERED"] = "1"
    with open(log_dir / "daemon.log", "ab") as log:
        log.write(f"\n=== launched by Novous: {' '.join(command)}\n".encode("utf-8"))
        log.flush()
        kwargs: dict[str, Any] = {"cwd": str(folder), "stdin": subprocess.DEVNULL, "stdout": log,
                                  "stderr": subprocess.STDOUT, "close_fds": True, "env": env}
        if os.name == "nt":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            try:
                process = subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
            except OSError:
                process = subprocess.Popen(command, creationflags=flags, **kwargs)
        else:
            process = subprocess.Popen(command, start_new_session=True, **kwargs)
    return process.pid


def _stops_with_novous(target: RagTarget) -> bool:
    return target.kind == "local" and os.environ.get("NOVOUS_RAG_STOP_WITH_NOVOUS", "1") != "0"


def _register_owner(target: RagTarget, health: dict[str, Any] | None) -> bool:
    """Ask the local daemon to stop after this Novous process exits (no-op when already registered)."""
    if not health or not _stops_with_novous(target):
        return False
    if any(int(owner.get("pid", 0)) == os.getpid() for owner in health.get("owners") or []):
        return True
    try:
        response = _http(target).post("/api/rag/owner", timeout=5, json={
            "pid": os.getpid(), "name": "Novous", "grace_seconds": OWNER_GRACE_SECONDS,
        })
    except httpx.HTTPError as exc:
        LOGGER.debug("Could not register Novous as the RAG-Memory owner: %s", exc)
        return False
    return response.status_code == 200


def _keep_ownership() -> None:
    """Background: stay registered as owner (also after RAG-Memory was restarted elsewhere)."""
    global _user_stopped
    while True:
        time.sleep(KEEPER_INTERVAL_SECONDS)
        try:
            target = resolve_target()
            health = _health(target)
            if health and not _identity_problem(target, health):
                _user_stopped = False  # Someone started it again (e.g. from the manager).
                _register_owner(target, health)
        except Exception as exc:  # The keeper must never die.
            LOGGER.debug("RAG-Memory ownership check failed: %s", exc)


def ensure_running(timeout: float = 60.0) -> dict[str, Any]:
    """Connect to the target daemon, starting it (detached, at most once) when it is local and down.

    Returns its ``/health``; raises ``RuntimeError`` with a clear reason otherwise.
    """
    target = resolve_target()
    health = _health(target)
    if health:
        problem = _identity_problem(target, health)
        if problem:
            raise RuntimeError(problem)
        _learned_instance.setdefault(target.url, str(health.get("instance_id", "")))
        _register_owner(target, health)
        return health
    if _user_stopped:
        raise RuntimeError("RAG-Memory was stopped from Novous. Click Start RAG on the Knowledge tab to start it.")
    if not _autostart_allowed(target):
        raise RuntimeError(f"RAG-Memory is not reachable at {target.url} ({target.name}).")
    with _LaunchLock(target):
        health = _health(target)  # Another worker may have started it meanwhile.
        if not health:
            pid = _spawn(target)
            LOGGER.info("Started RAG-Memory '%s' (pid %s) for %s on port %s.", target.name, pid, target.home, target.port)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline and not health:
                time.sleep(0.5)
                health = _health(target)
    if not health:
        log = Path(target.home or target.folder) / "data" / "logs" / "daemon.log"
        raise RuntimeError(f"RAG-Memory did not start at {target.url}; see {log}.")
    problem = _identity_problem(target, health)
    if problem:
        raise RuntimeError(problem)
    _learned_instance.setdefault(target.url, str(health.get("instance_id", "")))
    _register_owner(target, health)
    return health


def stop_service() -> dict[str, Any]:
    """Stop the local RAG-Memory daemon (scans pause and resume on the next start).

    Novous then leaves it stopped, without auto-starting, until ``start_service``.
    """
    global _user_stopped
    target = resolve_target()
    if target.kind != "local":
        raise PermissionError(f"{target.name} runs on another computer; stop it there.")
    health = _health(target)
    if not health:
        _user_stopped = True
        return {"stopping": False, "running": False}
    problem = _identity_problem(target, health)
    if problem:
        raise RuntimeError(problem)
    response = _http(target).post("/api/rag/shutdown", timeout=10)
    _raise_for(response)
    _user_stopped = True
    _stopping_pids.add(int(health.get("pid") or 0))
    return {"stopping": True, "running": True, "pid": health.get("pid")}


_stopping_pids: set[int] = set()


def start_service() -> dict[str, Any]:
    """Start (or reconnect to) RAG-Memory and resume normal auto-start behaviour."""
    global _user_stopped
    _user_stopped = False
    target = resolve_target()
    deadline = time.monotonic() + 30
    # A daemon that was just told to stop may still be pausing its scan: let it finish first.
    while time.monotonic() < deadline:
        health = _health(target)
        if not health or int(health.get("pid") or 0) not in _stopping_pids:
            break
        time.sleep(0.5)
    _stopping_pids.clear()
    return ensure_running()


def start_document_scanner() -> bool:
    """Novous startup hook: connect to (or start) the RAG daemon in the background.

    The daemon runs its own background scanner; Novous never blocks on this.
    """
    global _startup_thread

    def connect():
        try:
            health = ensure_running()
            LOGGER.info("RAG-Memory connected: %s %s (%s).", health.get("name"), health.get("version"), health.get("home"))
        except Exception as exc:  # Startup must never fail because RAG is unavailable.
            LOGGER.warning("RAG-Memory is unavailable: %s", exc)

    global _keeper_thread
    with _lock:
        if _keeper_thread is None or not _keeper_thread.is_alive():
            _keeper_thread = threading.Thread(target=_keep_ownership, name="rag-memory-owner", daemon=True)
            _keeper_thread.start()
        if _startup_thread and _startup_thread.is_alive():
            return False
        _startup_thread = threading.Thread(target=connect, name="rag-memory-connect", daemon=True)
        _startup_thread.start()
    return True


def open_manager() -> dict[str, Any]:
    """Open the RAG-Memory Manager window on this computer (what ``rag_manager.bat`` does).

    The manager belongs to the local RAG-Memory install: the active implementation's
    folder when it is local, otherwise ``DEFAULT_HOME``. Only the script named in that
    folder's ``ragmemory.json`` (``manager_script``, default ``rag_manager.pyw``) is run;
    no path comes from the caller. It starts detached, so closing Novous never closes it.
    """
    target = resolve_target()
    folder = Path(target.folder) if target.kind == "local" and target.folder else DEFAULT_HOME
    try:
        manifest = json.loads((folder / "ragmemory.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}
    script = (folder / str(manifest.get("manager_script") or "rag_manager.pyw")).resolve()
    if folder.resolve() not in script.parents or not script.is_file():
        raise FileNotFoundError(f"No RAG-Memory Manager found in {folder} (expected {script.name}).")
    python = Path((target.python if target.kind == "local" else "") or sys.executable)
    windowless = python.with_name("pythonw.exe")
    interpreter = str(windowless if os.name == "nt" and windowless.is_file() else python)
    env = {key: value for key, value in os.environ.items() if key not in {"RAG_HOME", "PYTHONPATH"}}
    kwargs: dict[str, Any] = {"cwd": str(folder), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                              "stderr": subprocess.DEVNULL, "close_fds": True, "env": env}
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            process = subprocess.Popen([interpreter, str(script)], creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **kwargs)
        except OSError:
            process = subprocess.Popen([interpreter, str(script)], creationflags=flags, **kwargs)
    else:
        process = subprocess.Popen([interpreter, str(script)], start_new_session=True, **kwargs)
    return {"opened": True, "pid": process.pid, "folder": str(folder), "script": script.name}


def connection_info() -> dict[str, Any]:
    target = resolve_target()
    health = _health(target)
    problem = _identity_problem(target, health) if health else ""
    return {
        "target": target.public(),
        "connected": bool(health) and not problem,
        "health": health,
        "problem": problem,
        "mcp_url": f"{target.url}/mcp",
        "stopped_by_user": _user_stopped,
        "stops_with_novous": _stops_with_novous(target),
        "can_control": target.kind == "local",
    }


# --- requests -------------------------------------------------------------------------

def _raise_for(response: httpx.Response) -> None:
    if response.status_code < 400:
        return
    try:
        detail = response.json().get("detail", response.text)
    except (ValueError, AttributeError):
        detail = response.text
    error_type = response.headers.get("X-Rag-Error", "")
    exc_type = _EXCEPTIONS.get(error_type)
    if exc_type is None:
        exc_type = ValueError if response.status_code in (400, 404, 422) else RuntimeError
    raise exc_type(str(detail))


def _request(method: str, path: str, *, timeout: float = SHORT_TIMEOUT, **kwargs) -> Any:
    target = resolve_target()
    try:
        response = _http(target).request(method, path, timeout=timeout, **kwargs)
    except httpx.TransportError:
        ensure_running()  # Starts a local daemon, or raises a clear RuntimeError.
        try:
            response = _http(resolve_target()).request(method, path, timeout=timeout, **kwargs)
        except httpx.TransportError as exc:
            raise RuntimeError(f"RAG-Memory is not reachable at {target.url}: {exc}") from exc
    _raise_for(response)
    return response.json() if response.content else None


def _params(**values) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value not in (None, "")}


# --- the functions Novous's tools and orchestration call ------------------------------

# A squad's own knowledge branch, set around its members' turns: searches and document reads
# that name no branch use it instead of the branch selected in the Knowledge tab.
_DEFAULT_BRANCH: ContextVar[str] = ContextVar("rag_default_branch", default="")


@contextmanager
def default_branch(source_id: str):
    """Within this block, a search or document read without a branch id uses ``source_id``
    (empty keeps the selected branch)."""
    token = _DEFAULT_BRANCH.set(str(source_id or ""))
    try:
        yield
    finally:
        _DEFAULT_BRANCH.reset(token)


def default_branch_id() -> str:
    """The branch set by ``default_branch`` for this run, or '' (then the selected branch applies)."""
    return _DEFAULT_BRANCH.get()


def list_knowledge_sources() -> list[dict[str, Any]]:
    """Every named source with its id, folder, status and indexed document/chunk counts."""
    return _request("GET", "/api/rag/bases")["bases"]


def selected_source_id() -> str:
    return str(_request("GET", "/api/rag/selected")["base_id"])


def search_knowledge(
    query: str, top_k: int = 5, document_path: str = "", source_id: str | None = None
) -> dict[str, Any]:
    """Semantic search in one source; ``document_path`` limits it to that (absolute) file."""
    return _request("POST", "/api/rag/search", timeout=LONG_TIMEOUT, json={
        "query": query, "top_k": top_k, "document_path": document_path or "",
        "base_id": source_id or _DEFAULT_BRANCH.get() or "",
    })


def list_documents(source_id: str | None = None) -> list[dict[str, Any]]:
    return _request("GET", "/api/rag/documents/list",
                    params=_params(base_id=source_id or _DEFAULT_BRANCH.get()))["documents"]


def read_document(path: str, source_id: str | None = None) -> dict[str, Any]:
    """Indexed metadata plus ``chunks_data`` (text and vectors) of one document."""
    return _request("GET", "/api/rag/documents/read", timeout=LONG_TIMEOUT,
                    params=_params(path=path, base_id=source_id or _DEFAULT_BRANCH.get(), include_embeddings="true"))


def add_text(title: str, text: str, source_id: str | None = None) -> dict[str, Any]:
    """Embed pasted text as the document ``manual:<title>``."""
    return _request("POST", "/api/rag/documents", timeout=LONG_TIMEOUT,
                    json={"title": title, "text": text, "base_id": source_id or ""})


def add_source(name: str, folder: str) -> dict[str, Any]:
    """Register a named source for an absolute folder path and select it."""
    return _request("POST", "/api/rag/bases", json={"name": name, "path": folder})


def start_scan(source_id: str | None = None, force: bool = False) -> dict[str, Any]:
    """Start a background index job for one source; poll ``scan_status``."""
    return _request("POST", "/api/rag/reindex", params=_params(base_id=source_id, force=str(bool(force)).lower()))


def scan_status() -> dict[str, Any]:
    return _request("GET", "/api/rag/scan")


# --- routes: /api/rag/* proxied to the daemon -----------------------------------------

_HOP_HEADERS = {"content-length", "transfer-encoding", "connection", "content-encoding", "keep-alive"}
_BLOCKED_PATHS = {"shutdown"}  # The daemon is stopped from its own manager, not from Novous's web UI.


@router.get("/api/rag/connection")
def api_rag_connection():
    return connection_info()


_LOCAL_CLIENTS = {"127.0.0.1", "::1", "localhost"}


@router.post("/api/rag/manager/open")
def api_open_rag_manager(request: Request):
    """Open the RAG-Memory Manager window; only for a browser on this same computer."""
    if (request.client.host if request.client else "") not in _LOCAL_CLIENTS:
        raise HTTPException(status_code=403, detail="The RAG-Memory Manager can only be opened from this computer.")
    try:
        return open_manager()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not start the RAG-Memory Manager: {exc}") from exc


def _require_local_client(request: Request) -> None:
    if (request.client.host if request.client else "") not in _LOCAL_CLIENTS:
        raise HTTPException(status_code=403, detail="RAG-Memory can only be started or stopped from this computer.")


@router.post("/api/rag/service/stop")
def api_stop_rag_service(request: Request):
    """Stop RAG-Memory (the Knowledge tab's Stop RAG button)."""
    _require_local_client(request)
    try:
        return {**stop_service(), "connection": connection_info()}
    except PermissionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/rag/service/start")
async def api_start_rag_service(request: Request):
    """Start RAG-Memory (the Knowledge tab's Start RAG button)."""
    _require_local_client(request)
    try:
        health = await run_in_threadpool(start_service)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"running": True, "health": health, "connection": connection_info()}


def _forward(method: str, path: str, query: list[tuple[str, str]], body: bytes, content_type: str) -> Response:
    target = resolve_target()
    headers = {"Content-Type": content_type} if content_type else {}
    timeout = LONG_TIMEOUT if path in {"documents", "search", "documents/read"} else SHORT_TIMEOUT

    def send() -> httpx.Response:
        return _http(resolve_target()).request(method, f"/api/rag/{path}", params=query, content=body,
                                               headers=headers, timeout=timeout)

    try:
        response = send()
    except httpx.TransportError:
        try:
            ensure_running()
            response = send()
        except Exception as exc:  # noqa: BLE001 - reported to the browser as 503
            log = Path(target.home or target.folder or ".") / "data" / "logs" / "daemon.log"
            detail = f"RAG-Memory is not running at {target.url} ({exc})."
            if target.kind == "local":
                detail += f" Start it from the RAG-Memory Manager or see {log}."
            raise HTTPException(status_code=503, detail=detail) from exc
    passthrough = {key: value for key, value in response.headers.items() if key.lower() not in _HOP_HEADERS}
    return Response(content=response.content, status_code=response.status_code, headers=passthrough)


@router.api_route("/api/rag/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def api_rag_proxy(path: str, request: Request):
    if path.strip("/") in _BLOCKED_PATHS:
        raise HTTPException(status_code=403, detail="Stop RAG-Memory from its own manager window.")
    body = await request.body()
    return await run_in_threadpool(
        _forward, request.method, path, list(request.query_params.multi_items()), body,
        request.headers.get("content-type", ""),
    )
