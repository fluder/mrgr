from __future__ import annotations

from common.tracing import traced
import asyncio
import os
import uuid
from typing import Optional

from common import Observable
from pydantic import Field, PrivateAttr

from agent.shared.interfaces.project_container import IProjectContainer
from agent.shared.interfaces.repository import IRepository
from agent.shared.interfaces.repository_engine import IRepositoryDescriptor, IRepositoryEngine
from agent.log import watch as watch_logger
from agent.infra.engines.sandbox.local.local import LocalSandboxEngine

from ...sandbox import Sandbox
from ...sandbox_session import SandboxSession
from .physical_repository_workspace import PhysicalRepositoryWorkspace
from agent.infra.logging import status_log
from agent.utils.debounce import Debouncer
from agent.shared.exposure import ui_exposed

_DEBOUNCE_SECONDS = 0.2
_PERIODIC_REFRESH_SECONDS = 60


class PhysicalRepository(Observable, IRepository, IProjectContainer):
    path: str
    workspace: Optional[PhysicalRepositoryWorkspace] = None
    sandbox: Optional[Sandbox] = None
    branches: list[str] = Field(default_factory=list)
    active_key: Optional[str] = None

    _descriptor: Optional[IRepositoryDescriptor] = PrivateAttr(default=None)
    _engine: IRepositoryEngine = PrivateAttr()
    _session: Optional[SandboxSession] = PrivateAttr(default=None)
    # Refresh on file events: at once, then at most once per _DEBOUNCE_SECONDS.
    _schedule_refresh: Debouncer = PrivateAttr()

    def __init__(self, path: str, engine: IRepositoryEngine, descriptor: IRepositoryDescriptor, branch: str, branches: list[str]) -> None:
        sandbox = Sandbox(engine=LocalSandboxEngine(descriptor.path), kind="container")
        workspace = PhysicalRepositoryWorkspace(branch, descriptor, engine, sandbox)
        session = SandboxSession(id=str(uuid.uuid4()), engine=sandbox._engine)
        session._cwd = path

        super().__init__(path=path, workspace=workspace, sandbox=sandbox, branches=branches)
        status_log.track(self, "physical_repo")
        self._engine = engine
        self._descriptor = descriptor
        self._session = session
        self._schedule_refresh = Debouncer(self._monitor_refresh, _DEBOUNCE_SECONDS, leading=True, spawn=self.create_task)
        self.create_task(self._file_monitoring_loop())
        self.create_task(self._periodic_refresh_loop())

    @ui_exposed
    async def use_key(self, name: str) -> None:
        # Read the restored singleton from the module (see Session wiring).
        from agent.app import ssh_keys_catalog as ssh_keys_module
        assert self._descriptor is not None
        key_path = await ssh_keys_module.ssh_keys_catalog.get_key_path(name)
        await self._descriptor.use_ssh_key(key_path)
        self.active_key = await self._infer_active_key()

    @ui_exposed
    async def select_branch(self, branch: str) -> None:
        await self._descriptor.checkout(branch)
        self.workspace = PhysicalRepositoryWorkspace(branch, self._descriptor, self._engine, self.sandbox)
        await self.workspace.refresh()

    @ui_exposed
    async def create_branch(self, name: str) -> None:
        await self._descriptor.create_branch(name)
        await self._descriptor.checkout(name)
        self.branches = [*self.branches, name]
        self.workspace = PhysicalRepositoryWorkspace(name, self._descriptor, self._engine, self.sandbox)
        await self.workspace.refresh()

    @ui_exposed
    async def set_identity(self, name: str, email: str) -> None:
        assert self._descriptor is not None
        await self._descriptor.set_identity(name, email)

    @classmethod
    async def open(cls, path: str, engine: IRepositoryEngine) -> "PhysicalRepository":
        descriptor = await engine.open(path)
        branch = await descriptor.current_branch()
        branches = await descriptor.list_branches()
        repo = cls(path, engine, descriptor, branch, branches)
        repo.active_key = await repo._infer_active_key()
        await repo.workspace.refresh()
        return repo

    async def _infer_active_key(self) -> Optional[str]:
        assert self._descriptor is not None
        key_path = await self._descriptor.get_ssh_key()
        return os.path.basename(key_path) if key_path else None

    @traced(kind="background")
    async def _perform_refresh(self) -> None:
        await self.workspace.refresh()
        self.branches = await self._descriptor.list_branches()

    async def _monitor_refresh(self) -> None:
        """One refresh after file events."""
        try:
            await self._perform_refresh()
        except Exception:
            watch_logger.exception("physical_repo monitor refresh failed path=%s", self.path)

    async def _periodic_refresh_loop(self) -> None:
        while True:
            await asyncio.sleep(_PERIODIC_REFRESH_SECONDS)
            try:
                await self._perform_refresh()
            except asyncio.CancelledError:
                raise
            except Exception:
                watch_logger.exception("physical_repo periodic refresh failed path=%s", self.path)

    async def _on_detached(self) -> None:
        # The recursive filesystem watchers run as tasks on _session, a PrivateAttr
        # the auto-detach traversal (model fields only) never reaches. Cancel them
        # here so watches don't leak each time the container is replaced/closed.
        await super()._on_detached()
        if self._session is not None:
            await self._session.cancel_tasks()

    async def _file_monitoring_loop(self) -> None:
        watch_logger.debug("physical_repo monitor starting path=%s", self.path)
        await self._session.watch_directories(["."], recursive=True)
        watch_logger.debug("physical_repo monitor watching path=%s", self.path)
        try:
            async for _batch in self._session.directories["."].stream_changes(fields=["watch_revision"]):
                watch_logger.debug("physical_repo monitor event path=%s", self.path)
                self._schedule_refresh()
        except asyncio.CancelledError:
            watch_logger.debug("physical_repo monitor cancelled path=%s", self.path)
            raise
