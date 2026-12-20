"""Start a jail command as a child of this process, in its own cgroup (none and fence engines)."""

from __future__ import annotations

import asyncio

from agent.infra.engines.jail.process import ProcessHandle
from agent.infra.jail.cgroup import JailCgroup


async def spawn_piped(jail_id: str, argv: list[str], *, cwd: str, env: dict[str, str], limit: int,
                      cleanup=None) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, ProcessHandle]:
    cgroup = JailCgroup(jail_id)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cgroup.wrap(argv), cwd=cwd, env=env, limit=limit, start_new_session=True,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
    except BaseException:
        await cgroup.destroy()
        raise
    assert proc.stdout is not None and proc.stdin is not None
    return proc.stdout, proc.stdin, ProcessHandle(jail_id, proc, cgroup, cleanup, own_group=True)


async def spawn_on_fds(jail_id: str, argv: list[str], fds: tuple[int, int, int], *, cwd: str,
                       env: dict[str, str], cleanup=None) -> ProcessHandle:
    """On a pty: stay in the caller's session, so the pty remains the controlling terminal."""
    cgroup = JailCgroup(jail_id)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cgroup.wrap(argv), cwd=cwd, env=env, stdin=fds[0], stdout=fds[1], stderr=fds[2],
        )
    except BaseException:
        await cgroup.destroy()
        raise
    return ProcessHandle(jail_id, proc, cgroup, cleanup)
