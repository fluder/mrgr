"""
One cgroup per agent process (and everything it spawns), under the delegated subtree the entrypoint
prepares (``MRGR_JAIL_CGROUP`` = ``…/mrgr/jails``; see agent/docker/entrypoint.sh).

- No memory limit: the container limit is the only OOM trigger, and with ``memory.oom.group=0``
  the kernel kills a single process, the one with the highest ``oom_score``.
- Agent processes get ``oom_score_adj`` raised by 300 over the core's (capped at 1000), so a
  container OOM picks an agent or one of its commands, never mrgr-agent or supervisord. Relative,
  because kubelet already sets a value for the whole pod (640 for this burstable pod) and an
  unprivileged process can only raise it.
- ``memory.events`` → ``oom_kill`` counts kills of processes in this cgroup, even when the OOM was
  triggered by the container limit, so the notice reaches the right session.
- ``pids.max`` stops a fork bomb in one session from exhausting the pod's PID table.

Without a writable cgroup root (local dev, non-privileged pod) only the oom_score_adj part applies.
"""

import asyncio
import logging
import os
import uuid

logger = logging.getLogger(__name__)

AGENT_OOM_SCORE_BOOST = 300
_PIDS_MAX = os.getenv("MRGR_JAIL_PIDS_MAX", "4096")
_POLL_INTERVAL = 2.0  # seconds between memory.events reads


def _root() -> str | None:
    root = os.getenv("MRGR_JAIL_CGROUP")
    if root and os.path.isdir(root) and os.access(os.path.join(root, "cgroup.procs"), os.W_OK):
        return root
    return None


def _write(path: str, value: str) -> None:
    with open(path, "w") as f:
        f.write(value)


def _read_events(path: str) -> dict[str, int]:
    try:
        with open(os.path.join(path, "memory.events")) as f:
            return {k: int(v) for k, v in (line.split() for line in f if line.strip())}
    except (OSError, ValueError):
        return {}


class JailCgroup:
    """A cgroup for one agent process tree; ``path`` is None when cgroups aren't available."""

    def __init__(self, name: str) -> None:
        self.path: str | None = None
        self._owned = True
        root = _root()
        if root is None:
            return
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)[:80] or "agent"
        path = os.path.join(root, f"{safe}-{uuid.uuid4().hex[:8]}")
        try:
            os.mkdir(path)
            _write(os.path.join(path, "memory.oom.group"), "0")
            try:
                _write(os.path.join(path, "pids.max"), _PIDS_MAX)
            except OSError:
                logger.warning("jail cgroup %s: can't set pids.max", path, exc_info=True)
        except OSError:
            logger.warning("jail cgroup: can't create %s; running without one", path, exc_info=True)
            return
        self.path = path

    @classmethod
    def attach(cls, path: str | None) -> "JailCgroup":
        """Read-only view of a cgroup someone else owns (the jail launcher): OOM watching only."""
        c = cls.__new__(cls)
        c.path = path if path and os.path.isdir(path) else None
        c._owned = False
        return c

    def wrap(self, argv: list[str]) -> list[str]:
        """Command that joins this cgroup and raises its oom_score_adj before exec'ing ``argv``."""
        script = (
            f'a=$(( $(cat /proc/self/oom_score_adj) + {AGENT_OOM_SCORE_BOOST} )); [ "$a" -gt 1000 ] && a=1000\n'
            'echo "$a" > /proc/self/oom_score_adj || exit 111\n'
        )
        if self.path:
            script = 'echo $$ > "$0/cgroup.procs" || exit 112\n' + script
        script += 'exec "$@"'
        return ["/bin/sh", "-c", script, self.path or "-", *argv]

    def oom_kills(self) -> int:
        return _read_events(self.path).get("oom_kill", 0) if self.path else 0

    def memory_current(self) -> int | None:
        if not self.path:
            return None
        try:
            with open(os.path.join(self.path, "memory.current")) as f:
                return int(f.read())
        except (OSError, ValueError):
            return None

    async def watch_oom(self, on_kill) -> None:
        """Call ``on_kill(new_kills)`` whenever ``oom_kill`` grows; runs until cancelled."""
        if not self.path:
            return
        seen = self.oom_kills()
        while True:
            await asyncio.sleep(_POLL_INTERVAL)
            now = self.oom_kills()
            if now > seen:
                try:
                    on_kill(now - seen)
                except Exception:
                    logger.exception("jail cgroup %s: oom callback failed", self.path)
                seen = now

    async def destroy(self) -> None:
        """Kill whatever is left in the cgroup and remove it."""
        path, self.path = self.path, None
        if not path or not self._owned:
            return
        try:
            _write(os.path.join(path, "cgroup.kill"), "1")
        except OSError:
            pass
        for _ in range(50):
            try:
                os.rmdir(path)
                return
            except FileNotFoundError:
                return
            except OSError:
                await asyncio.sleep(0.1)
        logger.warning("jail cgroup %s: still busy, left behind", path)


def cleanup_stale() -> None:
    """Remove jail cgroups left behind by a previous mrgr-agent (called at startup)."""
    root = _root()
    if root is None:
        return
    for name in os.listdir(root):
        path = os.path.join(root, name)
        if not os.path.isdir(path):
            continue
        try:
            _write(os.path.join(path, "cgroup.kill"), "1")
        except OSError:
            pass
        try:
            os.rmdir(path)
        except OSError:
            logger.info("jail cgroup %s: busy at startup, left", path)
