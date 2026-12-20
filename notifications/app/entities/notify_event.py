from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

__all__ = ["NotifyEvent"]


class NotifyEvent(BaseModel):
    """What backend-api publishes to the notify queue: the agent's `notify` event, plus the project
    the backend resolved for it (the service doesn't own projects)."""
    id: str
    category: str
    title: str
    body: str = ""
    project_id: Optional[str] = None
    project_name: Optional[str] = None
    agent_session_id: Optional[str] = None
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[datetime] = None
