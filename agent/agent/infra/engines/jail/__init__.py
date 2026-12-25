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

import asyncio
import logging
import os
import socket
import uuid
from dataclasses import dataclass

from agent.shared.interfaces.jail_engine import IJailEngine, JailError, JailSpec

logger = logging.getLogger(__name__)

__all__ = ["JailError", "JailSpec", "get_engine", "enabled", "browser_jails", "new_jail_id",
           "connect_port", "enter", "recheck"]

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
_usable: set[str] = set()                          # engines whose last check passed
_RECHECK_TIMEOUT = 3.0                             # after a failed start: the user is waiting


@dataclass
class _Check:
    task: asyncio.Task[str | None]
    waiters: int = 0


_checks: dict[str, _Check] = {}                    # checks running now, shared by their callers


def _classes() -> dict[str, type[IJailEngine]]:
    if not _ENGINES:
        from agent.infra.engines.jail.fence.engine import FenceEngine
        from agent.infra.engines.jail.none.engine import NoneJailEngine
        from agent.infra.engines.jail.nsjail.engine import NsjailEngine
        _ENGINES.update({c.name: c for c in (NsjailEngine, FenceEngine, NoneJailEngine)})
    return _ENGINES


def engine_name() -> str:
    return (os.getenv("MRGR_JAIL_ENGINE") or "none").strip().lower()


async def check(name: str, *, fresh: bool = False) -> str | None:
    """None if engine ``name`` can run here, else the reason it can't. A pass is kept (``fresh``
    checks again), a failure never is: once the host is fixed, the next start works."""
    if name in _usable and not fresh:
        return None
    running = _checks.get(name)
    if running is None:
        running = _checks[name] = _Check(asyncio.create_task(_probe(name)))
    running.waiters += 1
    try:
        reason = await asyncio.shield(running.task)
    finally:
        running.waiters -= 1
        if not running.waiters and _checks.get(name) is running:
            del _checks[name]
            running.task.cancel()  # nobody waits any more (nothing to cancel when it is through)
    if reason is None:
        _usable.add(name)
    else:
        _usable.discard(name)
    return reason


async def _probe(name: str) -> str | None:
    """A check that breaks says so as the engine's reason: it must not stop whoever asked."""
    try:
        return await _classes()[name].probe()
    except Exception as e:
        logger.warning("jail engine %s: the check failed", name, exc_info=True)
        return f"The check failed: {e}"


async def recheck(name: str) -> str | None:
    """After a jail of engine ``name`` failed to start: why the engine can't run here (any more).
    None if it can, or if the check takes too long: then the start's own error is the one to show."""
    _usable.discard(name)
    try:
        async with asyncio.timeout(_RECHECK_TIMEOUT):
            reason = await check(name, fresh=True)
    except TimeoutError:
        return None
    return _cant_run(name, reason) if reason else None


def _cant_run(name: str, reason: str) -> str:
    return f"Sandbox engine {name!r} can't run here: {reason}"


async def resolve(name: str, known: dict[str, str | None] | None = None) -> type[IJailEngine]:
    """The engine a choice stands for; raises JailError if it can't run here. ``known``: results of
    ``check`` for all engines, used instead of checking again."""
    async def result(engine: str) -> str | None:
        return await check(engine) if known is None else known[engine]

    classes = _classes()
    if name == "auto":
        reasons: dict[str, str | None] = {}
        for candidate in ("nsjail", "fence"):
            reasons[candidate] = await result(candidate)
            if reasons[candidate] is None:
                return classes[candidate]
        raise JailError("Sandbox engine 'auto' can't run here. "
                        + " ".join(f"{candidate}: {reason}" for candidate, reason in reasons.items()))
    cls = classes.get(name)
    if cls is None:
        raise JailError(f"unknown MRGR_JAIL_ENGINE {name!r} (expected one of: auto, {', '.join(classes)})")
    reason = await result(name)
    if reason:
        raise JailError(_cant_run(name, reason))
    return cls


async def get_engine() -> IJailEngine:
    """The jail engine (for agents, logins and browsers alike); raises JailError if it can't run here."""
    cls = await resolve(engine_name())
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


async def _owner(jail_id: str) -> IJailEngine:
    from agent.infra.engines.jail.fence.engine import FenceEngine
    if FenceEngine().owns(jail_id):
        return _instances.setdefault("fence", FenceEngine())
    if engine_name() == "none":
        return await get_engine()
    from agent.infra.engines.jail.nsjail.engine import NsjailEngine
    return _instances.setdefault("nsjail", NsjailEngine())


async def connect_port(jail_id: str, port: int) -> socket.socket:
    """A socket to 127.0.0.1:<port> inside jail ``jail_id``, whichever engine runs it."""
    return await (await _owner(jail_id)).connect_port(jail_id, port)


async def enter(jail_id: str, fds: tuple[int, int, int], label: str):
    engine = await _owner(jail_id)
    if engine.capabilities.enter == "sibling":  # starts a jail of its own
        reason = await check(engine.name)
        if reason:
            raise JailError(_cant_run(engine.name, reason))
    return await engine.enter(jail_id, fds, label)


def cleanup_stale() -> None:
    from agent.infra.jail import cgroup
    cgroup.cleanup_stale()  # agent process trees left by a previous mrgr-agent
    from agent.infra.engines.jail.fence.engine import FenceEngine
    FenceEngine().cleanup_stale()

