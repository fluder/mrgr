from __future__ import annotations

from common.tracing import traced
import asyncio
import json
import logging
import os
import time
import traceback
from datetime import datetime, timezone
from typing import Callable

from pydantic import Field, PrivateAttr

from agent.shared.interfaces.deployment_engine import IDeploymentEngine
from agent.shared.interfaces.vault import IVault
from common import Observable
from .deployment_service import DeploymentService, WORKTREE_SOURCE_PREFIX
from agent.app.sandbox_session import SandboxSession
from agent.shared.exposure import cli_exposed, ui_exposed

logger = logging.getLogger(__name__)

_MIN_AGE = 30  # pages that show the environment get a new check this long after the last one
_REFRESH_TIMEOUT = 60  # a check that hangs would block everybody who waits for it

# engine_settings flag: agents may deploy their own (unreviewed) worktree to this env.
ALLOW_WORKTREE_DEPLOY = "allow_worktree_deploy"


def _build_engine(engine_type: str, engine_settings: dict, project_path: str | None) -> IDeploymentEngine | None:
    s = engine_settings or {}
    if engine_type == "docker_compose":
        from agent.infra.engines.deployment.docker_compose.docker_compose import DockerComposeDeploymentEngine
        import agent.settings as _settings
        from agent.utils import to_abs
        compose_file = s.get("compose_file", "docker-compose.yml")
        if project_path and not os.path.isabs(compose_file):
            compose_file = os.path.join(to_abs(project_path, _settings.ROOT_FOLDER), compose_file)
        env_file = s.get("env_file") or None
        if env_file and project_path and not os.path.isabs(env_file):
            env_file = os.path.join(to_abs(project_path, _settings.ROOT_FOLDER), env_file)
        return DockerComposeDeploymentEngine(
            compose_file=compose_file,
            env_file=env_file,
            project_name=s.get("project_name") or None,
        )
    if engine_type == "dtool":
        if not project_path:
            return None
        from agent.infra.engines.deployment.dtool.dtool import DToolDeploymentEngine
        import agent.settings as _settings
        from agent.utils import to_abs
        return DToolDeploymentEngine(project_dir=to_abs(project_path, _settings.ROOT_FOLDER))
    logger.warning("Unknown deployment engine type %r", engine_type)
    return None


