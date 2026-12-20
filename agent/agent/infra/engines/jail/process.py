"""A JailHandle for engines that run the jail as a direct child of this process (none, fence)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal

from agent.infra.jail.cgroup import JailCgroup

logger = logging.getLogger(__name__)


class ProcessHandle:
    """An asyncio subprocess plus its own cgroup (pids.max, OOM accounting, kill-the-tree).

    The cgroup is removed (and anything left in it killed) when the process exits or the handle
    is closed, so daemonized children never outlive the jail.

    ``own_group``: the process leads its own process group (start_new_session). Then kill and
    exit also SIGKILL that group: without a cgroup (no delegation, e.g. a CLI run), killing only
    Fence would leave the sandbox running, because bwrap's --die-with-parent watches Fence's
    ``sh`` wrapper, not Fence.
    """

    def __init__(self, jail_id: str, proc: asyncio.subprocess.Process, cgroup: JailCgroup,
                 cleanup=None, own_group: bool = False) -> None:
        self.jail_id = jail_id
        self._proc = proc
        self._cgroup = cgroup
        self.cgroup: str | None = cgroup.path
        self.pid: int = proc.pid
        self.stderr = proc.stderr
        self._cleanup = cleanup
        self._own_group = own_group
        self.final_oom_kills = 0  # memory.events oom_kill, read just before the cgroup is removed
        self._reaped = asyncio.ensure_future(self._reap())

    @property
    def returncode(self) -> int | None:
        return self._proc.returncode

    async def wait(self) -> int:
        return await asyncio.shield(self._reaped)

    def send_signal(self, sig: int) -> None:
        if self._proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self._proc.send_signal(sig)

    def terminate(self) -> None:
        self.send_signal(signal.SIGTERM)

    def kill(self) -> None:
        self.send_signal(signal.SIGKILL)
        self._kill_group()
        if self.cgroup:
            with contextlib.suppress(OSError):
                with open(os.path.join(self.cgroup, "cgroup.kill"), "w") as f:
                    f.write("1")

    def close(self) -> None:
        if self._proc.returncode is None:
            self.kill()

    async def _reap(self) -> int:
        code = await self._proc.wait()
        self._kill_group()
        self.final_oom_kills = self._cgroup.oom_kills()
        await self._cgroup.destroy()
        if self._cleanup is not None:
            with contextlib.suppress(Exception):
                self._cleanup()
        return code

    def _kill_group(self) -> None:
        if self._own_group:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.pid, signal.SIGKILL)
