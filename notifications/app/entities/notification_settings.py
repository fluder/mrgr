from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

__all__ = ["NotificationSettings"]


class NotificationSettings(BaseModel):
    """Per-account preferences (one document per account, `id = account_id`): one on/off switch overall,
    per category and per project. Off ("muted") notifications are still stored in the timeline, but already
    read and without push. Categories missing from `categories` are on (new categories need no migration)."""
    id: str
    account_id: str
    enabled: bool = True
    categories: dict[str, bool] = Field(default_factory=dict)
    muted_projects: list[str] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.fromtimestamp(0))
    is_deleted: bool = False

    @classmethod
    def default(cls, account_id: str) -> "NotificationSettings":
        return cls(id=account_id, account_id=account_id)

    def allows(self, category: str, project_id: Optional[str]) -> bool:
        if not self.enabled:
            return False
        if project_id and project_id in self.muted_projects:
            return False
        return self.categories.get(category, True)

    def merge(self, other: "NotificationSettings") -> bool:
        """Last write wins by `updated_at`. Returns whether `other` was applied."""
        if other.updated_at < self.updated_at:
            return False
        self.enabled = other.enabled
        self.categories = dict(other.categories)
        self.muted_projects = list(other.muted_projects)
        self.updated_at = other.updated_at
        return True