class DeploymentEnvironment(Observable):
    id: str = Field(default="")
    name: str = Field(default="")
    engine_type: str = Field(default="docker_compose")
    vault_id: str | None = Field(default=None)
    engine_settings: dict = Field(default_factory=dict)
    services: list[DeploymentService] = Field(default_factory=list)
    short_error: str | None = None
    error: str | None = None
    # True while a refresh for the current settings is in flight (UI shows a preloader).
    is_refreshing: bool = False
    # Start (UTC ISO) of the check that gave services; "" = none yet for these settings.
    services_at: str = ""

    _engine: IDeploymentEngine | None = PrivateAttr(default=None)
    _get_vault: Callable[[str | None], IVault | None] = PrivateAttr(default=None)
    _project_path: str | None = PrivateAttr(default=None)
    _branch: str = PrivateAttr(default="")
    # Project path the current _engine was built for; the engine is rebuilt when it changes.
    _engine_path: str | None = PrivateAttr(default=None)
    _process_manager: object = PrivateAttr(default=None)
    _storage_session: SandboxSession | None = PrivateAttr(default=None)
    # Bumped on every settings change; a refresh that started under an older
    # version discards its result so stale data never overwrites fresh data.
    _settings_version: int = PrivateAttr(default=0)
    # The check running for the current settings: whoever wants one meanwhile waits for it.
    _refresh_task: asyncio.Task | None = PrivateAttr(default=None)
    _checked_at: float | None = PrivateAttr(default=None)  # end of the last check, good or not
    # Per service: one lock serialising its deploys, and the source of its last good deploy
    # ({"source": ..., "path": worktree path or None}, plus "failed" / "unfinished": the source of a
    # later deploy that did not end well / whose end was not seen). Kept here, not on the services,
    # so both survive services being rebuilt on a settings change (and restarts, via _persist).
    _locks: dict[str, asyncio.Lock] = PrivateAttr(default_factory=dict)
    _sources: dict[str, dict] = PrivateAttr(default_factory=dict)
    # Source of the deploy running per service. Saved as unfinished: after an agent restart its
    # result is unknown (always so when the agent deployed itself).
    _running: dict[str, str] = PrivateAttr(default_factory=dict)
    # Keeps saves in order: a deploy's start must not overwrite its end.
    _persist_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)
    _finish_notifier: object = PrivateAttr(default=None)
    # Serialises all deploys within this env so concurrent service deploys never race on the
    # shared remote host path and docker daemon (a per-work_dir lock wouldn't cover worktree
    # deploys which each use a different work_dir but the same remote host).
    _deploy_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)

    def __init__(
        self,
        *,
        id: str,
        name: str,
        engine_type: str,
        vault_id: str | None,
        engine_settings: dict,
        project_path: str | None,
        branch: str,
        get_vault: Callable[[str | None], IVault | None],
        process_manager: object,
        storage_session: SandboxSession | None = None,
        service_sources: dict | None = None,
        finish_notifier=None,
    ):
        super().__init__(
            id=id, name=name, engine_type=engine_type,
            vault_id=vault_id, engine_settings=engine_settings,
        )
        self._project_path = project_path
        self._branch = branch
        self._sources = {k: v for k, v in (service_sources or {}).items() if isinstance(v, dict)}
        self._get_vault = get_vault
        self._process_manager = process_manager
        self._storage_session = storage_session
        self._finish_notifier = finish_notifier
        self._rebuild_engine()

    @ui_exposed
    def update_settings(
        self,
        name: str,
        engine_type: str,
        vault_id: str | None,
        engine_settings: dict,
    ) -> None:
        self.name = name
        engine_changed = engine_type != self.engine_type or engine_settings != self.engine_settings
        vault_changed = vault_id != self.vault_id
        self.vault_id = vault_id
        if engine_changed:
            self.engine_type = engine_type
            self.engine_settings = engine_settings
            self._rebuild_engine()
        if engine_changed or vault_changed:
            self._settings_version += 1
            # Drop services (and the engine/vault they hold) from the old settings;
            # the immediate refresh below repopulates them.
            self.services = []
            self.services_at = ""
            self.short_error = None
            self.error = None
            # Safe to overlap with a refresh in flight: that one sees the version bump and
            # discards its result.
            self._refresh_task = None
            self._start_refresh()
        self.create_task(self._persist())

    @property
    def allows_worktree_deploy(self) -> bool:
        return bool(self.engine_settings.get(ALLOW_WORKTREE_DEPLOY))

    def set_project(self, path: str | None, branch: str) -> None:
        """Update the project path and branch (e.g. after a managed repo branch switch)."""
        self._project_path = path
        self._branch = branch
        self._sync_engine_path()

    @ui_exposed
    @cli_exposed
    async def refresh_services(self, wait: float | None = None) -> None:
        """Check the services now, for at most wait seconds (the check itself goes on)."""
        await asyncio.wait({self._start_refresh()}, timeout=wait)

    @ui_exposed
    def refresh_old_services(self) -> None:
        """Called again and again by every page that shows this environment, nothing else checks it
        regularly. Returns at once: a check starts when the last one is old enough."""
        if self._checked_at is None or time.monotonic() - self._checked_at >= _MIN_AGE:
            self._start_refresh()

    def _start_refresh(self) -> asyncio.Task:
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = self.create_task(self._refresh_services())
        return self._refresh_task

    @traced(kind="background")
    async def _refresh_services(self) -> None:
        started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        # Snapshot settings up front so the whole refresh uses one consistent config.
        self._sync_engine_path()
        version = self._settings_version
        engine = self._engine
        if engine is None:
            if self.engine_type == "dtool" and not self._engine_path:
                self.short_error = "Project files are not available yet (repository not opened)"
            self._checked_at = time.monotonic()
            self.is_refreshing = False
            return
        env_name = self.engine_settings.get("env") or None
        self.is_refreshing = True
        try:
            async with asyncio.timeout(_REFRESH_TIMEOUT):
                vault = self._get_vault(self.vault_id)
                vault_data = (
                    await vault.resolve(engine.get_vault_requirements())
                    if vault else {"keys": {}, "files": {}}
                )
                service_data = await engine.list_services(vault_data, env=env_name)
            if version != self._settings_version:
                return  # settings changed mid-refresh; a newer refresh is already running
            existing = {svc.name: svc for svc in self.services}
            services = []
            for name, status in service_data:
                svc = existing.get(name)
                if svc is None:
                    svc = self._make_service(name, engine, vault, env_name)
                else:
                    # Keep reused services in sync with the current engine/vault.
                    svc._engine = engine
                    svc._vault = vault
                    svc._env_name = env_name
                svc.status = status
                services.append(svc)
            self.services = services
            self.services_at = started_at
            self.short_error = None
            self.error = None
        except Exception as e:
            if version != self._settings_version:
                return
            self.short_error = str(e) or f"{type(e).__name__}: the status check did not finish"
            self.error = traceback.format_exc()
        finally:
            if version == self._settings_version:
                self._checked_at = time.monotonic()
                self.is_refreshing = False

    def _rebuild_engine(self) -> None:
        self._engine_path = self._project_path
        self._engine = _build_engine(self.engine_type, self.engine_settings, self._engine_path)

    def _branch_source(self) -> str:
        return f"branch:{self._branch}" if self._branch else "branch"

    def _worktree_engine(self, path: str) -> IDeploymentEngine:
        """A short-lived engine deploying path (an agent session's worktree) instead of the
        branch, onto the same running services as the branch engine."""
        self._sync_engine_path()
        engine = _build_engine(self.engine_type, self.engine_settings, path)
        if engine is None:
            raise RuntimeError(f"cannot build a {self.engine_type} engine for {path}")
        if self.engine_type == "docker_compose":
            if self._engine is None:
                raise RuntimeError("the environment's engine is not available yet")
            engine = engine.sharing_project_with(self._engine)
        return engine

    def _record_start(self, service: str, source: str) -> None:
        self._running[service] = source
        self.create_task(self._persist())

    def _record_end(self, service: str, source: str, path: str | None, ok: bool) -> None:
        self._running.pop(service, None)
        if ok:
            record = {"source": source, "path": path}
        else:  # an unfinished one before it stays: that build may still be the running one
            record = {"source": "", "path": None, **self._sources.get(service, {}), "failed": source}
        self._sources[service] = record
        # Not only the service that was deployed: a settings change may have rebuilt it meanwhile.
        for svc in self.services:
            if svc.name == service:
                svc.source = record["source"]
                svc._source_path = record["path"]
                svc.failed_source = record.get("failed", "")
                svc.unfinished_source = record.get("unfinished", "")
        self.create_task(self._persist())

    def _make_service(self, name: str, engine: IDeploymentEngine, vault, env_name: str | None) -> DeploymentService:
        recorded = self._sources.get(name) or {}
        return DeploymentService(
            name=name, engine=engine, vault=vault,
            env_name=env_name, process_manager=self._process_manager,
            lock=self._locks.setdefault(name, asyncio.Lock()),
            deploy_lock=self._deploy_lock,
            source=recorded.get("source") or "",
            source_path=recorded.get("path") if str(recorded.get("source", "")).startswith(WORKTREE_SOURCE_PREFIX) else None,
            failed_source=recorded.get("failed") or "",
            unfinished_source=recorded.get("unfinished") or "",
            build_worktree_engine=self._worktree_engine,
            get_branch_source=self._branch_source,
            get_environment_name=lambda: self.name,
            on_deploy_started=self._record_start,
            on_deploy_ended=self._record_end,
            finish_notifier=self._finish_notifier,
        )

    def _sync_engine_path(self) -> None:
        """Rebuild the engine if the project path moved (e.g. managed repo branch switch,
        or the repo's working copy appeared after the env was restored)."""
        if self._project_path != self._engine_path:
            self._rebuild_engine()

    async def _persist(self) -> None:
        async with self._persist_lock:
            if self._storage_session is None:
                return
            try:
                running = {name: {**self._sources.get(name, {}), "failed": "", "unfinished": source}
                           for name, source in self._running.items()}
                data = {
                    "id": self.id,
                    "name": self.name,
                    "engine_type": self.engine_type,
                    "vault_id": self.vault_id,
                    "engine_settings": self.engine_settings,
                    "service_sources": {**self._sources, **running},
                }
                await self._storage_session.write_file(
                    f"{self.id}.json", json.dumps(data, ensure_ascii=False)
                )
            except Exception:
                logger.warning("Failed to persist deployment env %s", self.id, exc_info=True)
