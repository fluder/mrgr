from __future__ import annotations

from abc import ABC, abstractmethod

from agent.shared.types.code_search import TextMatch


class ICodeSearchEngine(ABC):
    """Searches the text of a project's files. Paths are project-relative and "/"-separated."""

    # Absolute path of the checkout the engine searches.
    root: str

    @abstractmethod
    async def search_text(self, query: str, *, case_sensitive: bool = False, regex: bool = False,
                          limit: int = 1000) -> tuple[list[TextMatch], bool]:
        """Matches of *query* in file order, at most *limit*; the flag is True when more were cut off.
        Raises ValueError for an invalid regex."""
        ...

    @abstractmethod
    async def list_files(self) -> list[str]:
        """All searchable files of the project (gitignored and skipped dirs left out), sorted."""
        ...
