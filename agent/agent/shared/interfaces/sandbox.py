from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from agent.app.file_entry import FileEntry


class ISandboxSession(ABC):
    @abstractmethod
    async def read_file(self, path: str) -> str: ...

    @abstractmethod
    async def write_file(self, path: str, content: str) -> None: ...

    @abstractmethod
    async def remove_file(self, path: str) -> None: ...

    @abstractmethod
    async def remove_dir(self, path: str) -> None: ...

    @abstractmethod
    async def move_path(self, src: str, dst: str) -> None: ...

    @abstractmethod
    async def make_dir(self, path: str) -> None: ...

    @abstractmethod
    async def list_dir(self, rel_path: str = "") -> list[dict]: ...

    @abstractmethod
    async def list_all_files(self, rel_dir: str = "", *, depth: int = 3) -> list["FileEntry"]: ...

    @abstractmethod
    async def watch_directories(self, paths: list[str], *, recursive: bool = False) -> None:
        """Replace the set of live-watched directories with exactly *paths*.
        When *recursive* is True, each path's entire subtree is watched.
        """

    @abstractmethod
    async def watch_files(self, paths: list[str]) -> None:
        """Replace the set of live-watched files with exactly *paths*."""


class ISandbox(ABC):
    cwd: str | None

    @abstractmethod
    def create_session(self, session_id: Optional[str] = None) -> ISandboxSession: ...

    @abstractmethod
    async def destroy_session(self, session_id: str) -> None: ...
