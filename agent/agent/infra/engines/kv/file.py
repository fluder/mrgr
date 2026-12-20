"""FileKVStorageEngine: one JSON file per key in a sandbox (the project's local storage).

Key "a/b" is the file "a/b.json" under the sandbox root. A save writes "<file>.tmp", removes
the file and moves the temporary one in its place; a crash in between leaves the temporary
file only, which a read then takes (the new value).
"""
from __future__ import annotations

import asyncio
import fcntl
import os
import re
from typing import Optional

from agent.shared.interfaces.kv_storage_engine import BusyError

from agent.shared.interfaces.sandbox_engine import ISandboxEngine

from .base import KVStorageEngine

_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*$")


class FileKVStorageEngine(KVStorageEngine):
    def __init__(self, sandbox: ISandboxEngine) -> None:
        super().__init__()
        self._sandbox = sandbox
        self._claims: dict[str, int] = {}  # held key -> fd of its "<file>.lock" (flock'ed)

    @property
    def root(self) -> str:
        return self._sandbox.cwd

    @staticmethod
    def _file(key: str) -> str:
        if not _KEY_RE.match(key) or ".." in key.split("/"):
            raise ValueError(f"kv: bad key {key!r}")
        return key + ".json"

    def _load_sync(self, key: str) -> Optional[str]:
        path = os.path.join(self.root, self._file(key))
        for p in (path, path + ".tmp"):
            try:
                with open(p, encoding="utf-8") as f:
                    return f.read()
            except FileNotFoundError:
                continue
        return None

    async def _load(self, key: str) -> Optional[str]:
        name = self._file(key)
        for p in (name, name + ".tmp"):
            try:
                return await self._sandbox.read_file(p)
            except FileNotFoundError:
                continue
        return None

    async def _store(self, key: str, raw: str) -> None:
        name = self._file(key)
        tmp = name + ".tmp"
        await self._sandbox.write_file(tmp, raw)
        try:
            await self._sandbox.remove_file(name)
        except FileNotFoundError:
            pass
        await self._sandbox.move_path(tmp, name)

    async def _remove(self, key: str) -> None:
        name = self._file(key)
        for p in (name + ".tmp", name):
            try:
                await self._sandbox.remove_file(p)
            except FileNotFoundError:
                pass

    # A hold flocks "<file>.lock": another process (another mrgr agent on the same storage) can't
    # hold the key meanwhile. The lock goes with the process, so a crash leaves nothing behind.

    async def _claim(self, key: str) -> None:
        path = os.path.join(self.root, self._file(key) + ".lock")

        def claim() -> int:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                raise BusyError(f"busy: {key} is held by another process") from None
            return fd
        self._claims[key] = await asyncio.to_thread(claim)

    async def _unclaim(self, key: str) -> None:
        fd = self._claims.pop(key, None)
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
