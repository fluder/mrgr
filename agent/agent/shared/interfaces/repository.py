from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from agent.shared.interfaces.repository_workspace import IRepositoryWorkspace


class IRepository(ABC):
    path: str
    workspace: Optional[IRepositoryWorkspace]
    branches: list[str]
    # Name of the SSH key currently configured for remote ops; inferred from the
    # engine (git core.sshCommand), None when no key is set.
    active_key: Optional[str]

    @abstractmethod
    async def select_branch(self, branch: str) -> None: ...

    @abstractmethod
    async def use_key(self, name: str) -> None:
        """Select the SSH key named `name` from the catalog and configure this
        repository's git remote operations to authenticate with it."""

    @abstractmethod
    async def set_identity(self, name: str, email: str) -> None: ...
