from typing import Optional

from pymongo.asynchronous.database import AsyncDatabase

__all__ = ["ConfigRepository"]


class ConfigRepository:
    """Small key/value documents (`config` collection), e.g. the generated VAPID key pair."""

    def __init__(self, db: AsyncDatabase):
        self.db = db

    async def get(self, key: str) -> Optional[dict]:
        return await self.db.config.find_one({"_id": key})

    async def put_if_absent(self, key: str, value: dict) -> dict:
        await self.db.config.update_one({"_id": key}, {"$setOnInsert": value}, upsert=True)
        return await self.get(key)
