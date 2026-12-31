from __future__ import annotations

from common.tracing import traced
import asyncio
import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Callable

from pydantic import Field, PrivateAttr

from agent.log import error_origin
from agent.shared.interfaces.deployment_engine import IDeploymentEngine
from agent.shared.interfaces.vault import IVault
from common import Observable
from .deploy_caller import _caller_session_id
from .terminal_session import TerminalSession
from .agent_vaults import AgentVaults, whole_save
from .deployment_service import DeploymentService, WORKTREE_SOURCE_PREFIX
from agent.app.sandbox_session import SandboxSession
from agent.shared.exposure import cli_exposed, ui_exposed

logger = logging.getLogger(__name__)

_MIN_AGE = 30  # pages that show the environment get a new check this long after the last one
_REFRESH_TIMEOUT = 60  # a check that hangs would block everybody who waits for it

# engine_settings flag: agents may deploy their own (unreviewed) worktree to this env.
ALLOW_WORKTREE_DEPLOY = "allow_worktree_deploy"
# engine_settings flag: agents may deploy, stop and restart this env's services. Missing in an env
# saved before the flag existed and never set since: then ALLOW_WORKTREE_DEPLOY decides. Setting up
# its server (bootstrap) and SSH to its servers need it switched on. The user is not limited by it.
ALLOW_AGENT_MANAGE = "allow_agent_manage"


def agents_manage(engine_settings: dict) -> bool:
    allowed = engine_settings.get(ALLOW_AGENT_MANAGE)
    return bool(engine_settings.get(ALLOW_WORKTREE_DEPLOY)) if allowed is None else allowed is True


