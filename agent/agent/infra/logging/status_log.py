"""Every 5 seconds, one INFO line with how many long-lived objects the agent holds in memory
(projects, repositories, sessions, browsers, terminals, file watchers, tasks) plus process
numbers (fds, inotify instances, threads) -- to see what grows and never shrinks.

Counts only: no jj or other IO besides /proc, and it never raises.
Objects are counted by kind with `track(obj, kind)` (weak references: a count includes
objects that are unreachable but not collected yet, which is itself a leak hint).
"""
from __future__ import annotations

import asyncio
import collections
import os
import threading
import weakref

import logging

logger = logging.getLogger("agent.status")

_INTERVAL = 5.0
_tracked: dict[str, "weakref.WeakValueDictionary[int, object]"] = {}
# Live watch_path loops by kind (watching / waiting to retry after an error).
watchers: collections.Counter = collections.Counter()


def track(obj: object, kind: str) -> None:
    try:
        _tracked.setdefault(kind, weakref.WeakValueDictionary())[id(obj)] = obj
    except Exception:  # never break the caller over a status counter
        pass


def _count(kind: str) -> int:
    d = _tracked.get(kind)
    return len(d) if d is not None else 0


def _sandbox_split() -> str:
    """Sandbox sessions by the kind of Sandbox that created them (tracked as 'sandbox_session.<kind>')."""
    counts = {k.split(".", 1)[1]: len(d) for k, d in list(_tracked.items()) if k.startswith("sandbox_session.") and len(d)}
    return ",".join(f"{k}:{n}" for k, n in sorted(counts.items()))


def _proc() -> str:
    fds = inotify = 0
    try:
        for name in os.listdir("/proc/self/fd"):
            fds += 1
            try:
                if os.readlink(f"/proc/self/fd/{name}") == "anon_inode:inotify":
                    inotify += 1
            except OSError:
                pass
    except OSError:
        return "fds=? inotify=?"
    return f"fds={fds} inotify={inotify}"


def _tasks() -> str:
    tasks = asyncio.all_tasks()
    names = collections.Counter()
    for t in tasks:
        coro = t.get_coro()
        names[getattr(coro, "__qualname__", None) or type(coro).__name__] += 1
    top = ",".join(f"{n}:{c}" for n, c in names.most_common(6))
    return f"tasks={len(tasks)}({top})"


def status_line() -> str:
    watch = ",".join(f"{k}:{v}" for k, v in sorted(watchers.items()) if v)
    parts = [
        f"projects={_count('project')}",
        f"sessions={_count('session')}",
        f"managed_repos={_count('managed_repo')}",
        f"branch_workspaces={_count('managed_workspace')}",
        f"worktrees={_count('managed_worktree')}",
        f"physical_repos={_count('physical_repo')}",
        f"jj_repos={_count('jj_repo')}",
        f"agent_sessions={_count('agent_session')}",
        f"browsers={_count('browser')}",
        f"terminals={_count('terminal')}",
        f"sandbox_sessions={_count('sandbox_session')}({_sandbox_split()})",
        f"watchers={sum(watchers.values())}({watch})",
        _tasks(),
        _proc(),
        f"threads={threading.active_count()}",
    ]
    return "status: " + " ".join(parts)


async def run() -> None:
    while True:
        try:
            logger.info(status_line())
        except Exception as e:  # never stop or raise: this is only a log line
            logger.info("status: failed: %r", e)
        await asyncio.sleep(_INTERVAL)
