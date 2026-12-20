from __future__ import annotations

import asyncio
import json
import re
import logging
import weakref
from typing import Optional, Protocol

from pydantic import Field, PrivateAttr

import agent.settings as settings
from common import Observable, ObservableRoot
from common.tracing import traced
from agent.app.sandbox import Sandbox
from agent.app.sandbox_session import SandboxSession
from agent.infra.engines.lsp import mason_registry
from agent.infra.engines.sandbox import get_global_storage_sandbox_engine
from agent.shared.types.language_server import LanguageServerInfo
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

_INSTALLED_FILE = "installed.json"  # list of ids, in the global storage sandbox "language_servers"
_IGNORED_FILE = "ignored_codes.json"  # {server id: [diagnostic codes]}; absent id = the default list
# Diagnostic codes not shown in the editor unless the user changes the list: the module / type-resolution family
# (wrong whenever the project's packages are not installed in the checkout) and "implicitly any" (7006).
DEFAULT_IGNORED_CODES = [2307, 2792, 7016, 7026, 2688, 2875, 17004, 7006]
_REFRESH_INTERVAL = 1800.0  # background registry check; the fetch itself only when stale (1 h)
_LOG_MAX = 64 * 1024
_LOG_FLUSH = 0.5  # seconds between log updates while installing


def _log_file(server_id: str) -> str:
    """Install log of a server, in the same storage as `installed.json` (survives an agent restart)."""
    return "install-" + re.sub(r"[^A-Za-z0-9._-]", "_", server_id) + ".log"


class ServersListener(Protocol):
    async def _on_servers_changed(self) -> None: ...


def _fmt_bytes(n: int) -> str:
    v = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if v < 1024 or unit == "TB":
            return f"{v:.1f} {unit}" if unit != "B" else f"{int(v)} B"
        v /= 1024
    return f"{n} B"


class LanguageServer(Observable):
    """An installed (or installing / failed) language server."""

    info: LanguageServerInfo
    # installing | installed | failed
    status: str = Field(default="installing")
    error: Optional[str] = Field(default=None)  # one line when failed, e.g. "npm: exit code 1"
    log: str = Field(default="")  # tail (64 KiB) of install stdout+stderr
    installed_version: Optional[str] = Field(default=None)
    # Diagnostic codes of this server that the editor does not show (user list, edited in settings).
    ignored_codes: list[int] = Field(default_factory=lambda: list(DEFAULT_IGNORED_CODES))