def _build_engine(
    engine_type: str, engine_settings: dict, project_path: str | None, environment_id: str,
) -> IDeploymentEngine | None:
    s = engine_settings or {}
    if engine_type == "docker_compose":
        from agent.infra.engines.deployment.docker_compose.docker_compose import DockerComposeDeploymentEngine
        import agent.settings as _settings
        from agent.utils import to_abs
        project_root = to_abs(project_path, _settings.ROOT_FOLDER) if project_path else None
        compose_file = s.get("compose_file", "docker-compose.yml")
        if project_root and not os.path.isabs(compose_file):
            compose_file = os.path.join(project_root, compose_file)
        env_file = s.get("env_file") or None
        if env_file and project_root and not os.path.isabs(env_file):
            env_file = os.path.join(project_root, env_file)
        return DockerComposeDeploymentEngine(
            compose_file=compose_file,
            env_file=env_file,
            project_name=s.get("project_name") or None,
            project_dir=project_root,
        )
    if engine_type == "dtool":
        if not project_path:
            return None
        from agent.infra.engines.deployment.dtool.dtool import DToolDeploymentEngine
        import agent.settings as _settings
        from agent.utils import to_abs
        return DToolDeploymentEngine(
            project_dir=to_abs(project_path, _settings.ROOT_FOLDER), environment_id=environment_id)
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
    # Whether the engine can set up a server (bootstrap), and whether that is going on now.
    supports_bootstrap: bool = False
    is_bootstrapping: bool = False
    # Whether agents may manage this environment, as check_agent sees it (follows engine_settings).
    agents_manage: bool = False
    # Added by an agent, not by the user.
    made_by_agent: bool = False

    _engine: IDeploymentEngine | None = PrivateAttr(default=None)
    _get_vault: Callable[[str | None], IVault | None] = PrivateAttr(default=None)
    _agent_vaults: AgentVaults = PrivateAttr(default=None)
    _project_path: str | None = PrivateAttr(default=None)
    _branch: str = PrivateAttr(default="")
    # Project path the current _engine was built for; the engine is rebuilt when it changes.
    _engine_path: str | None = PrivateAttr(default=None)
    _process_manager: object = PrivateAttr(default=None)
    # All environments of the project, as they are now.
    _get_envs: Callable[[], list[DeploymentEnvironment]] = PrivateAttr(default=None)
    _storage_session: SandboxSession | None = PrivateAttr(default=None)
    # Bumped on every settings change; a refresh that started under an older
    # version discards its result so stale data never overwrites fresh data.
    _settings_version: int = PrivateAttr(default=0)
    # The check running for the current settings: whoever wants one meanwhile waits for it.
    _refresh_task: asyncio.Task | None = PrivateAttr(default=None)
    _bootstrap_task: asyncio.Task | None = PrivateAttr(default=None)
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
        get_envs: Callable[[], list[DeploymentEnvironment]] | None = None,
        get_terminals: Callable[[], list[TerminalSession]] | None = None,
        storage_session: SandboxSession | None = None,
        service_sources: dict | None = None,
        finish_notifier=None,
        agent_vaults: AgentVaults,
        made_by_agent: bool = False,
    ):
        super().__init__(
            id=id, name=name, engine_type=engine_type,
            vault_id=vault_id, engine_settings=engine_settings,
            agents_manage=agents_manage(engine_settings), made_by_agent=made_by_agent,
        )
        self._agent_vaults = agent_vaults
        self._project_path = project_path
        self._branch = branch
        self._sources = {k: v for k, v in (service_sources or {}).items() if isinstance(v, dict)}
        self._get_vault = get_vault
        self._process_manager = process_manager
        self._get_envs = get_envs or (lambda: [])
        self._get_terminals = get_terminals or (lambda: [])
        self._storage_session = storage_session
        self._finish_notifier = finish_notifier
        self._rebuild_engine()

    @ui_exposed
    async def update_settings(
        self,
        name: str,
        engine_type: str,
        vault_id: str | None,
        engine_settings: dict,
    ) -> None:
        async with self._agent_vaults.lock:
            if engine_settings.get(ALLOW_AGENT_MANAGE) is None and ALLOW_AGENT_MANAGE in self.engine_settings:
                # A page that doesn't know the flag sends none: that must not bring the fallback back.
                engine_settings = {**engine_settings, ALLOW_AGENT_MANAGE: self.engine_settings[ALLOW_AGENT_MANAGE]}
            before = self.name, self.engine_type, self.vault_id, self.engine_settings
            self._check_agent_vault(engine_type, vault_id, engine_settings)
            if (engine_type, vault_id, engine_settings) != before[1:]:
                self._refuse_during_bootstrap()  # not in _apply_settings: taking a change back is never refused
            self._apply_settings(name, engine_type, vault_id, engine_settings)
            try:
                await self._save_change()
            except BaseException:
                self._apply_settings(*before)
                self.create_task(self._persist())
                raise

    def _check_agent_vault(self, engine_type: str, vault_id: str | None, engine_settings: dict) -> None:
        """The rule for a change of the settings; a new name, or the switch written down as it already
        counts, is none: an environment from before the rule may go on with its vault."""
        def rest(settings: dict) -> dict:
            return {k: v for k, v in settings.items() if k != ALLOW_AGENT_MANAGE}
        manage = agents_manage(engine_settings)
        if ((engine_type, vault_id, rest(engine_settings), manage)
                != (self.engine_type, self.vault_id, rest(self.engine_settings), self.agents_manage)):
            self._agent_vaults.check_env(vault_id, manage)

    def _apply_settings(self, name: str, engine_type: str, vault_id: str | None, engine_settings: dict) -> None:
        self.name = name
        engine_changed = engine_type != self.engine_type or engine_settings != self.engine_settings
        vault_changed = vault_id != self.vault_id
        ssh_target = self.ssh_target
        self.vault_id = vault_id
        if engine_changed:
            self.engine_type = engine_type
            self.engine_settings = engine_settings
            self.agents_manage = agents_manage(engine_settings)
            self._rebuild_engine()
        if engine_settings.get(ALLOW_AGENT_MANAGE) is not True:
            self._end_agent_ssh()
        elif self.ssh_target != ssh_target:  # the switch was on for the server they are on, not for its successor
            self._end_agent_ssh(why=f"the server of environment {self.name!r} was changed in its settings")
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

    @property
    def allows_agent_manage(self) -> bool:
        return agents_manage(self.engine_settings)

    @property
    def allows_agent_manage_explicitly(self) -> bool:
        """Switched on by the user, never by the fallback."""
        return self.engine_settings.get(ALLOW_AGENT_MANAGE) is True

    @property
    def ssh_target(self) -> tuple:
        """The settings that say which server SSH reaches, and with which key."""
        return self.engine_type, self.engine_settings.get("env") or None, self.vault_id or None

    @property
    def allows_worktree_deploy(self) -> bool:
        return self.allows_agent_manage and bool(self.engine_settings.get(ALLOW_WORKTREE_DEPLOY))

    def check_agent(self, session_id: str | None, worktree: bool = False) -> None:
        """Raises when the agent session may not deploy, stop or restart here (worktree: from a
        worktree). No session: the user's call, never limited."""
        if not session_id:
            return
        if not self.allows_agent_manage:
            raise PermissionError(
                f"environment {self.name!r} does not allow agents to deploy, stop or restart its services "
                "(the user can enable 'Allow agents to manage' in its settings)"
            )
        if worktree and not self.allows_worktree_deploy:
            raise ValueError(
                f"environment {self.name!r} does not allow worktree deploys "
                "(the user can enable 'Allow agent worktree deploys' in its settings)"
            )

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

    @ui_exposed
    @cli_exposed
    async def bootstrap(self) -> None:
        """Set up the fresh server of this environment from the project's branch, as a process like a deploy."""
        session_id = _caller_session_id.get()
        self._sync_engine_path()
        self._check_bootstrap(session_id)
        engine, version = self._engine, self._settings_version
        env_name = self.engine_settings.get("env") or None
        vault = self._get_vault(self.vault_id)
        vault_data = await vault.resolve(engine.get_vault_requirements()) if vault else {"keys": {}, "files": {}}
        if env_name not in await engine.list_envs():  # also when the list cannot be read
            raise ValueError(f"not started: {env_name!r} is not one of the environments the project names")
        # No await from here on: deploy, stop and restart check is_bootstrapping while they hold the lock
        # of their service, so either they see it or their lock is seen here. The same between
        # environments with the same server.
        self._check_bootstrap(session_id)
        if engine is not self._engine or version != self._settings_version:
            raise ValueError("not started: the settings of this environment have changed meanwhile, try again")
        lines = engine.stream_bootstrap(vault_data, env=env_name)
        process = self._process_manager.begin_owned(self._bootstrap_name(), caller=session_id)
        if self._finish_notifier is not None and session_id:
            process._on_finish = lambda p, ok: self._finish_notifier(session_id, p, ok)
        process.output_lines.append("Note: Stop ends this run here, but not a command that is already running on the server.")
        self.is_bootstrapping = True
        process.stream_from(lines)
        self._bootstrap_task = process._stream_task
        process._stream_task.add_done_callback(lambda _: setattr(self, "is_bootstrapping", False))

    def _check_bootstrap(self, session_id: str | None) -> None:
        """ValueError when a bootstrap may not start now (session_id: the agent session that asks)."""
        self._refuse_during_server_bootstrap()
        if self._engine is None:
            raise ValueError("not started: the project files are not available yet")
        if not self._engine.supports_bootstrap:
            raise ValueError(f"not started: the deployment engine {self.engine_type} cannot set up a server")
        env_name = str(self.engine_settings.get("env") or "").strip()
        if session_id and not self.allows_agent_manage_explicitly:
            raise ValueError(f"not started: agents may not manage {self.name!r} (the user can enable "
                             "'Allow agents to manage' in its settings)")
        if session_id and "prod" in (env_name.lower(), self.name.strip().lower()):
            raise ValueError("not started: only the user can set up the server of prod")
        if not self._branch:
            raise ValueError("not started: this needs a managed repository, whose branch says which server is set up")
        if not env_name:
            raise ValueError("not started: no env set in this environment's settings")
        for env in self._envs_of_server():
            if env._deploy_lock.locked() or any(lock.locked() for lock in env._locks.values()):
                where = "this environment" if env is self else f"{env.name!r}, which has the same server"
                raise ValueError(f"not started: a deploy, stop or restart is running in {where}, "
                                 "try again when it has ended")
        # Processes are known by name only: a new one stops the running one of the same name.
        name = self._bootstrap_name()
        if any(p.name == name and not p.is_finished for p in self._process_manager.processes.values()):
            raise ValueError(f"not started: '{name}' of another environment is running, "
                             "try again when it has ended or give this environment another name")

    def _bootstrap_name(self) -> str:
        return f"Bootstrap: {self.name}"

    def _envs_of_server(self) -> list[DeploymentEnvironment]:
        """This environment and the others of the project with the same engine and target."""
        target = self.engine_settings.get("env")
        return [self, *(env for env in self._get_envs() if target and env is not self
                        and env.engine_type == self.engine_type and env.engine_settings.get("env") == target)]

    def _refuse_during_bootstrap(self) -> None:
        if self.is_bootstrapping:
            raise ValueError(f"the server of {self.name!r} is being set up, try again when that has ended "
                             "or was stopped")

    def _refuse_during_server_bootstrap(self) -> None:
        for env in self._envs_of_server():
            env._refuse_during_bootstrap()

    def _start_refresh(self) -> asyncio.Task:
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = self.create_task(self._refresh_services())
        return self._refresh_task

    def _refresh_after_deploy(self) -> None:
        """Check the services anew. A check that runs already may have read them before the deploy ended: one more follows it."""
        running = self._refresh_task

        def start(_=None) -> None:
            # Not when another check began meanwhile, the agent stops, or the environment was removed.
            if (self._refresh_task is running and not (running and running.cancelled())
                    and any(env is self for env in self._get_envs())):
                self._start_refresh()
        if running is None or running.done():
            start()
        else:
            running.add_done_callback(start)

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
            for name in existing.keys() - {svc.name for svc in services}:
                existing[name].end_logs()
            self.services = services
            self.services_at = started_at
            self.short_error = None
            self.error = None
        except Exception as e:
            if version != self._settings_version:
                return
            logger.warning("status check of environment %s failed: %s", self.name, error_origin(e))
            from agent.infra.engines.deployment.docker_compose.docker_compose import ComposeError
            kind = type(e).__name__
            message = str(e)
            if not message:
                self.short_error = f"{kind}: the status check did not finish"
            elif isinstance(e, ComposeError):
                self.short_error = message
            else:
                self.short_error = f"{kind}: {message}"
            self.error = getattr(e, "detail", None) or self.short_error
        finally:
            if version == self._settings_version:
                self._checked_at = time.monotonic()
                self.is_refreshing = False

    def _end_agent_ssh(self, why: str = "") -> None:
        """End the SSH terminals agents opened here, also when the agent itself ended long ago."""
        why = why or f"agents may no longer manage environment {self.name!r}"
        for terminal in self._get_terminals():
            if terminal._env_id == self.id and terminal.owner:  # the user's stay open
                terminal._end(f"SSH ended: {why}")

    def _rebuild_engine(self) -> None:
        self._engine_path = self._project_path
        self._engine = _build_engine(self.engine_type, self.engine_settings, self._engine_path, self.id)
        self.supports_bootstrap = self._engine is not None and self._engine.supports_bootstrap

    def _branch_source(self) -> str:
        return f"branch:{self._branch}" if self._branch else "branch"

    def _worktree_engine(self, path: str) -> IDeploymentEngine:
        """A short-lived engine deploying path (an agent session's worktree) instead of the
        branch, onto the same running services as the branch engine."""
        self._sync_engine_path()
        engine = _build_engine(self.engine_type, self.engine_settings, path, self.id)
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
        self._refresh_after_deploy()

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
            check_agent=self.check_agent,
            refuse_during_bootstrap=self._refuse_during_server_bootstrap,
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
        try:
            await self._save()
        except Exception:
            logger.warning("Failed to persist deployment env %s", self.id, exc_info=True)

    async def _save_change(self) -> None:
        """_save for a change somebody waits for: raises when it is not saved."""
        try:
            await whole_save(self._save())
        except Exception as e:
            logger.warning("Failed to save deployment env %s", self.id, exc_info=True)
            raise RuntimeError("the environment could not be saved, nothing was changed") from e

    async def _save(self) -> None:
        async with self._persist_lock:
            if self._storage_session is None:
                return
            running = {name: {**self._sources.get(name, {}), "failed": "", "unfinished": source}
                       for name, source in self._running.items()}
            data = {
                "id": self.id,
                "name": self.name,
                "engine_type": self.engine_type,
                "vault_id": self.vault_id,
                "engine_settings": self.engine_settings,
                "made_by_agent": self.made_by_agent,
                "service_sources": {**self._sources, **running},
            }
            await self._storage_session.write_file(
                f"{self.id}.json", json.dumps(data, ensure_ascii=False)
            )
