from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from agent.shared.interfaces.sandbox import ISandbox
from agent.shared.types.repository import FileConflicts, RepositoryChange, RepositoryDiff


class IRepositoryWorkspace(ABC):
    name: str
    changes: list[RepositoryChange]
    conflicts: list[FileConflicts]
    ahead: int
    behind: int

    @abstractmethod
    def get_sandbox(self) -> ISandbox: ...

    @abstractmethod
    async def refresh(self) -> None: ...

    @abstractmethod
    async def stage(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]: ...

    @abstractmethod
    async def unstage(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]: ...

    @abstractmethod
    async def revert(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]: ...

    @abstractmethod
    async def reset(self) -> list[RepositoryChange]: ...

    @abstractmethod
    async def commit(self, message: str) -> list[RepositoryChange]: ...

    @abstractmethod
    async def diff(self, path: str, a: str = "HEAD", staged: bool = False) -> RepositoryDiff: ...

    @abstractmethod
    async def push(self, remote: str = "origin") -> Optional[int]:
        """Returns the number of commits that went out (None: not known)."""

    @abstractmethod
    async def pull(self, remote: str = "origin", allow_merge: bool = False) -> Optional[int]:
        """Returns the number of commits that came in, without the merge commit the pull
        itself makes (None: not known)."""

    @abstractmethod
    async def abort_merge(self) -> None: ...
