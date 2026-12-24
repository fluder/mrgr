"""Blocks of the event loop as trace roots: a span 'loop blocked' (trace.kind=loop) for every time the loop
did not run for _THRESHOLD or longer, with the place in the code that held it. Only when tracing is on.

run() beats on the loop; a thread takes the stack of the loop's thread while the beat is late and writes the
span once it is back. The start is the last beat before the block, so a block shows up to one beat too long.

  block.ms, block.cpu_ms        length, and the CPU time of the loop's thread in it
  block.watcher_late_ms         how late the watching thread itself ran: high when the whole process stood
                                still or one call kept the GIL, about 0 when only the loop was blocked
  block.place, block.function   innermost frame of our own code, the wrapper of @traced only if there is no
                                other (missing: there was none of ours on the loop)
  block.library                 the library frame the loop was in, if it was not our own
  block.stack                   our own frames, innermost first (library frames if there is none of ours)
  block.samples                 stacks taken; with different places the most frequent one is shown
  block.dropped                 blocks before this one left out by the limit per minute
"""
from __future__ import annotations

import asyncio
import collections
import logging
import sys
import threading
import time
from types import FrameType
from typing import NamedTuple, Optional

from opentelemetry import context as otel_context
from opentelemetry import trace

from common.tracing import tracing_requested

logger = logging.getLogger(__name__)
_tracer = trace.get_tracer("mrgr")

_THRESHOLD = 0.1
_BEAT = 0.025
_LOOK = 0.05  # how often the thread looks at the beat
_SPANS_PER_MINUTE = 30
_STACK_FRAMES = 6
_OWN_PACKAGES = {"agent", "common", "api_interface"}


class _Stack(NamedTuple):
    own: Optional[tuple[str, str]]  # place, function
    library: Optional[str]
    frames: tuple[str, ...]


class _Block(NamedTuple):
    start: float
    end: float
    cpu: float
    samples: list[_Stack]


async def run() -> None:
    if not tracing_requested():
        return
    watch = _LoopWatch(asyncio.get_running_loop())
    threading.Thread(target=watch.watch, name="loop-watch", daemon=True).start()
    watch.beat()
    try:
        await asyncio.Event().wait()  # until cancelled
    finally:
        watch.stopped.set()


class _LoopWatch:
    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self.stopped = threading.Event()
        self._loop = loop
        self._thread_id = threading.get_ident()
        self._last = time.monotonic()
        self._cpu = time.thread_time()
        self._samples: list[_Stack] = []
        self._blocks: collections.deque[_Block] = collections.deque()
        self._minute = 0.0  # start of the minute the limit counts in
        self._written = 0
        self._dropped = 0

    def beat(self) -> None:
        if self.stopped.is_set():
            return
        now, cpu = time.monotonic(), time.thread_time()
        if now - self._last >= _THRESHOLD:
            self._blocks.append(_Block(self._last, now, cpu - self._cpu, self._samples))
        if self._samples:
            self._samples = []
        self._last, self._cpu = now, cpu
        self._loop.call_later(_BEAT, self.beat)

    def watch(self) -> None:
        looked, late = time.monotonic(), 0.0
        while not self.stopped.wait(_LOOK):
            try:
                now = time.monotonic()
                late = max(late, now - looked - _LOOK)
                looked = now
                self._sample(now)
                if self._blocks:
                    while self._blocks:
                        self._write(self._blocks.popleft(), late)
                    late = 0.0
                elif now - self._last < 2 * _BEAT:
                    late = 0.0
            except Exception:
                logger.exception("loop watch failed")

    def _sample(self, now: float) -> None:
        last, samples = self._last, self._samples
        if now - last < 2 * _BEAT:
            return
        stack = _stack(sys._current_frames().get(self._thread_id))
        if self._last == last:  # still the same block
            samples.append(stack)

    def _write(self, block: _Block, late: float) -> None:
        if block.end - self._minute >= 60:
            self._minute, self._written = block.end, 0
        if self._written >= _SPANS_PER_MINUTE:
            self._dropped += 1
            return
        self._written += 1
        attributes = {"trace.kind": "loop", "block.ms": round((block.end - block.start) * 1000),
                      "block.cpu_ms": round(block.cpu * 1000), "block.watcher_late_ms": round(late * 1000),
                      "block.samples": len(block.samples)}
        if self._dropped:
            attributes["block.dropped"] = self._dropped
            self._dropped = 0
        if block.samples:
            top = collections.Counter(s.own or s.library for s in block.samples).most_common(1)[0][0]
            stack = next(s for s in block.samples if (s.own or s.library) == top)
            if stack.own:
                attributes["block.place"], attributes["block.function"] = stack.own
            if stack.library:
                attributes["block.library"] = stack.library
            attributes["block.stack"] = stack.frames
        to_epoch = time.time() - time.monotonic()
        span = _tracer.start_span("loop blocked", context=otel_context.Context(), attributes=attributes,
                                  start_time=int((block.start + to_epoch) * 1e9))
        span.end(int((block.end + to_epoch) * 1e9))


def _stack(frame: Optional[FrameType]) -> _Stack:
    """Names and line numbers only. Ends at the loop itself: below it is the start of the process."""
    own: list[tuple[str, str]] = []
    library: list[tuple[str, str]] = []
    inner = None  # the library frame the loop is in
    place = None  # the innermost own frame that is not the wrapper of @traced
    while frame is not None:
        module = frame.f_globals.get("__name__") or "?"
        if module == "asyncio.base_events" and frame.f_code.co_name == "_run_once":
            break
        entry = (_place(module, frame), frame.f_code.co_qualname)
        if module.partition(".")[0] not in _OWN_PACKAGES:
            if not own and not library:
                inner = " ".join(entry)
            library.append(entry)
        elif module != "common.tracing" or not own:  # the wrappers of @traced only when they are what runs
            own.append(entry)
            if place is None and module != "common.tracing":
                place = entry
        frame = frame.f_back
    return _Stack(place or (own[0] if own else None), inner, tuple(" ".join(e) for e in (own or library)[:_STACK_FRAMES]))


def _place(module: str, frame: FrameType) -> str:
    """'<package>/<file>.py:<line>', from the module's name so that no path of the machine is in it."""
    file = frame.f_code.co_filename.rpartition("/")[2]
    parts = module.split(".")
    if file != "__init__.py":
        parts.pop()
    return f"{'/'.join([*parts, file])}:{frame.f_lineno}"
