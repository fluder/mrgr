"""``none``: no jail (local development). Processes still get their own cgroup and OOM boost."""

from __future__ import annotations

import asyncio
import socket

from agent.infra.engines.jail.common.spawn import spawn_on_fds, spawn_piped
from agent.shared.interfaces.jail_engine import Capabilities, IJailEngine, JailSpec


class NoneJailEngine(IJailEngine):
    name = "none"
    capabilities = Capabilities(
        isolated=False, fs_model="none", domain_allowlist=False, private_range_block=False,
        per_path_sockets=False, port_access=True, enter="none", pid_isolation=False, browsers=False,
    )

    @classmethod
    async def probe(cls) -> str | None:
        return None

    async def spawn(self, spec: JailSpec, *, limit: int = 2 ** 16):
        return await spawn_piped(spec.jail_id, spec.argv, cwd=spec.cwd, env=spec.env, limit=limit)

    async def run_with_fds(self, spec: JailSpec, fds: tuple[int, int, int]):
        return await spawn_on_fds(spec.jail_id, spec.argv, fds, cwd=spec.cwd, env=spec.env)

    async def connect_port(self, jail_id: str, port: int) -> socket.socket:
        # Unjailed: everything shares the pod's localhost.
        loop = asyncio.get_running_loop()
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setblocking(False)
        try:
            await loop.sock_connect(s, ("127.0.0.1", port))
        except BaseException:
            s.close()
            raise
        return s
