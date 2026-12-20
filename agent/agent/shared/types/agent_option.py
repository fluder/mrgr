from typing import Optional

from pydantic import BaseModel


class AgentOption(BaseModel):
    """One selectable value an agent backend offers (a model, an effort level, a backend)."""

    value: str
    name: str
    group: Optional[str] = None