class LanguageServerCatalog(ObservableRoot):
    """Registry of language servers: what can be installed and what is. Global, shared by all projects."""

    available: dict[str, LanguageServerInfo] = Field(default_factory=dict)  # key = id
    installed: dict[str, LanguageServer] = Field(default_factory=dict)  # key = id; incl. installing/failed
    cache_bytes: int = Field(default=0)
    cache_limit_bytes: int = Field(default_factory=lambda: settings.LSP_CACHE_MAX_BYTES)

    _storage_session: SandboxSession = PrivateAttr()
    _install_tasks: dict[str, asyncio.Task] = PrivateAttr(default_factory=dict)
    _listeners: list[weakref.ref] = PrivateAttr(default_factory=list)
    _ignored: dict[str, list[int]] = PrivateAttr(default_factory=dict)

    def __init__(self, **data):
        super().__init__(**data)
        # Global (not project-scoped): installed servers are per machine, shared by all projects.
        storage = Sandbox(engine=get_global_storage_sandbox_engine("language_servers"), kind="storage")
        self._storage_session = storage.create_session("language_servers")

    # ---- runtime users (code search contexts) ---------------------------------------------------------

    @ui_exposed
    def watch(self, listener: ServersListener) -> None:
        """*listener* hears when the set of usable servers changes (installed / removed). Held weakly."""
        self._listeners = [r for r in self._listeners if r() is not None and r() is not listener]
        self._listeners.append(weakref.ref(listener))

    @ui_exposed
    def ready_servers(self) -> list[LanguageServer]:
        return [s for s in self.installed.values() if s.status == "installed"]

    @ui_exposed
    async def install_log(self, server_id: str) -> str:
        """Output of the last install of *server_id*: live while installing, else as kept on disk ("" if none)."""
        server = self.installed.get(server_id)
        if server is not None and server.log:
            return server.log
        try:
            return (await self._storage_session.read_file(_log_file(server_id)))[-_LOG_MAX:]
        except Exception:
            return ""

    @ui_exposed
    async def install(self, server_id: str) -> LanguageServer:
        """List the server at once as "installing" and install it in the background.
        Installed/installing: returns the entry. Failed: installs it again."""
        existing = self.installed.get(server_id)
        if existing is not None and existing.status != "failed":
            return existing
        info = self.available.get(server_id)
        if info is None:
            raise ValueError(f"unknown language server '{server_id}'")
        if not info.installable:
            raise ValueError(f"'{server_id}' can't be installed here: {info.unsupported_reason}")
        await self._update_cache_bytes()
        if self.cache_bytes >= self.cache_limit_bytes:
            raise ValueError(f"language server cache is full ({_fmt_bytes(self.cache_bytes)} of "
                             f"{_fmt_bytes(self.cache_limit_bytes)}); remove a server first")
        server = LanguageServer(info=info, status="installing")
        if server_id in self._ignored:
            server.ignored_codes = list(self._ignored[server_id])
        self.installed = {**self.installed, server_id: server}
        await self._persist_installed()
        self._install_tasks[server_id] = self.create_task(self._run_install(server), name=f"lsp-install-{server_id}")
        return server

    # ---- RPC -------------------------------------------------------------------------------------------

    @ui_exposed
    @traced(kind="background")
    async def refresh(self, force: bool = False) -> None:
        """Re-read the registry (fetch when stale, or now with *force*) and update `available`."""
        await mason_registry.refresh(force=force)
        self.available = dict(mason_registry.packages())
        for server in self.installed.values():
            info = self.available.get(server.info.id)
            if info is not None:
                server.info = info

    @ui_exposed
    async def set_ignored_codes(self, server_id: str, codes: list[int]) -> None:
        """Set the diagnostic codes of *server_id* that the editor does not show (kept across restarts)."""
        server = self.installed.get(server_id)
        if server is None:
            raise ValueError(f"unknown language server '{server_id}'")
        clean = sorted({int(c) for c in codes if 0 < int(c) < 1_000_000})
        server.ignored_codes = clean
        self._ignored[server_id] = clean
        try:
            await self._storage_session.write_file(_IGNORED_FILE, json.dumps(self._ignored))
        except Exception:
            logger.warning("Failed to persist ignored diagnostic codes", exc_info=True)

    @ui_exposed
    async def uninstall(self, server_id: str) -> None:
        """Stop its processes in all projects, delete its files, drop it. Installing: cancel first."""
        if server_id not in self.installed:
            return
        task = self._install_tasks.pop(server_id, None)
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.installed = {k: v for k, v in self.installed.items() if k != server_id}
        await self._persist_installed()
        await self._notify()  # running servers stop before their files go
        await asyncio.to_thread(mason_registry.remove, server_id)
        try:
            await self._storage_session.remove_file(_log_file(server_id))
        except Exception:
            pass  # no log kept
        await self._update_cache_bytes()

    async def _notify(self) -> None:
        self._listeners = [r for r in self._listeners if r() is not None]
        for ref in list(self._listeners):
            listener = ref()
            if listener is None:
                continue
            try:
                await listener._on_servers_changed()
            except Exception:
                logger.warning("language servers: listener failed", exc_info=True)

    # ---- startup ---------------------------------------------------------------------------------------

    async def _restore(self) -> None:
        self.available = dict(mason_registry.packages())
        try:
            ids = [str(i) for i in json.loads(await self._storage_session.read_file(_INSTALLED_FILE))]
        except Exception:
            ids = []  # nothing persisted yet (or unreadable)
        try:
            self._ignored = {str(k): [int(c) for c in v]
                             for k, v in json.loads(await self._storage_session.read_file(_IGNORED_FILE)).items()}
        except Exception:
            self._ignored = {}  # nothing persisted yet (or unreadable): defaults
        restored = {}
        for server_id in ids:
            info = self.available.get(server_id) or LanguageServerInfo(id=server_id, name=server_id)
            version = mason_registry.installed_version(server_id)
            if version:
                restored[server_id] = LanguageServer(info=info, status="installed", installed_version=version)
            else:
                restored[server_id] = LanguageServer(
                    info=info, status="failed", error="not on disk any more; Retry installs it again")
        for server_id, server in restored.items():
            server.log = await self.install_log(server_id)
            if server_id in self._ignored:
                server.ignored_codes = list(self._ignored[server_id])
        self.installed = restored
        await self._update_cache_bytes()

    async def _refresh_loop(self) -> None:
        """Keep `available` fresh in the background; runs forever."""
        while True:
            try:
                await self.refresh()
            except Exception:
                logger.warning("language servers: background registry refresh failed", exc_info=True)
            await asyncio.sleep(_REFRESH_INTERVAL)

    async def _persist_installed(self) -> None:
        try:
            await self._storage_session.write_file(_INSTALLED_FILE, json.dumps(sorted(self.installed)))
        except Exception:
            logger.warning("Failed to persist installed language servers", exc_info=True)

    async def _update_cache_bytes(self) -> None:
        self.cache_bytes = await asyncio.to_thread(mason_registry.cache_bytes)

    # ---- install job -----------------------------------------------------------------------------------

    @traced(kind="background", attrs=lambda self, server: {
        "lsp.server": server.info.id, "lsp.source": server.info.source, "lsp.version": server.info.version})
    async def _run_install(self, server: LanguageServer) -> None:
        chunks: list[str] = []
        size = 0

        def on_output(text: str) -> None:
            nonlocal size
            chunks.append(text)
            size += len(text)
            while size > 2 * _LOG_MAX and len(chunks) > 1:
                size -= len(chunks.pop(0))

        def flush() -> None:
            text = "".join(chunks)[-_LOG_MAX:]
            if text != server.log:
                server.log = text

        async def flusher() -> None:
            while True:
                await asyncio.sleep(_LOG_FLUSH)
                flush()

        ticker = asyncio.create_task(flusher())
        try:
            version = await mason_registry.install(server.info.id, on_output)
            server.installed_version = version
            server.error = None
            server.status = "installed"
        except asyncio.CancelledError:
            raise
        except mason_registry.InstallError as e:
            server.error = str(e).splitlines()[0] if str(e) else "install failed"
            server.status = "failed"
        except Exception as e:
            logger.warning("language server install %s failed", server.info.id, exc_info=True)
            server.error = f"{type(e).__name__}: {e}".splitlines()[0]
            server.status = "failed"
        finally:
            ticker.cancel()
            if server.status == "failed":
                on_output(f"failed: {server.error}\n")
            flush()
            try:
                await self._storage_session.write_file(_log_file(server.info.id), server.log)
            except Exception:
                logger.warning("language server %s: install log not kept", server.info.id, exc_info=True)
            if self._install_tasks.get(server.info.id) is asyncio.current_task():
                self._install_tasks.pop(server.info.id, None)
        await self._update_cache_bytes()
        await self._notify()
