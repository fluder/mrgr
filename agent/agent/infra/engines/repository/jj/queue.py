"""Write queues of a jj-managed repository.

Each workspace and each worktree descriptor owns a WriteQueue (descriptor.queue). A job is one
write step to its commits or folder: a write method (base._writes: built on a trial, published
at its end), publishing a trial (integrate()), recording its folder before a write. One worker task per queue runs
its jobs one after another, in the order they were put; the caller awaits the job's result.
Writes to one owner thus run in arrival order and never overlap. Reads are not queued (they
read at an operation, see get_snapshot_view()). Jobs on different queues run side by side: jj
merges their operations.

- A job that started runs to its end even if its caller is cancelled meanwhile (a jj command
  is never cut off half way); a job whose caller is cancelled before it starts is skipped.
- A job that writes to several owners (another worktree, the workspace it lands into) needs
  their queues too (run_on()): it is put on the first one (in the queue order: worktrees by
  session id, then workspaces by branch) and, once it runs there, on the next, and so on; it
  runs once it is at the head of all of them. The fixed order keeps two such jobs from waiting
  for each other.
- A write made by a running job on a queue it already runs on runs right away (it is part of
  that job). Needing a queue that comes earlier in the order than one the job runs on raises
  (a bug: it could deadlock).
"""
from __future__ import annotations

import asyncio
import contextvars
import time
from collections import deque
from typing import Any, Awaitable, Callable, Iterable, Optional

from agent.log import repo_lock as logger

_LOG_MS = 200  # log a job only when it waited or ran longer

# The queues whose job the current task is running (a job's own writes don't queue again), and
# that task: a task spawned inside a job copies the context but is not part of the job.
_RUNNING: contextvars.ContextVar[tuple[Optional[asyncio.Task], frozenset]] = contextvars.ContextVar(
    "jj_write_queues", default=(None, frozenset()))


def _running() -> frozenset:
    """The queues whose job the current task runs (none in a task the job spawned)."""
    task, queues = _RUNNING.get()
    return queues if task is not None and task is asyncio.current_task() else frozenset()


def in_write_job() -> bool:
    """Whether the current task runs a write job (its jj calls are writes, or reads of a write)."""
    return bool(_running())


class _Job:
    def __init__(self, fn: Callable[[], Awaitable[Any]], running: frozenset, ctx: contextvars.Context) -> None:
        self.fn = fn
        self.running = running  # the queues the job runs on once started (this one included)
        self.ctx = ctx  # the caller's context (tracing spans follow the job)
        self.result: asyncio.Future = asyncio.get_running_loop().create_future()
        self.queued = time.monotonic()

    async def run(self) -> Any:
        _RUNNING.set((asyncio.current_task(), self.running))
        return await self.fn()


class WriteQueue:
    """The write jobs of one workspace or worktree, and the worker that runs them in turn.
    order: its place in the queue order, (0, session id) for a worktree, (1, branch) for a
    workspace."""

    def __init__(self, order: tuple[int, str]) -> None:
        self.order = order
        self.jobs: deque[_Job] = deque()
        self.worker: Optional[asyncio.Task] = None
        self.current: Optional[_Job] = None

    def __repr__(self) -> str:
        return f"WriteQueue({'worktree' if self.order[0] == 0 else 'workspace'} {self.order[1]})"

    @property
    def idle(self) -> bool:
        return self.current is None and not self.jobs

    @property
    def pending(self) -> int:
        """Jobs waiting, plus the one running."""
        return len(self.jobs) + (self.current is not None)

    async def run(self, fn: Callable[[], Awaitable[Any]]) -> Any:
        """Run fn() as a job on this queue; returns its result (raises its error)."""
        return await run_on([self], fn)

    async def run_if_idle(self, fn: Callable[[], Awaitable[Any]]) -> bool:
        """Run fn() as a job if the queue is idle (or the caller's job runs on it); never
        waits for other jobs. Returns whether it ran."""
        running = _running()
        if self in running:
            await fn()
            return True
        if not self.idle:
            return False
        # Idle: the job is first in line and starts at once (out of order is fine: no waiting).
        await self._put(_Job(fn, running | {self}, contextvars.copy_context()))
        return True

    async def _put(self, job: _Job) -> Any:
        self.jobs.append(job)
        if self.worker is None or self.worker.done():
            self.worker = asyncio.get_running_loop().create_task(self._work(), name=repr(self))
        return await job.result

    async def _work(self) -> None:
        while self.jobs:
            job = self.jobs.popleft()
            if job.result.done():  # its caller was cancelled before it started
                continue
            self.current = job
            started = time.monotonic()
            task = asyncio.get_running_loop().create_task(job.run(), context=job.ctx)
            try:
                value = await asyncio.shield(task)
            except BaseException as e:  # noqa: BLE001 -- handed to the caller
                if isinstance(e, asyncio.CancelledError) and not task.done():
                    raise  # the worker itself is cancelled (loop shutdown)
                if not job.result.done():
                    job.result.set_exception(e)
                elif not isinstance(e, asyncio.CancelledError):
                    logger.warning("%r: a job whose caller left failed: %s", self, e)
            else:
                if not job.result.done():
                    job.result.set_result(value)
            finally:
                self.current = None
            wait, ran = (started - job.queued) * 1000, (time.monotonic() - started) * 1000
            if wait > _LOG_MS or ran > _LOG_MS:
                logger.info("timing: %r wait=%dms run=%dms left=%d", self, wait, ran, len(self.jobs))


async def run_on(queues: Iterable[WriteQueue], fn: Callable[[], Awaitable[Any]]) -> Any:
    """Run fn() as one job on all these queues (see the module doc); returns its result."""
    queues = list(queues)
    running = _running()
    need = sorted({q for q in queues if q not in running}, key=lambda q: q.order)
    if not need:
        return await fn()  # part of the job already running on them
    if running and max(q.order for q in running) > need[0].order:
        raise RuntimeError(f"{need[0]!r} needed by a job running on "
                           f"{max(running, key=lambda q: q.order)!r}: give every queue the write needs at once")
    first = need[0]
    # On the first queue it needs; from there on the next (run_on() again, inside the job).
    return await first._put(_Job(lambda: run_on(queues, fn), running | {first}, contextvars.copy_context()))
