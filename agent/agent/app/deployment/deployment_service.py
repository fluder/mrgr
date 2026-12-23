from __future__ import annotations

import asyncio
import os
from typing import Callable

from common import Observable
from pydantic import PrivateAttr

from agent.shared.interfaces.deployment_engine import IDeploymentEngine
from agent.shared.interfaces.vault import IVault
from agent.shared.exposure import ui_exposed, cli_exposed


WORKTREE_SOURCE_PREFIX = "worktree:"


def worktree_process_suffix(session_id: str) -> str:
    return f" (worktree {session_id[:8]})"


class DeploymentService(Observable):
    name: str
    status: str = ""
    # What was deployed last: "branch:<name>" (or "branch" when unknown) or "worktree:<session id>".
    # Whoever deploys last wins, so this is what tells the user an env runs unreviewed work.
    source: str = ""

    _engine: IDeploymentEngine = PrivateAttr(default=None)
    _vault: IVault | None = PrivateAttr(default=None)
    _env_name: str | None = PrivateAttr(default=None)
    _process_manager: object = PrivateAttr(default=None)
    # Shared by every deploy/restart/stop of this (env, service), so they never interleave.
    _lock: asyncio.Lock | None = PrivateAttr(default=None)
    # Shared across all services of the same env; held for the full rsync+build+cleanup so
    # concurrent service deploys never race on the remote host path or docker daemon.
    _deploy_lock: asyncio.Lock | None = PrivateAttr(default=None)
    # Worktree the last deploy came from (None: the branch); restart redeploys from it.
    _source_path: str | None = PrivateAttr(default=None)
    _build_worktree_engine: Callable[[str], IDeploymentEngine] | None = PrivateAttr(default=None)
    _get_branch_source: Callable[[], str] | None = PrivateAttr(default=None)
    # Name of the mrgr environment (_env_name is the engine's env, empty for some engines).
    _get_environment_name: Callable[[], str] | None = PrivateAttr(default=None)
    _on_source_changed: Callable[[str, str, str | None], None] | None = PrivateAttr(default=None)
    # Optional async callable(session_id, process, ok) posted when a deploy stream finishes.
    _finish_notifier: object = PrivateAttr(default=None)

    def __init__(
        self,
        name: str,
        engine: IDeploymentEngine = None,
        vault: IVault | None = None,
        env_name: str | None = None,
        process_manager: object = None,
        *,
        lock: asyncio.Lock | None = None,
        deploy_lock: asyncio.Lock | None = None,
        source: str = "",
        source_path: str | None = None,
        build_worktree_engine: Callable[[str], IDeploymentEngine] | None = None,
        get_branch_source: Callable[[], str] | None = None,
        get_environment_name: Callable[[], str] | None = None,
        on_source_changed: Callable[[str, str, str | None], None] | None = None,
        finish_notifier=None,
    ):
        super().__init__(name=name, source=source)
        self._engine = engine
        self._vault = vault
        self._env_name = env_name
        self._process_manager = process_manager
        self._lock = lock or asyncio.Lock()
        self._deploy_lock = deploy_lock
        self._source_path = source_path
        self._build_worktree_engine = build_worktree_engine
        self._get_branch_source = get_branch_source or (lambda: "branch")
        self._get_environment_name = get_environment_name or (lambda: "")
        self._on_source_changed = on_source_changed
        self._finish_notifier = finish_notifier

    @ui_exposed
    @cli_exposed
    async def deploy(self) -> None:
        from agent.app.deployment.deploy_caller import _caller_session_id
        session_id = _caller_session_id.get()
        process = self._process_manager.begin(self._process_name("Deploy"))
        self._attach_finish_callback(process, session_id)
        vault_data = await self._vault_data()
        lines = self._engine.stream_deploy([self.name], vault_data, env=self._env_name)
        process.stream_from(self._serialised(lines, self._get_branch_source(), None))

    @ui_exposed
    @cli_exposed
    async def stop(self) -> dict:
        async with self._lock:
            return await self._engine.stop([self.name], await self._vault_data(), env=self._env_name)

    @ui_exposed
    @cli_exposed
    async def restart(self) -> dict:
        # Some engines rebuild on restart (dtool's `d restart` is stop + deploy), so restart
        # from what is running: a worktree deploy stays a worktree deploy while it exists.
        engine = self._engine
        if self._source_path and self._build_worktree_engine:
            hollow = os.path.isfile(os.path.join(self._source_path, "MOVED.txt"))
            if os.path.isdir(self._source_path) and not hollow:
                engine = self._build_worktree_engine(self._source_path)
            elif hollow:
                # Folder handed off: reuse existing work_dir as-is; don't rsync the hollow folder.
                engine = self._build_worktree_engine(self._source_path)
                engine._skip_sync = True
            elif engine.restart_rebuilds:
                self._set_source(self._get_branch_source(), None)  # folder gone: rebuilt from branch
        elif self._source_path and engine.restart_rebuilds:
            self._set_source(self._get_branch_source(), None)  # no factory: rebuilt from branch
        elif not self.source and engine.restart_rebuilds:
            self._set_source(self._get_branch_source(), None)
        async with self._lock:
            return await engine.restart([self.name], await self._vault_data(engine), env=self._env_name)

    @ui_exposed
    @cli_exposed
    async def logs(self, lines: int = 100, follow: bool = False, for_seconds: int | None = None) -> None:
        lines = lines or 100
        process = self._process_manager.begin(self._process_name("Logs"))
        vault_data = await self._vault_data()
        source = self._engine.stream_logs([self.name], vault_data, lines=lines, follow=follow, env=self._env_name)
        if follow and for_seconds is not None:
            async def _bounded():
                try:
                    async with asyncio.timeout(for_seconds):
                        async for line in source:
                            yield line
                except asyncio.TimeoutError:
                    pass
            process.stream_from(_bounded())
        else:
            process.stream_from(source)

    def _process_name(self, action: str) -> str:
        """Names the environment: a new process stops the running one of the same name."""
        return f"{action}: {self.name} @ {self._get_environment_name()}"

    async def _vault_data(self, engine: IDeploymentEngine | None = None) -> dict:
        if self._vault is None:
            return {"keys": {}, "files": {}}
        return await self._vault.resolve((engine or self._engine).get_vault_requirements())

    def _set_source(self, source: str, path: str | None) -> None:
        self.source = source
        self._source_path = path
        if self._on_source_changed is not None:
            self._on_source_changed(self.name, source, path)

    def _serialised(self, lines, source: str, path: str | None):
        """Run a deploy stream under the service lock, recording its source once it starts."""
        async def _gen():
            if self._lock.locked():
                yield f"Waiting for another deploy of {self.name} to finish..."
            async with self._lock:
                self._set_source(source, path)
                if self._deploy_lock is not None:
                    if self._deploy_lock.locked():
                        yield "Waiting for another deploy of this environment to finish..."
                    async with self._deploy_lock:
                        async for line in lines:
                            yield line
                else:
                    async for line in lines:
                        yield line
        return _gen()

    def _attach_finish_callback(self, process, session_id: str) -> None:
        if self._finish_notifier is None or not session_id:
            return
        _n = self._finish_notifier
        _sid = session_id

        async def _on_finish(proc, ok):
            await _n(_sid, proc, ok)

        process._on_finish = _on_finish

    def _source_folders(self) -> list[str] | None:
        """Folders this service is built from, read from the branch's settings (None: no list)."""
        return self._engine.service_folders(self.name) if self._engine is not None else None

    async def _deploy_worktree(self, session_id: str, path: str, notes: list[str] | None = None) -> str:
        """Deploy an agent session's worktree (unreviewed work) instead of the branch.
        Returns the name of the deploy process to follow. Private so RPC chains can't reach
        it with an arbitrary path: the only way in is SessionDeployment, bound to the caller."""
        engine = self._build_worktree_engine(path)
        name = self._process_name("Deploy") + worktree_process_suffix(session_id)
        process = self._process_manager.begin(name)
        self._attach_finish_callback(process, session_id)
        for note in notes or []:
            process.output_lines.append(note)
        vault_data = await self._vault_data(engine)
        lines = engine.stream_deploy([self.name], vault_data, env=self._env_name)
        process.stream_from(self._serialised(lines, WORKTREE_SOURCE_PREFIX + session_id, path))
        return name
