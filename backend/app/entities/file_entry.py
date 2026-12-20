from datetime import datetime

from pydantic import BaseModel, Field

from app.exceptions import ConflictUpdate

__all__ = ["FileEntry"]


class FileEntry(BaseModel):
    id: str
    account_id: str
    path: str
    is_dir: bool = False
    is_empty: bool = False
    modified_at: datetime = Field(default_factory=datetime.now)
    is_deleted: bool = False
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)

    def merge(self, other: "FileEntry"):
        if other.updated_at <= self.updated_at:
            raise ConflictUpdate("Conflict update")
        self.is_empty = other.is_empty
        self.modified_at = other.modified_at
        self.is_deleted = other.is_deleted
        self.updated_at = other.updated_at
