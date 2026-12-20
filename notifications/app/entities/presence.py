from datetime import datetime, timedelta
from typing import Optional

from pydantic import BaseModel, Field

__all__ = ["Presence"]


class Presence(BaseModel):
    """What a browser tab shows right now. Published by backend-api for each `presence` message of the tab;
    `gone` when the tab disconnects."""
    account_id: str
    tab_id: str
    project_id: Optional[str] = None
    agent_session_id: Optional[str] = None
    section: Optional[str] = None
    agent_open: bool = False
    visible: bool = False
    focused: bool = False
    gone: bool = False
    at: datetime = Field(default_factory=datetime.now)

    def is_active(self, ttl: timedelta, now: Optional[datetime] = None) -> bool:
        """Whether the user is in front of this tab right now: it's open, visible, focused, and was reported
        within `ttl` (older presences, e.g. replayed from the stream on startup, may no longer reflect the tab)."""
        now = now or datetime.now()
        return not self.gone and self.visible and self.focused and self.at >= now - ttl
