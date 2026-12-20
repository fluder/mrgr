from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable, Coroutine, Optional

logger = logging.getLogger(__name__)


class Debouncer:
    """Run an async function once per burst of calls to it.

    leading=False (debounce): each call restarts a `delay` wait; the function runs when the
        wait ends without another call.
    leading=True (throttle): a call runs it right away when its last run started `delay` or
        more ago; calls within that interval are collapsed into one run at its end.

    Runs never overlap and a started run is never cancelled: calls during a run make exactly
    one more run after it. A failing run is logged, not raised.

        self._schedule_refresh = Debouncer(self.refresh, 0.3, spawn=self.create_task)
        self._schedule_refresh()  # from every file event

    spawn: starts the background task (e.g. Observable.create_task, so it is cancelled with
        its owner); default asyncio.create_task.
    """

    def __init__(self, fn: Callable[[], Awaitable[object]], delay: float, *, leading: bool = False,
                 spawn: Callable[[Coroutine], asyncio.Task] = asyncio.create_task) -> None:
        self._fn = fn
        self._delay = delay
        self._leading = leading
        self._spawn = spawn
        self._waiting: Optional[asyncio.Task] = None
        self._running = False
        self._again = False
        self._last_start: Optional[float] = None

    def __call__(self) -> None:
        if self._leading:
            if self._waiting is not None and not self._waiting.done():
                return  # a run is already due at the end of the interval
            now = asyncio.get_running_loop().time()
            wait = 0.0 if self._last_start is None else max(0.0, self._last_start + self._delay - now)
        else:
            self.cancel()
            wait = self._delay
        self._waiting = self._spawn(self._run(wait))

    def cancel(self) -> None:
        """Drop a pending run (one already running goes on)."""
        if self._waiting is not None and not self._waiting.done():
            self._waiting.cancel()
        self._waiting = None

    async def _run(self, wait: float) -> None:
        if wait > 0:
            await asyncio.sleep(wait)
        # Past the wait: later calls schedule another run instead of cancelling this one.
        self._waiting = None
        if self._running:
            self._again = True  # the run in progress goes again when it ends
            return
        self._running = True
        try:
            while True:
                self._again = False
                self._last_start = asyncio.get_running_loop().time()
                try:
                    await self._fn()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("debounced %s failed", getattr(self._fn, "__qualname__", self._fn))
                if not self._again:
                    break
        finally:
            self._running = False


class SingleFlight:
    """Run an async function for many concurrent callers: at most one run at a time and at most
    one waiting behind it. A call returns when a run that started after the call ended, so a
    caller sees everything it wrote before calling.

      * nothing runs: the call starts a run and awaits it
      * a run is in progress: the call joins the next run (one for all callers meanwhile)

    The runs go on in their own task (spawn): cancelling a caller only stops its waiting.
    A failing run raises its error to the callers of that run only; the next run starts anyway.
    When the runner task itself is cancelled (its owner ends), waiting callers get CancelledError
    and the waiting run is dropped (no task is left behind).

    start() is the same without waiting ("run again"): it starts a run, or during a run makes
    exactly one more run after it (all calls and start()s meanwhile share that one). A failing
    run that a start() asked for is logged.

        self._refresh = SingleFlight(self._refresh_once, spawn=self.create_task)
        await self._refresh()
        self._refresh.start()  # from an event: nobody waits
    """

    def __init__(self, fn: Callable[[], Awaitable[object]], *,
                 spawn: Callable[[Coroutine], asyncio.Task] = asyncio.create_task) -> None:
        self._fn = fn
        self._spawn = spawn
        self._runner: Optional[asyncio.Task] = None
        self._next: Optional[asyncio.Future] = None  # the run the next callers join
        self._log_next = False  # a start() asked for that run: log its failure

    @property
    def running(self) -> bool:
        return self._runner is not None and not self._runner.done()

    async def __call__(self) -> None:
        await asyncio.shield(self._join())

    def start(self) -> None:
        """Start a run, or one more after the current one (see the class doc); does not wait."""
        self._join()
        self._log_next = True

    def _join(self) -> asyncio.Future:
        """The run a call made now gets (started if nothing runs)."""
        if self._next is None:
            self._next = asyncio.get_running_loop().create_future()
            # Read the error even when every caller went away (no "never retrieved" warning).
            self._next.add_done_callback(lambda f: f.cancelled() or f.exception())
        run = self._next
        if not self.running:
            self._runner = self._spawn(self._drive())
        return run

    async def _drive(self) -> None:
        run: Optional[asyncio.Future] = None
        try:
            while self._next is not None:
                run, self._next = self._next, None
                log, self._log_next = self._log_next, False
                try:
                    await self._fn()
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    if log:
                        logger.exception("%s failed", getattr(self._fn, "__qualname__", self._fn))
                    run.set_exception(e)
                else:
                    run.set_result(None)
                run = None
        finally:
            for f in (run, self._next):
                if f is not None and not f.done():
                    f.cancel()
            self._next = None
            self._log_next = False
