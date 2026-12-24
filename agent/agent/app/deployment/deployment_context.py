from __future__ import annotations

import asyncio
import logging
import os
import shutil
import uuid
from typing import Callable, Optional

from pydantic import Field, PrivateAttr

from agent.shared.interfaces.vault import IVault
from common import Observable
from .deployment_environment import DeploymentEnvironment
from .terminal_session import TerminalSession
from .deployment_process_manager import DeploymentProcessManager
from agent.app.sandbox import Sandbox
from agent.infra.engines.sandbox import get_local_storage_sandbox_engine
from agent.app.browser.browser_session import BrowserSession
from agent.app.android.android_session import AndroidSession
from agent.app.jails import jails
import agent.settings as settings
from agent.shared.exposure import ui_exposed, cli_exposed

logger = logging.getLogger(__name__)

# Browsers members open themselves (`mrgr browser open`) per project, so they can't pile up.
MAX_MEMBER_BROWSERS = 3


class DeploymentContext(Observable):
    envs: dict[str, DeploymentEnvironment] = Field(default_factory=dict)
    processes: DeploymentProcessManager
    terminal_sessions: dict[str, TerminalSession] = Field(default_factory=dict)
    browser_sessions: dict[str, BrowserSession] = Field(default_factory=dict)
    # One list for the project: emulators started by the user (UI) and by agents (mrgr android).
    android_sessions: dict[str, AndroidSession] = Field(default_factory=dict)

    _path: Optional[str] = PrivateAttr(default=None)
    _branch: str = PrivateAttr(default="")
    _get_vault: Callable[[str | None], IVault | None] = PrivateAttr(default=None)
    _storage: Sandbox = PrivateAttr(default=None)
    # Project location: scopes which agent jails (agent.app.jails) this context may enter.
    _location: str | None = PrivateAttr(default=None)
    # Optional async callable(session_id, process, ok) posted when a deploy finishes.
    _finish_notifier: object = PrivateAttr(default=None)
    # Display name of an agent session (team member name) for browsers it opens.
    _session_label: Callable[[str], str] = PrivateAttr(default=None)

    def __init__(
        self,
        path: Optional[str] = None,
        location: Optional[str] = None,
        get_vault: Callable[[str | None], IVault | None] | None = None,
        notify_deploy_finish=None,
        session_label: Callable[[str], str] | None = None,
    ):
        super().__init__(processes=DeploymentProcessManager())
        self._path = path
        self._get_vault = get_vault or (lambda _: None)
        self._location = location
        self._finish_notifier = notify_deploy_finish
        self._session_label = session_label or (lambda sid: f"session {sid[:8]}")
        self._storage = Sandbox(engine=get_local_storage_sandbox_engine(location, "deployment_env_configs"), kind="storage")

    @ui_exposed
    async def add_env(
        self,
        name: str,
        engine_type: str,
        vault_id: str | None = None,
        engine_settings: dict | None = None,
    ) -> DeploymentEnvironment:
        env_id = str(uuid.uuid4())
        storage_session = self._storage.create_session(env_id) if self._storage else None
        env = DeploymentEnvironment(
            id=env_id, name=name, engine_type=engine_type,
            vault_id=vault_id, engine_settings=engine_settings or {},
            project_path=self._path, branch=self._branch,
            get_vault=self._get_vault,
            process_manager=self.processes, storage_session=storage_session,
            finish_notifier=self._finish_notifier,
        )
        self.envs = {**self.envs, env_id: env}
        await env._persist()
        return env

    @ui_exposed
    async def remove_env(self, env_id: str) -> None:
        env = self.envs.get(env_id)
        self.envs = {k: v for k, v in self.envs.items() if k != env_id}
        if env is not None and env._storage_session is not None:
            # Taken away first: a deploy that ends later must not save the removed env again.
            storage_session, env._storage_session = env._storage_session, None
            try:
                await storage_session.remove_file(f"{env_id}.json")
            except Exception:
                logger.warning("Failed to delete deployment env %s", env_id, exc_info=True)
        if self._storage:
            await self._storage.destroy_session(env_id)

    @ui_exposed
    async def restore_envs(self) -> None:
        import json
        listing = self._storage.create_session("_list")
        try:
            entries = await listing.list_dir("")
        except Exception:
            await self._storage.destroy_session("_list")
            return
        for entry in entries:
            if entry.get("is_dir") or not entry["path"].endswith(".json"):
                continue
            try:
                content = await listing.read_file(entry["path"])
                data = json.loads(content)
                env_id = data.get("id")
                if not env_id:
                    continue
                storage_session = self._storage.create_session(env_id)
                env = DeploymentEnvironment(
                    id=env_id,
                    name=data.get("name", ""),
                    engine_type=data.get("engine_type", "docker_compose"),
                    vault_id=data.get("vault_id"),
                    engine_settings=data.get("engine_settings") or {},
                    project_path=self._path,
                    branch=self._branch,
                    get_vault=self._get_vault,
                    process_manager=self.processes,
                    storage_session=storage_session,
                    service_sources=data.get("service_sources"),
                    finish_notifier=self._finish_notifier,
                )
                self.envs = {**self.envs, env_id: env}
            except Exception:
                logger.warning("Failed to restore deployment env from %s", entry["path"], exc_info=True)
        await self._storage.destroy_session("_list")

    def set_project(self, path: Optional[str], branch: str) -> None:
        """Update path and branch (called when the managed repo branch changes)."""
        self._path = path
        self._branch = branch
        for env in self.envs.values():
            env.set_project(path, branch)

    @ui_exposed
    async def get_engine_metadata(self, engine_name: str, engine_settings: dict) -> dict:
        from agent.utils import to_abs
        path = self._path
        abs_path = to_abs(path, settings.ROOT_FOLDER) if path else None
        if engine_name == "dtool":
            from agent.infra.engines.deployment.dtool.dtool import DToolDeploymentEngine
            return await DToolDeploymentEngine.get_metadata(abs_path, engine_settings)
        if engine_name == "docker_compose":
            from agent.infra.engines.deployment.docker_compose.docker_compose import DockerComposeDeploymentEngine
            return await DockerComposeDeploymentEngine.get_metadata(abs_path, engine_settings)
        return {}

    @ui_exposed
    async def create_terminal_session(
        self, service_name: str | None = None, env_name: str | None = None, agent_session_id: str | None = None,
    ) -> TerminalSession:
        session_id = str(uuid.uuid4())
        cmd: list[str] | None = None
        cwd: str | None = None
        display_name = service_name or "bash"
        shell = "/bin/bash"

        if agent_session_id:
            # A shell inside that agent's jail (same processes, files, localhost), for inspection.
            jail_id, label = self._agent_jail(agent_session_id)
            from agent.infra.jail import run as jail_run
            cmd = jail_run.enter_command(jail_id, label)
            display_name = f"jail: {label}"
            shell = display_name
        elif service_name:
            env = next((e for e in self.envs.values() if e.name == env_name), None)
            if env is None:
                raise ValueError(f"deployment environment {env_name!r} not found")
            env._sync_engine_path()
            if env._engine is None:
                raise RuntimeError("Project files are not available yet (repository not opened)")
            # An error goes to the caller: never a shell on the agent machine instead of the service's.
            vault = self._get_vault(env.vault_id)
            vault_data = await vault.resolve(env._engine.get_vault_requirements()) if vault else {"keys": {}, "files": {}}
            attach_info = await env._engine.get_attach_command(service_name, vault_data, env=env.engine_settings.get("env") or None)
            cmd = attach_info["cmd"]
            cwd = attach_info.get("cwd")
            shell = " ".join(cmd)

        terminal_session = TerminalSession(
            id=session_id, shell=shell, rows=24, cols=220,
            name=display_name, cwd=cwd, cmd=cmd,
        )
        self.terminal_sessions[session_id] = terminal_session
        return terminal_session

    @ui_exposed
    @cli_exposed
    async def create_browser_session(self, url: str, session_id: Optional[str] = None) -> BrowserSession:
        """From the UI: the user's browser. From the CLI (`mrgr browser open`): owned by the calling
        agent session (taken from the CLI connection, never from the request), at most
        MAX_MEMBER_BROWSERS per project (a soft limit: two concurrent opens may both pass)."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        caller = _caller_session_id.get()
        owner = None
        if caller:
            open_ones = [s for s in self.browser_sessions.values() if s.owner_session_id]
            if len(open_ones) >= MAX_MEMBER_BROWSERS:
                listed = ", ".join(f"{s.id} ({s.owner})" for s in open_ones)
                raise ValueError(f"members already have {len(open_ones)} browsers open (max {MAX_MEMBER_BROWSERS}): "
                                 f"{listed}; close one with `mrgr browser close <id>`")
            owner = self._session_label(caller)
        session = await BrowserSession.open(url, session_id, owner=owner, owner_session_id=caller)
        self.browser_sessions[session.id] = session
        if caller:
            logger.info("browser %s opened by session %s at %s", session.id, caller, url)
        return session

    @ui_exposed
    async def create_android_session(self, agent_session_id: Optional[str] = None,
                                     session_id: Optional[str] = None) -> AndroidSession:
        """Start an Android emulator. An agent session has at most one: asking again returns it
        (while it runs)."""
        if agent_session_id:
            for sid, s in list(self.android_sessions.items()):
                if s.agent_session_id == agent_session_id:
                    if s.is_alive:
                        return s
                    del self.android_sessions[sid]  # stopped / failed: replaced by the new one
        entry = jails.for_session(agent_session_id) if agent_session_id else None
        label = entry.label if entry is not None else (f"session {agent_session_id[:8]}" if agent_session_id else None)
        session = AndroidSession.open(session_id, agent_session_id=agent_session_id, attached_label=label)
        self.android_sessions[session.id] = session
        return session

    @ui_exposed
    async def destroy_terminal_session(self, session_id: str) -> None:
        if session_id not in self.terminal_sessions:
            return
        terminal_session = self.terminal_sessions.pop(session_id)
        await terminal_session.cancel_tasks()

    @ui_exposed
    @cli_exposed
    async def destroy_browser_session(self, session_id: str) -> None:
        """From the CLI (`mrgr browser close`) only browsers opened by members, never the user's."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        caller = _caller_session_id.get()
        if session_id not in self.browser_sessions:
            if caller:
                raise ValueError(f"no browser session {session_id!r}")
            return
        if caller and not self.browser_sessions[session_id].owner_session_id:
            raise PermissionError(f"browser {session_id} was opened by the user; members can close only "
                                  "browsers opened by members (`mrgr browser list`, OWNER column)")
        session = self.browser_sessions.pop(session_id)
        await session._close()

    @ui_exposed
    async def destroy_android_session(self, session_id: str) -> None:
        session = self.android_sessions.pop(session_id, None)
        if session is not None:
            await session._close()

    async def _discard_worktree(self, path: str) -> None:
        """Delete what worktree deploys of path left behind: dtool's private copy of it,
        for every env, including the rendered vault secrets (vault.yml, root.pem)."""
        from agent.infra.engines.deployment.dtool.dtool import DToolDeploymentEngine
        work_dir = os.path.dirname(DToolDeploymentEngine.work_dir_for(path, None))
        if os.path.isdir(work_dir):
            await asyncio.to_thread(shutil.rmtree, work_dir, True)

    def _agent_jail(self, agent_session_id: str) -> tuple[str, str]:
        """(jail id, label) of the running agent of one of this project's sessions."""
        from agent.infra.engines import jail as jail_engines
        if not jail_engines.enabled():
            raise ValueError("agent jails are off (MRGR_JAIL_ENGINE=none)")
        entry = jails.for_session(agent_session_id, project=self._location)
        jail_id = entry.jail_id if entry is not None else None
        if not jail_id:
            raise ValueError("this session's agent isn't running in this project "
                             "(send it a prompt to start it)")
        return jail_id, entry.label
