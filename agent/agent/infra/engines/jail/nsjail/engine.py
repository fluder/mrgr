"""
``nsjail``: today's implementation. Jails are built by the root
launcher ``mrgr-jaild`` (agent.infra.jail.daemon); this engine is its client.

Kept as a backend package under agent/infra/jail/ (not moved): it will be deleted once Fence
has proven itself.
"""

from __future__ import annotations

import os
import socket

from agent.infra.jail import client
from agent.infra.jail.policy import JAIL_RPC_SOCKET
from agent.shared.interfaces.jail_engine import Capabilities, IJailEngine, JailError, JailSpec


def _wrap(e: client.JailError) -> JailError:
    return JailError(str(e))


class NsjailEngine(IJailEngine):
    name = "nsjail"
    capabilities = Capabilities(
        isolated=True, fs_model="allowlist", domain_allowlist=False, private_range_block=True,
        per_path_sockets=True, port_access=True, enter="same-jail", pid_isolation=True, browsers=True,
    )

    @classmethod
    def probe(cls) -> str | None:
        if not client.available():
            return (f"the jail launcher (mrgr-jaild) isn't running: no socket at {client.SOCKET_PATH}. "
                    "Run the container with --privileged.")
        return None

    def browser_root(self) -> str:
        return os.getenv("MRGR_BROWSER_JAIL_ROOT", "/run/mrgr/browser")

    def rpc_paths(self, spec: JailSpec):
        return None, f"unix:{JAIL_RPC_SOCKET}"  # default socket dir, bind-mounted at a fixed path

    async def spawn(self, spec: JailSpec, *, limit: int = 2 ** 16):
        try:
            return await client.spawn(
                spec.argv, cwd=spec.cwd, env=spec.env, home=spec.home, rpc_socket=spec.rpc_socket,
                name=spec.label or spec.jail_id, limit=limit, browser_dir=spec.browser_dir,
                opener_dir=spec.opener_dir, jail_id=spec.jail_id, hidden=spec.hidden,
            )
        except client.JailError as e:
            raise _wrap(e) from None

    async def run_with_fds(self, spec: JailSpec, fds: tuple[int, int, int]):
        try:
            return await client.run_with_fds(
                spec.argv, fds, cwd=spec.cwd, env=spec.env, home=spec.home, opener_dir=spec.opener_dir,
                tty=spec.tty, name=spec.label or "term", jail_id=spec.jail_id,
            )
        except client.JailError as e:
            raise _wrap(e) from None

    async def enter(self, jail_id: str, fds: tuple[int, int, int], label: str):
        try:
            return await client.enter_with_fds(jail_id, fds, label=label)
        except client.JailError as e:
            raise _wrap(e) from None

    async def connect_port(self, jail_id: str, port: int) -> socket.socket:
        try:
            return await client.connect_port(jail_id, port)
        except client.JailError as e:
            raise _wrap(e) from None

    def owns(self, jail_id: str) -> bool:
        return client.available()  # the launcher answers "no such jail" itself
