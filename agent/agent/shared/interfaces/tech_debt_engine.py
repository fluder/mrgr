from __future__ import annotations

from abc import ABC, abstractmethod

from agent.shared.types.tech_debt import TechDebtItem


class ITechDebtEngine(ABC):
    """Discovers and edits tech debt markers kept in the project's code.

    All paths are project-relative and "/"-separated.
    """

    @abstractmethod
    async def scan(self) -> list[TechDebtItem]:
        """Scan the whole project and return every item found."""
        ...

    @abstractmethod
    def normalize_path(self, file: str) -> str:
        """Canonical project-relative form of *file*; raises if it escapes the project."""
        ...

    @abstractmethod
    async def add(self, file: str, line: int, tag: str, description: str) -> TechDebtItem:
        """Add a marker to *file* at *line* (0 = whole file); returns the new item.
        Raises ValueError if *description* can't be stored by this engine."""
        ...

    @abstractmethod
    async def edit(
        self,
        item_id: str,
        *,
        file: str | None = None,
        line: int | None = None,
        tag: str | None = None,
        description: str | None = None,
    ) -> TechDebtItem:
        """Rewrite a marker; changing *file*/*line* moves it. Returns the updated item.
        Raises ValueError if *description* can't be stored by this engine."""
        ...

    @abstractmethod
    async def remove(self, item_id: str) -> None: ...
