from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
import uuid
from typing import Callable, Optional

from pydantic import Field, PrivateAttr

from agent.shared.interfaces.vault import IVault
from common import Observable
from .agent_vaults import AgentVaults
from .deployment_environment import ALLOW_AGENT_MANAGE, DeploymentEnvironment, agents_manage
from .terminal_session import TerminalSession
from .deployment_process_manager import DeploymentProcessManager
from agent.app.sandbox import Sandbox
from agent.infra.engines.sandbox import get_local_storage_sandbox_engine
from agent.app.browser.browser_session import PAGE_LOAD_TIMEOUT, BrowserSession
from agent.app.android.android_session import AndroidSession
from agent.app.jails import jails
import agent.settings as settings
from agent.shared.exposure import ui_exposed, cli_exposed

logger = logging.getLogger(__name__)


class DeploymentContext(Observable):
    envs: dict[str, DeploymentEnvironment] = Field(default_factory=dict)
    processes: DeploymentProcessManager
    terminal_sessions: dict[str, TerminalSession] = Field(default_factory=dict)
    # Agent-opened terminals closed by the user or an agent, kept 60 s so their card stays readable
    # (not tabs, no typing, not counted as open terminals).
    closed_terminal_sessions: dict[str, TerminalSession] = Field(default_factory=dict)
    browser_sessions: dict[str, BrowserSession] = Field(default_factory=dict)
    # One list for the project: emulators started by the user (UI) and by agents (mrgr android).
    android_sessions: dict[str, AndroidSession] = Field(default_factory=dict)

    _path: Optional[str] = PrivateAttr(default=None)
    _branch: str = PrivateAttr(default="")
    _get_vault: Callable[[str | None], IVault | None] = PrivateAttr(default=None)
    _agent_vaults: AgentVaults = PrivateAttr(default=None)
    _storage: Sandbox = PrivateAttr(default=None)
    # Project location: scopes which agent jails (agent.app.jails) this context may enter.
    _location: str | None = PrivateAttr(default=None)
    _is_restored: bool = PrivateAttr(default=False)  # all saved environments are in envs
    _cleaned_path: str | None = PrivateAttr(default=None)  # see _remove_unused_folders
    # Optional async callable(session_id, process, ok) posted when a deploy finishes.
    _finish_notifier: object = PrivateAttr(default=None)
    # Display name of an agent session (team member name) for browsers and SSH terminals it opens.
    _session_label: Callable[[str], str] = PrivateAttr(default=None)
    # The id of the team member an agent session belongs to, None for any other session. Raises when
    # the session was closed or the member removed from the team.
    _session_member: Callable[[str], str | None] = PrivateAttr(default=None)
    # The team setting "member_browsers" in effect for a member (None = the team's value), read per open.
    _browser_limit: Callable[[str | None], int] | None = PrivateAttr(default=None)
    # Held while an open reserves a browser slot, until the browser is in browser_sessions or failed.
    _browser_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)
    _browser_reservations: list[tuple[tuple, str]] = PrivateAttr(default_factory=list)

    def __init__(
        self,
        path: Optional[str] = None,
        location: Optional[str] = None,
        get_vault: Callable[[str | None], IVault | None] | None = None,
        notify_deploy_finish=None,
        session_label: Callable[[str], str] | None = None,
        session_member: Callable[[str], str | None] | None = None,
        browser_limit: Callable[[str | None], int] | None = None,
    ):
        super().__init__(processes=DeploymentProcessManager())
        self._path = path
        self._get_vault = get_vault or (lambda _: None)
        self._agent_vaults = AgentVaults(self._get_vault, lambda: self.envs.values())
        self._location = location
        self._finish_notifier = notify_deploy_finish
        self._session_label = session_label or (lambda sid: f"session {sid[:8]}")
        self.processes._session_label = self._session_label
        self._session_member = session_member or (lambda sid: None)
        self._browser_limit = browser_limit
        self._storage = Sandbox(engine=get_local_storage_sandbox_engine(location, "deployment_env_configs"), kind="storage")

    @ui_exposed
    async def add_env(
        self,
        name: str,
        engine_type: str,
        vault_id: str | None = None,
        engine_settings: dict | None = None,
    ) -> DeploymentEnvironment:
        async with self._agent_vaults.lock:
            return await self._add_env(name, engine_type, vault_id, engine_settings)

    async def _add_env(self, name: str, engine_type: str, vault_id: str | None, engine_settings: dict | None,
                       made_by_agent: bool = False) -> DeploymentEnvironment:
        """The caller holds the lock of _agent_vaults."""
        env_id = str(uuid.uuid4())
        engine_settings = engine_settings or {}
        # Always written down: a new env never falls back to the worktree flag.
        engine_settings = {**engine_settings, ALLOW_AGENT_MANAGE: engine_settings.get(ALLOW_AGENT_MANAGE) is True}
        self._agent_vaults.check_env(vault_id, agents_manage(engine_settings))
        storage_session = self._storage.create_session(env_id) if self._storage else None
        env = DeploymentEnvironment(
            id=env_id, name=name, engine_type=engine_type,
            vault_id=vault_id, engine_settings=engine_settings,
            project_path=self._path, branch=self._branch,
            get_vault=self._get_vault,
            process_manager=self.processes, get_envs=lambda: list(self.envs.values()),
            get_terminals=lambda: list(self.terminal_sessions.values()),
            storage_session=storage_session,
            finish_notifier=self._finish_notifier,
            agent_vaults=self._agent_vaults, made_by_agent=made_by_agent,
        )
        self.envs = {**self.envs, env_id: env}
        try:
            await env._save_change()
        except BaseException:
            await self._remove_env(env_id)  # also while its server is being set up already
            raise
        return env

    @ui_exposed
    async def remove_env(self, env_id: str) -> None:
        env = self.envs.get(env_id)
        if env is not None:
            env._refuse_during_bootstrap()
        await self._remove_env(env_id)

    async def _remove_env(self, env_id: str) -> None:
        env = self.envs.get(env_id)
        if env is not None:
            env._end_agent_ssh(f"environment {env.name!r} was removed")
            for service in env.services:
                service.end_logs()
            env._settings_version += 1  # a bootstrap that is still being checked must not start any more
        self.envs = {k: v for k, v in self.envs.items() if k != env_id}
        if env is not None and env._storage_session is not None:
            # Taken away first: a deploy that ends later must not save the removed env again.
            storage_session, env._storage_session = env._storage_session, None
            try:
                async with env._persist_lock:  # a save that is still being written would bring it back
                    await storage_session.remove_file(f"{env_id}.json")
            except Exception:
                logger.warning("Failed to delete deployment env %s", env_id, exc_info=True)
        if self._storage:
            await self._storage.destroy_session(env_id)
        if env is not None:
            self.create_task(self._remove_env_folder(env))

    async def restore_envs(self) -> None:
        import json
        listing = self._storage.create_session("_list")
        try:
            entries = await listing.list_dir("")
        except Exception:
            await self._storage.destroy_session("_list")
            return
        is_complete = True
        for entry in entries:
            if entry.get("is_dir") or not entry["path"].endswith(".json"):
                continue
            try:
                content = await listing.read_file(entry["path"])
                data = json.loads(content)
                env_id = data.get("id")
                if not env_id:
                    is_complete = False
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
                    get_envs=lambda: list(self.envs.values()),
                    get_terminals=lambda: list(self.terminal_sessions.values()),
                    storage_session=storage_session,
                    service_sources=data.get("service_sources"),
                    finish_notifier=self._finish_notifier,
                    agent_vaults=self._agent_vaults,
                    made_by_agent=data.get("made_by_agent") is True,
                )
                self.envs = {**self.envs, env_id: env}
            except Exception:
                is_complete = False
                logger.warning("Failed to restore deployment env from %s", entry["path"], exc_info=True)
        await self._storage.destroy_session("_list")
        self._agent_vaults.envs_loaded = True
        self._is_restored = is_complete
        self._remove_unused_folders()

    def set_project(self, path: Optional[str], branch: str) -> None:
        """Update path and branch (called when the managed repo branch changes)."""
        self._path = path
        self._branch = branch
        for env in self.envs.values():
            env.set_project(path, branch)
        self._remove_unused_folders()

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
        echo = True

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
            # The container's own terminal echoes; ours would show text typed while connecting once more.
            echo = False

        terminal_session = TerminalSession(
            id=session_id, shell=shell, rows=24, cols=220,
            name=display_name, cwd=cwd, cmd=cmd, echo=echo,
        )
        self.terminal_sessions[session_id] = terminal_session
        return terminal_session

    @ui_exposed
    @cli_exposed
    async def open_ssh(self, env_id: str, server: str = "") -> TerminalSession:
        """A terminal with SSH to a server of env (`mrgr deployment <env> ssh`), visible to the user.
        One of an agent outlives it, until an agent or the user closes it."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        caller = _caller_session_id.get()
        env, info = await self._ssh_command(env_id, server)
        name = f"SSH: {env.name} / {info['server']}"
        session = TerminalSession(id=str(uuid.uuid4()), shell=name, rows=24, cols=220, name=name,
                                  cwd=info["cwd"], cmd=info["cmd"], env_id=env.id,
                                  owner=self._session_label(caller) if caller else None,
                                  owner_member=self._session_member(caller) if caller else None,
                                  owner_session_id=caller)
        self.terminal_sessions[session.id] = session
        return session

    def _browser_limit_for(self, member_id: Optional[str]) -> int:
        if self._browser_limit is not None:
            return int(self._browser_limit(member_id))
        from agent.app.team import settings_decl
        return int(settings_decl.setting("member_browsers").default)

    def _browser_member_key(self, session_id: str) -> tuple:
        """A member's id for a session of theirs; a session without a member (or gone: closed,
        member removed) is its own identity, its session id."""
        try:
            member_id = self._session_member(session_id)
        except Exception:
            member_id = None
        return ("member", member_id) if member_id else ("session", session_id)

    def _describe_browsers(self, open_items: list, reservations: list) -> str:
        """Who has browsers open, grouped by owner label: `Alice (2): id1, id2; Bob (1): id3`."""
        groups: dict[str, list[str]] = {}
        for s, _ in open_items:
            label = s.owner or f"session {s.owner_session_id[:8]}"
            groups.setdefault(label, []).append(s.id)
        for _, label in reservations:
            groups.setdefault(label, []).append("starting")
        return "; ".join(f"{label} ({len(ids)}): {', '.join(ids)}" for label, ids in groups.items())

    def _raise_browser_limit(self, kind: str, limit: int, open_items: list, reservations: list,
                             owner: str) -> None:
        who = self._describe_browsers(open_items, reservations)
        count = len(open_items) + len(reservations)
        close = "; close one with `mrgr browser close <id>`"
        if kind == "team":
            raise ValueError(
                f"team browser limit reached: at most {limit} member browsers may be open in this project "
                f"({count} open: {who}). Change the team limit in Team settings > Sessions > General{close}")
        raise ValueError(
            f"member browser limit reached for {owner}: at most {limit} browsers may be open for this "
            f"member in this project ({count} open: {who}). Change the member limit in Team settings > "
            f"Sessions > General with that member selected{close}")

    @ui_exposed
    @cli_exposed
    async def create_browser_session(self, url: str, session_id: Optional[str] = None) -> BrowserSession:
        """From the UI: the user's browser (no limit). From the CLI (`mrgr browser open`): owned by
        the calling agent session (taken from the CLI connection, never from the request); refused
        while the team is at the "member_browsers" team limit or the member is at their own limit.
        A slot is reserved under a lock before the browser starts, so concurrent opens can't exceed."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        caller = _caller_session_id.get()
        owner = None
        reservation = None
        if caller:
            owner = self._session_label(caller)
            key = self._browser_member_key(caller)
            member_id = key[1] if key[0] == "member" else None
            async with self._browser_lock:
                open_items = [(s, self._browser_member_key(s.owner_session_id))
                              for s in self.browser_sessions.values() if s.owner_session_id]
                team_limit = self._browser_limit_for(None)
                if len(open_items) + len(self._browser_reservations) >= team_limit:
                    self._raise_browser_limit("team", team_limit, open_items,
                                              self._browser_reservations, owner)
                mine = [(s, k) for s, k in open_items if k == key]
                mine_res = [(k, label) for k, label in self._browser_reservations if k == key]
                member_limit = self._browser_limit_for(member_id)
                if len(mine) + len(mine_res) >= member_limit:
                    self._raise_browser_limit("member", member_limit, mine, mine_res, owner)
                reservation = (key, owner)
                self._browser_reservations.append(reservation)
        try:
            deadline = time.monotonic() + PAGE_LOAD_TIMEOUT
            session = await BrowserSession.open(url, session_id, owner=owner, owner_session_id=caller)
        except BaseException:
            if reservation is not None:
                async with self._browser_lock:
                    if reservation in self._browser_reservations:
                        self._browser_reservations.remove(reservation)
            raise
        async with self._browser_lock:
            self.browser_sessions[session.id] = session
            if reservation is not None and reservation in self._browser_reservations:
                self._browser_reservations.remove(reservation)
        if caller:
            try:
                session.opened_while_loading = not await session.wait_loaded(url, deadline)
            except BaseException:  # closed, or the caller is gone: nobody has its id
                self.browser_sessions.pop(session.id, None)
                await asyncio.shield(session._close())  # a second cancel must not leave Chromium running
                raise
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
    @cli_exposed
    async def destroy_terminal_session(self, session_id: str) -> None:
        """From the CLI (`mrgr terminal close`) only terminals opened by agents, never the user's."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        caller = _caller_session_id.get()
        if session_id not in self.terminal_sessions:
            if caller:
                raise ValueError(f"no terminal session {session_id!r}, it may be closed already")
            return
        if caller and not self.terminal_sessions[session_id].owner:
            raise PermissionError(f"terminal {session_id} was opened by the user; agents can close only "
                                  "terminals opened by agents (`mrgr terminal list`, OWNER column)")
        terminal_session = self.terminal_sessions.pop(session_id)
        if terminal_session.owner_session_id and terminal_session.card_visible:
            terminal_session._on_card_hidden = lambda: self.closed_terminal_sessions.pop(session_id, None)
            self.closed_terminal_sessions[session_id] = terminal_session
        terminal_session._mark_ended()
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
        folder = DToolDeploymentEngine.project_folder(path)
        if os.path.isdir(folder):
            await asyncio.to_thread(shutil.rmtree, folder, True)

    def _remove_unused_folders(self) -> None:
        """Once per project path, as soon as it and the environments are known (a managed repository
        opens later): delete the engine's folders there that belong to no environment."""
        if not self._is_restored or not self._path or self._path == self._cleaned_path:
            return
        from agent.infra.engines.deployment.dtool.dtool import DToolDeploymentEngine
        from agent.utils import to_abs
        self._cleaned_path = self._path
        self.create_task(asyncio.to_thread(
            DToolDeploymentEngine.remove_unused, to_abs(self._path, settings.ROOT_FOLDER), set(self.envs)))

    async def _remove_env_folder(self, env: DeploymentEnvironment) -> None:
        """Delete the engine's folder of a removed environment (it holds keys) once its deploys, stops,
        restarts, status check and bootstrap have ended."""
        from agent.infra.engines.deployment.dtool.dtool import DToolDeploymentEngine
        for lock in list(env._locks.values()):
            async with lock:
                pass
        for task in (env._refresh_task, env._bootstrap_task):
            if task is not None:
                await asyncio.wait({task})
        await asyncio.to_thread(DToolDeploymentEngine.remove_environment, env.id)

    def _end_ssh_of_removed(self, member_ids: set[str]) -> None:
        """End the SSH terminals of members that are not (any more) among member_ids, the team."""
        for terminal in self.terminal_sessions.values():
            if terminal._owner_member and terminal._owner_member not in member_ids:
                terminal._end("SSH ended: the member that opened it was removed from the team")

    async def _ssh_command(self, env_id: str, server: str) -> tuple[DeploymentEnvironment, dict]:
        """(env, the engine's SSH command); refused to agents unless the user allows it for env."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        caller = _caller_session_id.get()
        env = self.envs.get(env_id)
        if env is None:
            raise ValueError(f"deployment environment {env_id!r} not found")
        if caller and not env.allows_agent_manage_explicitly:
            raise PermissionError(f"environment {env.name!r} does not allow SSH from agents "
                                  "(the user can enable 'Allow agents to manage' in its settings)")
        agent = jails.for_session(caller) if caller else None
        if caller:
            self._session_member(caller)  # refuses a closed session or removed member, now and after the lookup
        target = env.ssh_target
        env._sync_engine_path()
        if env._engine is None:
            raise RuntimeError("Project files are not available yet (repository not opened)")
        vault = self._get_vault(env.vault_id)
        vault_data = await vault.resolve(env._engine.get_vault_requirements()) if vault else {"keys": {}, "files": {}}
        info = await env._engine.get_ssh_command(server, vault_data, env=env.engine_settings.get("env") or None)
        if caller and (self.envs.get(env_id) is not env or not env.allows_agent_manage_explicitly):
            raise PermissionError(f"environment {env.name!r} no longer allows SSH from agents")
        if caller and env.ssh_target != target:
            raise ValueError(f"the server of environment {env.name!r} was changed meanwhile, try again")
        if caller and (agent is None or jails.for_session(caller) is not agent):
            raise PermissionError("the agent that asked for SSH has ended")
        if caller:
            self._session_member(caller)
        logger.info("ssh session to %s / %s opened by %s", env.name, info["server"],
                    f"{self._session_label(caller)} (session {caller})" if caller else "the user")
        return env, info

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
