"""Locking, waiting and the cache of a key-value storage engine (see the interface's doc);
subclasses store the values (_load, _store, _remove) and the lists (_append, _read_lines, _remove_list)."""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import time
from abc import abstractmethod
from contextlib import asynccontextmanager
from typing import AsyncIterator, Callable, Iterable, Mapping, Optional

from pydantic import BaseModel
from pydantic_core import PydanticSerializationError

from agent.shared.interfaces.kv_storage_engine import BusyError, IKVHold, IKVStorageEngine, IKVTransaction, M

logger = logging.getLogger(__name__)

# (engine, task) of the lock the current task holds: a second one of the same engine is a bug.
_HELD: contextvars.ContextVar[tuple] = contextvars.ContextVar("kv_held", default=())


def _dump(value: BaseModel) -> str:
    try:
        return value.model_dump_json()
    except PydanticSerializationError:  # half a surrogate pair in a text: it becomes "?", the rest is kept
        text = json.dumps(value.model_dump(mode="json"), ensure_ascii=False, separators=(",", ":"))
        return text.encode(errors="replace").decode()


async def run_write(job: Callable[[], None], written: Callable[[], None]) -> None:
    """Run job (a write) in a thread, then written() unless it failed. The write is never left behind:
    a cancelled caller waits until it is done and gets its CancelledError then."""
    context = contextvars.copy_context()
    done = asyncio.get_running_loop().run_in_executor(None, context.run, job)
    cancelled: Optional[asyncio.CancelledError] = None
    while not done.done():
        try:
            await asyncio.wait([done])
        except asyncio.CancelledError as e:
            cancelled = e
    error = done.exception()
    if error is None:
        written()
    elif cancelled is None:
        raise error
    else:
        logger.error("kv: a write failed while its caller was cancelled", exc_info=error)
    if cancelled is not None:
        raise cancelled


class _Transaction(IKVTransaction):
    def __init__(self, models: Mapping[str, type[BaseModel]], raw: dict[str, Optional[str]]) -> None:
        self._models = dict(models)
        self._raw = raw  # as loaded (None: missing)
        self._values: dict[str, BaseModel] = {}
        self._deleted: set[str] = set()

    def __getitem__(self, key: str) -> BaseModel:
        if key not in self._models:
            raise KeyError(f"{key!r} is not locked")
        if key not in self._values:
            raw = None if key in self._deleted else self._raw.get(key)
            model = self._models[key]
            self._values[key] = model.model_validate_json(raw) if raw is not None else model()
        return self._values[key]

    def __setitem__(self, key: str, value: BaseModel) -> None:
        if key not in self._models:
            raise KeyError(f"{key!r} is not locked")
        self._deleted.discard(key)
        self._values[key] = value

    def delete(self, key: str) -> None:
        if key not in self._models:
            raise KeyError(f"{key!r} is not locked")
        self._values.pop(key, None)
        self._deleted.add(key)

    def exists(self, key: str) -> bool:
        return key not in self._deleted and (key in self._values or self._raw.get(key) is not None)

    def changes(self) -> dict[str, Optional[str]]:
        """{key: new raw value (None: delete)} of the keys that changed."""
        out: dict[str, Optional[str]] = {}
        for key in self._deleted:
            if self._raw.get(key) is not None:
                out[key] = None
        for key, value in self._values.items():
            raw = _dump(value)
            if raw != self._raw.get(key):
                out[key] = raw
        return out


class _Hold(IKVHold):
    def __init__(self, engine: "KVStorageEngine", key: str, value: BaseModel) -> None:
        self._engine = engine
        self._key = key
        self.value = value
        self._released = False
        self._writing = asyncio.Lock()  # one write at a time, and none under way at the release

    async def save(self) -> None:
        async with self._writing:
            self._check()
            await self._engine._put(self._key, _dump(self.value))

    async def delete(self) -> None:
        async with self._writing:
            self._check()
            self.value = type(self.value)()
            await self._engine._put(self._key, None)

    async def release(self) -> None:
        cancelled: Optional[asyncio.CancelledError] = None
        while True:
            try:
                await self._writing.acquire()
                break
            except asyncio.CancelledError as e:
                cancelled = e  # let the key go all the same: nobody else will
        try:
            if not self._released:
                self._released = True
                await self._engine._unhold(self._key)
        finally:
            self._writing.release()
        if cancelled is not None:
            raise cancelled

    def _check(self) -> None:
        if self._released:
            raise RuntimeError(f"kv: {self._key!r} is no longer held")


