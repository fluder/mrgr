"""
Jail engine selection.

``MRGR_JAIL_ENGINE`` = ``auto | nsjail | fence | none`` picks the one engine for every jail:
agents, their probe, login terminals, inspection shells and browsers. Settings → Sandbox can
override it at runtime (agent.app.jail_settings).

- An explicitly chosen engine that can't run here is an error, never a silent fallback.
- ``auto`` takes the first engine whose probe passes (nsjail, fence); ``none`` is never picked
  automatically. Unset means ``none`` (local development).

Also jail-id dispatch for ``connect_port``/``enter``: a jail started by another process (the
login terminal's run shim) is still found. Which jail an agent session runs in is the app
layer's registry (agent.app.jails).
"""

from __future__ import annotations

import logging
import os
import socket
import uuid

from agent.shared.interfaces.jail_engine import IJailEngine, JailError, JailSpec

logger = logging.getLogger(__name__)

__all__ = ["JailError", "JailSpec", "get_engine", "enabled", "browser_jails", "new_jail_id",
           "connect_port", "enter"]

_ENGINES: dict[str, type[IJailEngine]] = {}
# The container's defaults (Dockerfile / deployment env); the settings UI overrides them at runtime.
ENV_DEFAULT = os.getenv("MRGR_JAIL_ENGINE") or "none"
CHOICES = ("auto", "nsjail", "fence", "none")


def set_override(engine: str | None) -> None:
    """Runtime override from the settings UI (None/"" = the container default). Written to this
    process's environment, so child processes (the login terminal's run shim) follow it too."""
    value = (engine or "").strip().lower() or ENV_DEFAULT
    if value not in CHOICES:
        raise JailError(f"unknown jail engine {value!r} (expected one of: {', '.join(CHOICES)})")
    os.environ["MRGR_JAIL_ENGINE"] = value


def classes() -> dict[str, type[IJailEngine]]:
    return dict(_classes())
_instances: dict[str, IJailEngine] = {}


def _classes() -> dict[str, type[IJailEngine]]:
    if not _ENGINES:
        from agent.infra.engines.jail.fence.engine import FenceEngine
        from agent.infra.engines.jail.none.engine import NoneJailEngine
        from agent.infra.engines.jail.nsjail.engine import NsjailEngine
        _ENGINES.update({c.name: c for c in (NsjailEngine, FenceEngine, NoneJailEngine)})
    return _ENGINES


def engine_name() -> str:
    return (os.getenv("MRGR_JAIL_ENGINE") or "none").strip().lower()


def _resolve(name: str) -> type[IJailEngine]:
    classes = _classes()
    if name == "auto":
        for candidate in ("nsjail", "fence"):
            if classes[candidate].probe() is None:
                return classes[candidate]
        raise JailError("MRGR_JAIL_ENGINE=auto: no jail engine can run here "
                        f"(nsjail: {classes['nsjail'].probe()}; fence: {classes['fence'].probe()})")
    cls = classes.get(name)
    if cls is None:
        raise JailError(f"unknown MRGR_JAIL_ENGINE {name!r} (expected one of: auto, {', '.join(classes)})")
    return cls


def get_engine() -> IJailEngine:
    """The jail engine (for agents, logins and browsers alike); raises JailError if it can't run here."""
    cls = _resolve(engine_name())
    reason = cls.probe()
    if reason:
        raise JailError(f"Sandbox engine {cls.name!r} (MRGR_JAIL_ENGINE) can't run here: {reason}. "
                        "Fix that, choose another engine in Settings → Sandbox, or set MRGR_JAIL_ENGINE=none.")
    inst = _instances.get(cls.name)
    if inst is None:
        inst = _instances[cls.name] = cls()
    return inst


def enabled() -> bool:
    """Whether processes are jailed at all (any engine but ``none``)."""
    return engine_name() != "none"


def browser_jails() -> bool:
    """Browsers run in jails (agent.infra.browser.jailed) of the same engine."""
    return enabled()


def new_jail_id(name: str) -> str:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in (name or "jail"))[:60].lstrip("._-")
    return f"{safe or 'jail'}-{uuid.uuid4().hex[:8]}"


def _owner(jail_id: str) -> IJailEngine:
    from agent.infra.engines.jail.fence.engine import FenceEngine
    if FenceEngine().owns(jail_id):
        return _instances.setdefault("fence", FenceEngine())
    if engine_name() == "none":
        return get_engine()
    from agent.infra.engines.jail.nsjail.engine import NsjailEngine
    return _instances.setdefault("nsjail", NsjailEngine())


async def connect_port(jail_id: str, port: int) -> socket.socket:
    """A socket to 127.0.0.1:<port> inside jail ``jail_id``, whichever engine runs it."""
    return await _owner(jail_id).connect_port(jail_id, port)


async def enter(jail_id: str, fds: tuple[int, int, int], label: str):
    return await _owner(jail_id).enter(jail_id, fds, label)


def cleanup_stale() -> None:
    from agent.infra.jail import cgroup
    cgroup.cleanup_stale()  # agent process trees left by a previous mrgr-agent
    from agent.infra.engines.jail.fence.engine import FenceEngine
    FenceEngine().cleanup_stale()

