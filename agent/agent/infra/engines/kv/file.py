"""FileKVStorageEngine: one JSON file per key in a sandbox (the project's local storage).

Key "a/b" is the file "a/b.json" under the sandbox root. A save writes "<file>.new" and puts it in
the place of the file in one step: a crash leaves the old value or the new one. Earlier versions
wrote "<file>.tmp" and removed the file first: a "<file>.tmp" alone is the value (a read takes it).
A list key "a/b" is the file "a/b.jsonl", one item per line, only ever written at its end.
"""
from __future__ import annotations

import asyncio
import fcntl
import os
import re
from io import FileIO
from typing import Iterable, Optional

from agent.shared.interfaces.kv_storage_engine import BusyError

from agent.shared.interfaces.sandbox_engine import ISandboxEngine

from .base import KVStorageEngine, run_write

_KEY_RE = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*$")
_CHUNK = 256 * 1024


class FileKVStorageEngine(KVStorageEngine):
    def __init__(self, sandbox: ISandboxEngine, private: bool = False) -> None:
        super().__init__()
        self._sandbox = sandbox
        self._private = private  # files and folders it makes are for the owner only
        self._claims: dict[str, int] = {}  # held key -> fd of its "<file>.lock" (flock'ed)

    @property
    def root(self) -> str:
        return self._sandbox.cwd

    @staticmethod
    def _file(key: str, suffix: str = ".json") -> str:
        if not _KEY_RE.match(key) or ".." in key.split("/"):
            raise ValueError(f"kv: bad key {key!r}")
        return key + suffix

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

    async def keys(self, prefix: str = "") -> list[str]:
        def scan() -> list[str]:
            def failed(e: OSError) -> None:
                if not isinstance(e, FileNotFoundError):
                    raise e
            found: set[str] = set()
            for folder, _, names in os.walk(os.path.join(self.root, os.path.dirname(prefix)), onerror=failed):
                for name in names:
                    # A "<file>.tmp" alone is the value (see above), beside its file it is a leftover.
                    path = os.path.relpath(os.path.join(folder, name), self.root).removesuffix(".tmp")
                    key = path.removesuffix(".json")
                    if key != path and key.startswith(prefix) and _KEY_RE.match(key):
                        found.add(key)
            return sorted(found)
        return await asyncio.to_thread(scan)

    async def read(self, keys: list[str]) -> None:
        def load() -> dict[str, Optional[str]]:
            out: dict[str, Optional[str]] = {}
            for key in keys:
                try:
                    out[key] = self._load_sync(key)
                except (OSError, ValueError):
                    pass
            return out
        for key, raw in (await asyncio.to_thread(load)).items():
            self._cache.setdefault(key, raw)  # one saved meanwhile is newer

    def _store(self, key: str, raw: str, sync: bool = False) -> None:
        path = os.path.join(self.root, self._file(key))
        self._make_folder(path)
        with open(path + ".new", "w", encoding="utf-8", opener=self._open) as f:
            f.write(raw)
            if sync:
                f.flush()
                os.fsync(f.fileno())
        os.replace(path + ".new", path)
        if sync:
            self._sync_folder(path)

    def _remove(self, key: str) -> None:
        path = os.path.join(self.root, self._file(key))
        for p in (path + ".tmp", path):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass

    def _append(self, key: str, lines: list[list[str]], sync: bool) -> None:
        path = os.path.join(self.root, self._file(key, ".jsonl"))
        self._make_folder(path)
        with open(path, "a+b", buffering=0, opener=self._open) as f:
            size = f.seek(0, os.SEEK_END)
            buf = bytearray()
            if size:
                f.seek(size - 1)
                if f.read(1) != b"\n":
                    buf += b"\n"  # an item cut short by a crash stays a line of its own
            try:
                for pieces in lines:
                    for piece in (*pieces, "\n"):  # never one big text: joining it would stop the event loop
                        buf += piece.encode(errors="replace")
                        if len(buf) >= _CHUNK:
                            self._write_out(f, buf)
                            buf = bytearray()
                self._write_out(f, buf)
                if sync:
                    os.fsync(f.fileno())
            except BaseException:
                f.truncate(size)  # e.g. the disk is full: no half of an item stays
                raise
        if sync and not size:
            self._sync_folder(path)

    def _read_lines(self, key: str) -> Iterable[bytes]:
        try:
            with open(os.path.join(self.root, self._file(key, ".jsonl")), "rb") as f:
                yield from f
        except FileNotFoundError:
            return

    def _remove_list(self, key: str) -> None:
        try:
            os.remove(os.path.join(self.root, self._file(key, ".jsonl")))
        except FileNotFoundError:
            pass

    @staticmethod
    def _write_out(f: FileIO, data: bytearray) -> None:
        rest = memoryview(data)
        while rest:
            rest = rest[f.write(rest):]

    @staticmethod
    def _sync_folder(path: str) -> None:
        fd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _make_folder(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), mode=0o700 if self._private else 0o777, exist_ok=True)

    def _open(self, path: str, flags: int) -> int:
        return os.open(path, flags, 0o600 if self._private else 0o666)

    # A hold flocks "<file>.lock": another process (another mrgr agent on the same storage) can't
    # hold the key meanwhile. The lock goes with the process, so a crash leaves nothing behind.

    async def _claim(self, key: str) -> None:
        path = os.path.join(self.root, self._file(key) + ".lock")

        claimed: list[int] = []

        def claim() -> None:
            self._make_folder(path)
            fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                raise BusyError(f"busy: {key} is held by another process") from None
            claimed.append(fd)
        await run_write(claim, lambda: self._claims.update({key: claimed[0]}))

    async def _unclaim(self, key: str) -> None:
        fd = self._claims.pop(key, None)
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
