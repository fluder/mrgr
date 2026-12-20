from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.entities import Notification
from infra.repositories._base import _from_doc

__all__ = ["NotificationsRepository"]


@dataclass
class NotificationsRepository:
    db: AsyncDatabase

    async def ensure_indexes(self) -> None:
        coll = self.db.notifications
        await coll.create_index("account_id")
        # Hard delete a day after the soft delete (the soft delete is what reaches the stream).
        await coll.create_index("deleted_at", expireAfterSeconds=24 * 3600)

    async def get(self, id: str) -> Optional[Notification]:
        return _from_doc(Notification, await self.db.notifications.find_one({"_id": id}))

    async def save_if_new_event(self, n: Notification) -> bool:
        """Upserts the collapsed row unless it already holds this event. Atomic, so concurrent
        deliveries of one event store (and push) it once. Returns whether it was written."""
        try:
            await self.db.notifications.update_one(
                {"_id": n.id, "event_id": {"$ne": n.event_id}},
                {"$set": n.model_dump(exclude={"id"}), "$setOnInsert": {"_id": n.id}},
                upsert=True,
            )
        except DuplicateKeyError:
            # The row exists with this event_id: the filter didn't match and the upsert collided.
            return False
        return True

    async def save_read(self, n: Notification) -> bool:
        """Writes `n`'s read state, unless the row was replaced by a newer event or read meanwhile (atomic).
        Returns whether it was written."""
        res = await self.db.notifications.update_one(
            {"_id": n.id, "account_id": n.account_id, "event_id": n.event_id, "read_at": None},
            {"$set": {"read_at": n.read_at, "updated_at": n.updated_at}},
        )
        return res.modified_count == 1

    async def mark_read(self, account_id: str, ids: Optional[list[str]] = None, *,
                        agent_session_id: Optional[str] = None, project_id: Optional[str] = None,
                        category: Optional[str | list[str]] = None, resolve: bool = False) -> int:
        query: dict = {"account_id": account_id, "is_deleted": False, "read_at": None}
        if ids is not None:
            query["_id"] = {"$in": ids}
        if agent_session_id is not None:
            query["agent_session_id"] = agent_session_id
        if project_id is not None:
            query["project_id"] = project_id
        if category is not None:
            query["category"] = {"$in": category} if isinstance(category, list) else category
        now = datetime.now()
        update = {"read_at": now, "updated_at": now}
        if resolve:
            update["resolved_at"] = now
        res = await self.db.notifications.update_many(query, {"$set": update})
        return res.modified_count

    async def mark_seen(self, account_id: str) -> int:
        """The user opened the notification list: everything in it stops counting as new."""
        now = datetime.now()
        res = await self.db.notifications.update_many(
            {"account_id": account_id, "is_deleted": False, "read_at": None, "seen_at": None},
            {"$set": {"seen_at": now, "updated_at": now}},
        )
        return res.modified_count

    async def expire(self, older_than: timedelta) -> int:
        now = datetime.now()
        res = await self.db.notifications.update_many(
            {"is_deleted": False, "created_at": {"$lt": now - older_than}},
            {"$set": {"is_deleted": True, "deleted_at": now, "updated_at": now}},
        )
        return res.modified_count
