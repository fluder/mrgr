from dataclasses import dataclass
from typing import Optional

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.entities import FileEntry
from infra.query.file_entry import FileEntryQuerySet

__all__ = ["FileEntriesRepository"]


@dataclass
class FileEntriesRepository:
    db: AsyncDatabase

    async def get(self, uuid: str) -> Optional[FileEntry]:
        data = await self.db.file_entries.find_one(FileEntryQuerySet().by_uuid(uuid))
        return data and FileEntry(id=data["_id"], **{k: v for k, v in data.items() if k != "_id"})

    async def save(self, entry: FileEntry):
        await self.db.file_entries.find_one_and_update(
            FileEntryQuerySet().by_uuid(entry.id),
            {
                "$set": entry.model_dump(exclude={"id"}),
                "$setOnInsert": {"_id": entry.id},
            },
            {"_id": 1},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