class KVStorageEngine(IKVStorageEngine):
    default_timeout = 60.0

    def __init__(self) -> None:
        self._cache: dict[str, Optional[str]] = {}  # key -> raw json (None: missing)
        self._locks: dict[str, asyncio.Lock] = {}
        self._held: set[str] = set()  # keys under a hold(), or about to be
        self._versions: dict[str, int] = {}
        self._changed: Optional[asyncio.Condition] = None

    def peek(self, key: str, model: type[M]) -> M:
        raw = self._raw_sync(key)
        return model.model_validate_json(raw) if raw is not None else model()

    def exists(self, key: str) -> bool:
        return self._raw_sync(key) is not None

    async def get(self, key: str, model: type[M]) -> M:
        if key not in self._cache:
            raw = await self._load(key)
            self._cache.setdefault(key, raw)  # one saved meanwhile is newer
        return self.peek(key, model)

    # -- lock ------------------------------------------------------------------------------------

    @asynccontextmanager
    async def lock(self, keys: Mapping[str, type[BaseModel]],
                   wait_for: Optional[Callable[[IKVTransaction], Optional[str]]] = None,
                   timeout: Optional[float] = None, sync: bool = False) -> AsyncIterator[IKVTransaction]:
        self._check_no_lock()
        order = sorted(keys)
        deadline = time.monotonic() + (self.default_timeout if timeout is None else timeout)
        while True:
            await self._acquire(order)
            try:
                tx = _Transaction(keys, {k: await self._cached(k) for k in order})
                waiting = wait_for(tx) if wait_for is not None else None
            except BaseException:
                self._release(order)
                raise
            if waiting is None:
                break
            seen = [self._versions.get(k, 0) for k in order]
            self._release(order)
            await self._wait_change(order, seen, deadline, waiting)
        token = _HELD.set((self, asyncio.current_task()))
        try:
            yield tx
            for key, raw in tx.changes().items():
                await self._write(key, raw, sync)
        finally:
            _HELD.reset(token)
            self._release(order)

    # -- hold ------------------------------------------------------------------------------------

    async def hold(self, key: str, model: type[M]) -> _Hold:
        lock = self._locks.get(key)
        if key in self._held or (lock is not None and lock.locked()):
            raise BusyError(f"busy: {key} is held or locked")
        self._held.add(key)
        try:
            await self._take(key)
        except BaseException:
            self._held.discard(key)
            raise
        try:
            await self._claim(key)
        except BaseException:
            await self._unhold(key)  # a cancelled one may have claimed it
            raise
        try:
            # Another process may have written it before we claimed it: read it fresh.
            self._cache.pop(key, None)
            raw = await self._cached(key)
            value = model.model_validate_json(raw) if raw is not None else model()
        except BaseException:
            await self._unhold(key)
            raise
        return _Hold(self, key, value)

    # -- lists -----------------------------------------------------------------------------------

    async def append(self, key: str, *items: BaseModel | list[str], sync: bool = False) -> None:
        lines = [[json.dumps(i.model_dump(mode="json"), ensure_ascii=False)] if isinstance(i, BaseModel) else i
                 for i in items]
        await self._take_list(key)
        try:
            await run_write(lambda: self._append(key, lines, sync), lambda: None)
        finally:
            self._release([key])

    async def read_all(self, key: str, model: type[M]) -> list[M]:
        def read() -> list[M]:
            out: list[M] = []
            skipped = 0
            for line in self._read_lines(key):
                try:
                    out.append(model.model_validate_json(line))
                except ValueError:
                    skipped += 1
            if skipped:
                logger.warning("kv: %d unreadable item(s) of %s left out", skipped, key)
            return out
        return await asyncio.to_thread(read)

    async def delete_list(self, key: str) -> None:
        await self._take_list(key)
        lock = self._locks[key]
        try:
            await run_write(lambda: self._remove_list(key), lambda: None)
            del self._locks[key]  # who waits for it takes the next one (_take())
        finally:
            lock.release()

    # -- storage (subclasses) --------------------------------------------------------------------

    async def _claim(self, key: str) -> None:
        """Claim key against other processes for a hold (BusyError when one holds it)."""

    async def _unclaim(self, key: str) -> None:
        """Let other processes claim key again."""

    @abstractmethod
    def _load_sync(self, key: str) -> Optional[str]:
        """The stored raw value (None: missing), read right away (peek())."""

    @abstractmethod
    async def _load(self, key: str) -> Optional[str]: ...

    @abstractmethod
    def _store(self, key: str, raw: str, sync: bool = False) -> None:
        """Runs in a thread (_write())."""

    @abstractmethod
    def _remove(self, key: str) -> None:
        """Runs in a thread (_write())."""

    @abstractmethod
    def _append(self, key: str, lines: list[list[str]], sync: bool) -> None:
        """Add lines (each in pieces) to the list key. Runs in a thread."""

    @abstractmethod
    def _read_lines(self, key: str) -> Iterable[bytes]:
        """The lines of the list key (none when missing). Runs in a thread."""

    @abstractmethod
    def _remove_list(self, key: str) -> None:
        """Runs in a thread."""

    # -- reads -----------------------------------------------------------------------------------

    def _raw_sync(self, key: str) -> Optional[str]:
        if key not in self._cache:
            self._cache[key] = self._load_sync(key)
        return self._cache[key]

    async def _unhold(self, key: str) -> None:
        try:
            await self._unclaim(key)
        finally:
            self._held.discard(key)
            lock = self._locks.get(key)
            if lock is not None and lock.locked():
                lock.release()

    async def _put(self, key: str, raw: Optional[str]) -> None:
        if raw is None:
            if self._cache.get(key) is None and key in self._cache:
                return
        elif self._cache.get(key) == raw:
            return
        await self._write(key, raw)

    async def _write(self, key: str, raw: Optional[str], sync: bool = False) -> None:
        """Store raw (None: remove key), with key locked or held."""
        def job() -> None:
            if raw is None:
                self._remove(key)
            else:
                self._store(key, raw, sync)

        def written() -> None:
            self._cache[key] = raw
            self._versions[key] = self._versions.get(key, 0) + 1
        try:
            await run_write(job, written)
        finally:
            await self._notify()

    async def _cached(self, key: str) -> Optional[str]:
        if key not in self._cache:
            self._cache[key] = await self._load(key)
        return self._cache[key]

    async def _acquire(self, order: list[str]) -> None:
        taken: list[str] = []
        try:
            for key in order:
                await self._take(key)
                taken.append(key)
        except BaseException:
            self._release(taken)
            raise

    async def _take(self, key: str, wait_hold: bool = True) -> None:
        """Acquire key's lock. delete_list() drops it: then the one that is there now.
        wait_hold: False raises BusyError when key is held."""
        while True:
            if not wait_hold and key in self._held:
                raise BusyError(f"busy: {key} is held")
            lock = self._locks.setdefault(key, asyncio.Lock())
            await lock.acquire()
            if self._locks.get(key) is lock:
                return
            lock.release()

    async def _take_list(self, key: str) -> None:
        """Acquire key's lock for one write of its list: never waits for a hold (it lives long)."""
        self._check_no_lock()
        await self._take(key, wait_hold=False)

    def _check_no_lock(self) -> None:
        held = _HELD.get()
        if held and held[0] is self and held[1] is asyncio.current_task():
            raise RuntimeError("kv: a lock of this engine is already held by this task: take all keys at once")

    def _release(self, order: list[str]) -> None:
        for key in reversed(order):
            lock = self._locks.get(key)
            if lock is not None and lock.locked():
                lock.release()

    def _condition(self) -> asyncio.Condition:
        if self._changed is None:
            self._changed = asyncio.Condition()
        return self._changed

    async def _notify(self) -> None:
        cond = self._condition()
        async with cond:
            cond.notify_all()

    async def _wait_change(self, order: list[str], seen: list[int], deadline: float, waiting: str) -> None:
        cond = self._condition()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise BusyError(f"busy: {waiting}")
        try:
            async with cond:
                await asyncio.wait_for(
                    cond.wait_for(lambda: [self._versions.get(k, 0) for k in order] != seen), remaining)
        except asyncio.TimeoutError:
            raise BusyError(f"busy: {waiting}") from None
