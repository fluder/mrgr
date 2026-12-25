"""Key-value storage engines: where the app layer keeps state shared by its entities.

Values are pydantic models, materialized per key (a missing key reads as the model's default).
The engine keeps them consistent: lock() locks a set of keys, materializes their values for the
caller to edit, and saves the edited ones back when the block ends -- all in one lock scope.
Entities that share data synchronize through it instead of holding a lock over a whole
operation: they lock, check and mark a status, release, act, then lock again to record the
outcome.

- wait_for(tx) is asked with the lock held: None goes on; a string (what it waits for) releases
  the keys and waits until one of them is saved again, then asks again; raising rejects (the
  error goes to the caller, nothing saved). BusyError when timeout runs out while waiting.
- A block that raises saves nothing.
- No nesting: a task holding a lock of an engine can't take another one of it (RuntimeError).
  Take every key you need at once: waits can't deadlock that way.
- Reads without a lock (peek(), get()) see the last saved values: a consistent snapshot of
  each key, not of several keys together.
- hold() takes one key for as long as its holder lives (a singleton entity's own state): nobody
  else, in this process or another one, can lock or hold it until release(). The holder edits
  hold.value and save()s it whenever it wants.
- A key can hold a list instead of a value: append() adds items at its end without writing the
  others again, read_all() reads them, delete_list() removes it. Nothing of a list stays in
  memory, and keys() doesn't name it.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncContextManager, Callable, Mapping, Optional, TypeVar

from pydantic import BaseModel

M = TypeVar("M", bound=BaseModel)


class BusyError(RuntimeError):
    """A lock waited for its keys longer than its timeout."""


class IKVTransaction(ABC):
    """The values of the locked keys (edit them in place or assign new ones)."""

    @abstractmethod
    def __getitem__(self, key: str) -> BaseModel: ...

    @abstractmethod
    def __setitem__(self, key: str, value: BaseModel) -> None: ...

    @abstractmethod
    def delete(self, key: str) -> None:
        """Remove the key (its value reads as the default again)."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Whether the key is stored (not deleted, not missing)."""


class IKVHold(ABC):
    """One key held by its owner (IKVStorageEngine.hold())."""

    value: BaseModel  # the key's value: edit in place, then save()

    @abstractmethod
    async def save(self) -> None:
        """Store value (the key stays held)."""

    @abstractmethod
    async def delete(self) -> None:
        """Remove the key (value reads as the default again; the key stays held)."""

    @abstractmethod
    async def release(self) -> None:
        """Let the key go (saves nothing). Idempotent."""


class IKVStorageEngine(ABC):
    @abstractmethod
    def peek(self, key: str, model: type[M]) -> M:
        """The key's last saved value (a copy; the default when missing), without a lock."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Whether the key is stored, without a lock."""

    @abstractmethod
    async def get(self, key: str, model: type[M]) -> M:
        """Like peek(), reading the storage when not cached yet."""

    @abstractmethod
    async def keys(self, prefix: str = "") -> list[str]:
        """The stored keys that start with prefix, sorted, without a lock."""

    @abstractmethod
    async def read(self, keys: list[str]) -> None:
        """Read keys that are not cached yet in one go, for a peek() of each. One that can't be read
        is left out: its peek() raises."""

    @abstractmethod
    def lock(self, keys: Mapping[str, type[BaseModel]],
             wait_for: Optional[Callable[[IKVTransaction], Optional[str]]] = None,
             timeout: Optional[float] = None, sync: bool = False) -> AsyncContextManager[IKVTransaction]:
        """Lock keys ({key: model}), materialize them; save the edited ones when the block ends.
        sync: the saved values are forced to the disk before it returns (they survive a power loss)."""

    @abstractmethod
    async def hold(self, key: str, model: type[M]) -> IKVHold:
        """Hold key until release(): BusyError when another process holds it, or it is held or
        locked in this one (no waiting: a holder lives long)."""

    @abstractmethod
    async def append(self, key: str, *items: BaseModel | list[str], sync: bool = False) -> None:
        """Add items at the end of the list key: each a model, or its JSON (one line, no line break)
        in pieces of text. All or nothing when the write fails. A killed process loses at most the
        items being written; a power loss can take those of the last seconds too, unless sync (see
        lock()). BusyError when key is held; not inside a lock() block (RuntimeError)."""

    @abstractmethod
    async def read_all(self, key: str, model: type[M]) -> list[M]:
        """The items of the list key, oldest first (empty when missing), without a lock. An item cut
        short by a crash is left out."""

    @abstractmethod
    async def delete_list(self, key: str) -> None:
        """Remove the list key with its items. Refused like append()."""
