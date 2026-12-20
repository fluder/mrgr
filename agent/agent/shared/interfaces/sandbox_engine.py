from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncGenerator


class ISandboxEngine(ABC):
    cwd: str

    @abstractmethod
    async def read_file(self, path: str, max_size: int | None = None, bytes: bool = False) -> str | bytes:
        """Text of a file, or its raw bytes when `bytes` is set. Files over `max_size` bytes raise ValueError."""

    @abstractmethod
    async def write_file(self, path: str, content: str) -> None: ...

    @abstractmethod
    async def remove_file(self, path: str) -> None: ...

    @abstractmethod
    async def remove_dir(self, path: str) -> None:
        """Delete the folder `path` with everything in it. Never the root; symlinks are not followed."""

    @abstractmethod
    async def move_path(self, src: str, dst: str) -> None:
        """Rename the file or folder `src` to `dst` in place (same parent folder).
        Raises FileExistsError if `dst` already exists; renaming onto itself is a no-op.
        """

    @abstractmethod
    async def make_dir(self, path: str) -> None:
        """Create the folder `path` (and missing parents). Raises FileExistsError if it exists."""

    @abstractmethod
    async def list_dir(self, path: str) -> list[dict]: ...

    @abstractmethod
    def watch_path(self, path: str, *, recursive: bool = False) -> AsyncGenerator[None, None]:
        """Watch `path` (resolved against `cwd`), yielding once per batch of
        filesystem changes until the caller stops iterating. When `recursive`
        is False (default) only the path's own immediate listing is watched;
        set True to watch the entire subtree.
        """
        ...
