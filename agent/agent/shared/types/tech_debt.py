from __future__ import annotations

from pydantic import BaseModel

TECH_DEBT_TAGS = ("TODO", "FIXME")


class TechDebtItem(BaseModel):
    """A tech debt marker (TODO/FIXME comment) in the project's code.

    ``id`` is engine-defined and only valid until the file changes.
    ``line`` is 1-based; 0 means the item applies to the whole file.
    """
    id: str
    file: str
    line: int = 0
    tag: str = "TODO"
    description: str = ""
