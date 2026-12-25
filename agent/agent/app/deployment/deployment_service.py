from __future__ import annotations

import asyncio
import os
from typing import Callable

from common import Observable
from common.tracing import SpanRun, tracing_enabled
from pydantic import PrivateAttr

from agent.shared.interfaces.deployment_engine import IDeploymentEngine
from agent.shared.interfaces.vault import IVault
from agent.shared.exposure import ui_exposed, cli_exposed


WORKTREE_SOURCE_PREFIX = "worktree:"


def worktree_process_suffix(session_id: str) -> str:
    return f" (worktree {session_id[:8]})"


def _source_label(source: str) -> str:
    kind, _, ref = source.partition(":")
    return f"{kind} {ref[:8] if kind == 'worktree' else ref}".strip()


class DeploymentService(Observable):
    name: str
    status: str = ""
    # What was last deployed well: "branch:<name>" (or "branch" when unknown) or "worktree:<session id>".
    # Whoever deploys last wins, so this is what tells the user an env runs unreviewed work.
    source: str = ""
    # Source of the last deploy when that one did not end well, else "". It may have replaced the
    # service before it broke, so with this set nobody knows for sure which build runs.
    failed_source: str = ""
    # Source of a deploy during which the agent restarted, else "": it may have ended well or not.
    unfinished_source: str = ""

    _engine: IDeploymentEngine = PrivateAttr(default=None)
    _vault: IVault | None = PrivateAttr(default=None)
    _env_name: str | None = PrivateAttr(default=None)
    _process_manager: object = PrivateAttr(default=None)
    # Shared by every deploy/restart/stop of this (env, service), so they never interleave.
    _lock: asyncio.Lock | None = PrivateAttr(default=None)
    # Shared across all services of the same env; held for the full rsync+build+cleanup so
    # concurrent service deploys never race on the remote host path or docker daemon.
    _deploy_lock: asyncio.Lock | None = PrivateAttr(default=None)
    # Worktree that source came from (None: the branch); restart redeploys from it.
    _source_path: str | None = PrivateAttr(default=None)
    _build_worktree_engine: Callable[[str], IDeploymentEngine] | None = PrivateAttr(default=None)
    _get_branch_source: Callable[[], str] | None = PrivateAttr(default=None)
    # Name of the mrgr environment (_env_name is the engine's env, empty for some engines).
    _get_environment_name: Callable[[], str] | None = PrivateAttr(default=None)
    # Called with (service, source) when a deploy starts and with (service, source, path, ok) when it
    # ended; the environment keeps the record and updates source and failed_source from it.
    _on_deploy_started: Callable[[str, str], None] = PrivateAttr(default=None)
    _on_deploy_ended: Callable[[str, str, str | None, bool], None] = PrivateAttr(default=None)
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
        failed_source: str = "",
        unfinished_source: str = "",
        build_worktree_engine: Callable[[str], IDeploymentEngine] | None = None,
        get_branch_source: Callable[[], str] | None = None,
        get_environment_name: Callable[[], str] | None = None,
        on_deploy_started: Callable[[str, str], None] | None = None,
        on_deploy_ended: Callable[[str, str, str | None, bool], None] | None = None,
        finish_notifier=None,
    ):
        super().__init__(name=name, source=source, failed_source=failed_source, unfinished_source=unfinished_source)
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
        self._on_deploy_started = on_deploy_started or (lambda *_: None)
        self._on_deploy_ended = on_deploy_ended or (lambda *_: None)
        self._finish_notifier = finish_notifier

    @ui_exposed
    @cli_exposed
    async def deploy(self) -> None:
        from agent.app.deployment.deploy_caller import _caller_session_id
        session_id = _caller_session_id.get()
        vault_data = await self._vault_data()  # before begin(): an error here must not leave a process that never ends
        process = self._process_manager.begin(self._process_name("Deploy"))
        self._attach_finish_callback(process, session_id)
        run = self._deploy_run("branch")
        lines = self._engine.stream_deploy([self.name], vault_data, env=self._env_name, phases=run)
        process.stream_from(self._serialised(lines, self._get_branch_source(), None, run))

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
        async with self._lock:  # a deploy that is still running decides first what that is
            engine = self._engine
            if engine.restart_rebuilds and self.unfinished_source:
                raise ValueError(
                    f"not restarted: the agent restarted during the deploy of {_source_label(self.unfinished_source)}, "
                    f"so it is unknown whether {self.name} runs that or {_source_label(self.source) or 'an earlier build'}, "
                    "and a restart would rebuild one of them; use deploy instead"
                )
            source, path = self._get_branch_source(), None  # also when the worktree folder is gone
            if self._source_path and self._build_worktree_engine and os.path.isdir(self._source_path):
                source, path = self.source, self._source_path
                engine = self._build_worktree_engine(path)
                if os.path.isfile(os.path.join(path, "MOVED.txt")):
                    # Folder handed off: reuse existing work_dir as-is; don't rsync the hollow folder.
                    engine._skip_sync = True
            vault_data = await self._vault_data(engine)
            if not engine.restart_rebuilds:
                return await engine.restart([self.name], vault_data, env=self._env_name)
            ok = False
            self._on_deploy_started(self.name, source)
            try:
                result = await engine.restart([self.name], vault_data, env=self._env_name)
                ok = not result.get("returncode")
                return result
            finally:
                self._on_deploy_ended(self.name, source, path, ok)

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

    def _deploy_run(self, source: str) -> SpanRun | None:
        """The deploy's own trace 'deploy <service>' (trace.kind=deploy), linked to the request that started
        it; the engine reports its steps into it. None when tracing is off."""
        if not tracing_enabled():
            return None
        return SpanRun(f"deploy {self.name}", "deploy", {
            "deploy.service": self.name, "deploy.env": self._get_environment_name(), "deploy.source": source})

    def _serialised(self, lines, source: str, path: str | None, run: SpanRun | None = None):
        """Run a deploy stream under the service lock and record how it ended (a deploy cancelled
        while it still waits for a lock changed nothing and is not recorded).
        run: the deploy's trace (waits for the locks are its wait_lock steps); ended when the stream ends."""
        async def _recorded():
            ok = False
            self._on_deploy_started(self.name, source)
            try:
                async for line in lines:
                    yield line
                ok = True
            finally:
                self._on_deploy_ended(self.name, source, path, ok)

        async def _gen():
            deploy_run = run  # ended once (rebound below)
            error: BaseException | None = None
            try:
                if self._lock.locked():
                    if deploy_run is not None:
                        deploy_run.start("wait_lock")
                    yield f"Waiting for another deploy of {self.name} to finish..."
                async with self._lock:
                    if deploy_run is not None:
                        deploy_run.end_phase()
                    if self._deploy_lock is not None:
                        if self._deploy_lock.locked():
                            if deploy_run is not None:
                                deploy_run.start("wait_lock")
                            yield "Waiting for another deploy of this environment to finish..."
                        async with self._deploy_lock:
                            if deploy_run is not None:
                                deploy_run.end_phase()
                            async for line in _recorded():
                                yield line
                    else:
                        async for line in _recorded():
                            yield line
            except GeneratorExit:  # closed before its end (the process was dropped)
                if deploy_run is not None:
                    deploy_run.set_attributes({"cancelled": True})
                    deploy_run.end()
                    deploy_run = None
                raise
            except BaseException as e:
                error = e
                raise
            finally:
                if deploy_run is not None:
                    deploy_run.set_attributes({"deploy.ok": error is None})
                    deploy_run.end(error)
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
        vault_data = await self._vault_data(engine)
        name = self._process_name("Deploy") + worktree_process_suffix(session_id)
        process = self._process_manager.begin(name)
        self._attach_finish_callback(process, session_id)
        for note in notes or []:
            process.output_lines.append(note)
        run = self._deploy_run("worktree")
        lines = engine.stream_deploy([self.name], vault_data, env=self._env_name, phases=run)
        process.stream_from(self._serialised(lines, WORKTREE_SOURCE_PREFIX + session_id, path, run))
        return name
