import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from app.entities import FileEntry
from infra.repositories import FileEntriesRepository

__all__ = ["FileEntriesService"]


def _entry_id(account_id: str, path: str) -> str:
    return hashlib.sha256(f"{account_id}:{path}".encode()).hexdigest()


@dataclass
class FileEntriesService:
    repo: FileEntriesRepository
    account_id: str

    async def upsert(
        self,
        path: str,
        is_dir: bool,
        is_deleted: bool = False,
        is_empty: bool = False,
        modified_at: Optional[datetime] = None,
    ) -> FileEntry:
        entry = FileEntry(
            id=_entry_id(self.account_id, path),
            account_id=self.account_id,
            path=path,
            is_dir=is_dir,
            is_empty=is_empty,
            modified_at=modified_at or datetime.now(),
            is_deleted=is_deleted,
            updated_at=datetime.now(),
        )
        await self.repo.save(entry)
        return entry
