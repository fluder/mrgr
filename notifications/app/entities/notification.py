import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

__all__ = ["Notification"]


class Notification(BaseModel):
    # Collapse key: one row per (account, category, agent session); a newer event replaces it.
    # Events marked `separate` in their data get a row of their own.
    id: str
    account_id: str
    # The id of the event that produced the current content (dedup of re-sent events).
    event_id: str
    category: str
    project_id: Optional[str] = None
    agent_session_id: Optional[str] = None
    title: str
    body: str = ""
    url: str = "/"
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=datetime.now)
    # read_at: the user opened what it's about (session / review) — clears the list highlight.
    # seen_at: the user opened the notification list — no longer counted in the badge.
    read_at: Optional[datetime] = None
    seen_at: Optional[datetime] = None
    resolved_at: Optional[datetime] = None
    updated_at: datetime = Field(default_factory=datetime.now)
    is_deleted: bool = False
    # Set when soft-deleted; a TTL index removes the document a day later.
    deleted_at: Optional[datetime] = None

    def apply_client_change(self, change: "Notification") -> bool:
        """What a client may change through the stream: only marking read, and only the content it saw (the same
        `event_id`; a newer event makes the row unread again). Returns whether anything changed."""
        if change.event_id != self.event_id or change.read_at is None or self.read_at is not None:
            return False
        self.read_at = datetime.now()
        self.updated_at = self.read_at
        return True

    @staticmethod
    def make_id(account_id: str, category: str, agent_session_id: Optional[str], event_id: str) -> str:
        key = f"{account_id}:{category}:{agent_session_id}" if agent_session_id else f"{account_id}:{event_id}"
        return str(uuid.uuid5(uuid.NAMESPACE_URL, key))
