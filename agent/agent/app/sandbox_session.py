import asyncio
import base64
import logging

from pydantic import Field, PrivateAttr

from agent.app.file_entry import FileEntry
from agent.shared.interfaces.sandbox import ISandboxSession
from agent.shared.interfaces.sandbox_engine import ISandboxEngine
from common import Observable
from agent.infra.logging import status_log
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)


class DirectoryEntry(Observable):
    entries: list[FileEntry] = Field(default_factory=list)
    watch_revision: int = 0


class SandboxSession(Observable, ISandboxSession):
    id: str
    directories: dict[str, DirectoryEntry] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)

    _engine: ISandboxEngine = PrivateAttr()
    _dir_watch_tasks: dict[str, asyncio.Task] = PrivateAttr(default_factory=dict)
    _file_watch_tasks: dict[str, asyncio.Task] = PrivateAttr(default_factory=dict)
    _dir_recursive_watch_tasks: dict[str, asyncio.Task] = PrivateAttr(default_factory=dict)
    _watch_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)

    def __init__(self, *, engine: ISandboxEngine, **data):
        super().__init__(**data)
        status_log.track(self, "sandbox_session")
        self._engine = engine

    @ui_exposed
    async def read_file(self, path: str, max_size: int | None = None, bytes: bool = False) -> str:
        """Text of a file, or its bytes as base64 when `bytes` is set. Files over `max_size` bytes raise ValueError."""
        content = await self._engine.read_file(path, max_size=max_size, bytes=bytes)
        return base64.b64encode(content).decode("ascii") if bytes else content

    @ui_exposed
    async def write_file(self, path: str, content: str) -> None:
        await self._engine.write_file(path, content)

    @ui_exposed
    async def remove_file(self, path: str) -> None:
        await self._engine.remove_file(path)

    @ui_exposed
    async def remove_dir(self, path: str) -> None:
        await self._engine.remove_dir(path)

    @ui_exposed
    async def move_path(self, src: str, dst: str) -> None:
        await self._engine.move_path(src, dst)

    @ui_exposed
    async def make_dir(self, path: str) -> None:
        await self._engine.make_dir(path)

    @ui_exposed
    async def list_dir(self, rel_path: str = "") -> list[dict]:
        return await self._engine.list_dir(rel_path)

    @ui_exposed
    async def list_all_files(self, rel_dir: str = "", *, depth: int = 3) -> list[FileEntry]:
        if depth == 0:
            return []
        result: list[FileEntry] = []
        for e in await self._engine.list_dir(rel_dir):
            entry = FileEntry(**e)
            if entry.is_dir:
                result.extend(await self.list_all_files(entry.path, depth=depth - 1))
            else:
                result.append(entry)
        return result

    @ui_exposed
    async def watch_directories(self, paths: list[str], *, recursive: bool = False) -> None:
        """Replace the set of live-watched directories with exactly `paths`.
        When *recursive* is True, each path's entire subtree is watched.
        """
        task_dict = self._dir_recursive_watch_tasks if recursive else self._dir_watch_tasks
        # Calls overlap (the UI doesn't await them): the lock keeps a call from starting a
        # second watch for a path another call is still scanning -- an orphaned task would
        # watch until the session is destroyed.
        async with self._watch_lock:
            wanted = set(paths)
            for path in list(task_dict):
                if path not in wanted:
                    task_dict.pop(path).cancel()
                    self.directories = {k: v for k, v in self.directories.items() if k != path}
            for path in wanted:
                if path not in task_dict:
                    try:
                        entries = await self._scan_dir(path)
                    except OSError:
                        logger.warning("sandbox_session scan_dir failed id=%s path=%r", self.id, path)
                        self.directories = {**self.directories, path: DirectoryEntry(entries=[])}
                        continue
                    self.directories = {
                        **self.directories,
                        path: DirectoryEntry(entries=entries),
                    }
                    task_dict[path] = self.create_task(self._watch_directory(path, recursive=recursive))

    @ui_exposed
    async def watch_files(self, paths: list[str]) -> None:
        """Replace the set of live-watched files with exactly `paths`."""
        async with self._watch_lock:  # see watch_directories
            wanted = set(paths)
            for path in list(self._file_watch_tasks):
                if path not in wanted:
                    self._file_watch_tasks.pop(path).cancel()
                    self.files = {k: v for k, v in self.files.items() if k != path}
            for path in wanted:
                if path not in self._file_watch_tasks:
                    content = await self._read_file_for_watch(path)
                    if content is not None:
                        self.files = {**self.files, path: content}
                    self._file_watch_tasks[path] = self.create_task(self._watch_file(path))

    async def close(self) -> None:
        """Stop every watch (and any other task) of this session."""
        self._dir_watch_tasks.clear()
        self._file_watch_tasks.clear()
        self._dir_recursive_watch_tasks.clear()
        await self.cancel_tasks()

    async def _scan_dir(self, rel_path: str) -> list[FileEntry]:
        return [FileEntry(**e) for e in await self._engine.list_dir(rel_path)]

    async def _read_file_for_watch(self, rel_path: str) -> str | None:
        try:
            return await self._engine.read_file(rel_path)
        except OSError:
            return None

    async def _watch_directory(self, rel_path: str, *, recursive: bool = False) -> None:
        async for _ in self._engine.watch_path(rel_path, recursive=recursive):
            entry = self.directories.get(rel_path)
            logger.debug(
                "sandbox_session dir change id=%s path=%s recursive=%s revision=%s",
                self.id, rel_path, recursive, entry.watch_revision if entry is not None else None,
            )
            if entry is not None:
                entry.entries = await self._scan_dir(rel_path)
                entry.watch_revision += 1

    async def _watch_file(self, rel_path: str) -> None:
        async for _ in self._engine.watch_path(rel_path):
            content = await self._read_file_for_watch(rel_path)
            logger.debug(
                "sandbox_session file change id=%s path=%s exists=%s",
                self.id, rel_path, content is not None,
            )
            if content is None:
                self.files = {k: v for k, v in self.files.items() if k != rel_path}
            else:
                self.files = {**self.files, rel_path: content}
