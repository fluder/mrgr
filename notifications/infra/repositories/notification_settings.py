from dataclasses import dataclass
from typing import Optional

from pymongo.asynchronous.database import AsyncDatabase

from app.entities import NotificationSettings
from infra.repositories._base import _from_doc

__all__ = ["NotificationSettingsRepository"]


@dataclass
class NotificationSettingsRepository:
    db: AsyncDatabase

    async def get(self, account_id: str) -> Optional[NotificationSettings]:
        return _from_doc(NotificationSettings, await self.db.notification_settings.find_one({"_id": account_id}))

    async def save(self, s: NotificationSettings) -> None:
        await self.db.notification_settings.update_one(
            {"_id": s.id},
            {"$set": s.model_dump(exclude={"id"}), "$setOnInsert": {"_id": s.id}},
            upsert=True,
        )

    async def insert_if_absent(self, s: NotificationSettings) -> None:
        await self.db.notification_settings.update_one(
            {"_id": s.id}, {"$setOnInsert": s.model_dump(exclude={"id"})}, upsert=True,
        )
