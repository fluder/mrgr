from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from pymongo.asynchronous.database import AsyncDatabase

from app.entities import PushSubscription
from infra.repositories._base import _from_doc

__all__ = ["PushSubscriptionsRepository"]


@dataclass
class PushSubscriptionsRepository:
    db: AsyncDatabase

    async def ensure_indexes(self) -> None:
        await self.db.push_subscriptions.create_index("account_id")

    async def for_account(self, account_id: str) -> list[PushSubscription]:
        return [_from_doc(PushSubscription, d) async for d in self.db.push_subscriptions.find({"account_id": account_id})]

    async def save(self, sub: PushSubscription) -> None:
        await self.db.push_subscriptions.update_one(
            {"_id": sub.id},
            {"$set": sub.model_dump(exclude={"id"}), "$setOnInsert": {"_id": sub.id}},
            upsert=True,
        )

    async def delete(self, id: str, account_id: Optional[str] = None) -> None:
        query = {"_id": id}
        if account_id:
            query["account_id"] = account_id
        await self.db.push_subscriptions.delete_one(query)

    async def set_failing(self, id: str, since: Optional[datetime]) -> None:
        await self.db.push_subscriptions.update_one({"_id": id}, {"$set": {"failing_since": since}})
