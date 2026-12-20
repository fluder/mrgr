from dataclasses import dataclass
from datetime import timedelta

from app.entities import Notification, NotificationCategory, Presence
from infra.repositories import NotificationsRepository

__all__ = ["NotificationsService"]


@dataclass
class NotificationsService:
    """The account's notification timeline: storing, read / seen / resolved state, expiry."""
    repo: NotificationsRepository

    async def store(self, notification: Notification) -> bool:
        """Stores the (collapsed) notification unless it already holds this event. Atomic, so a redelivered or
        re-sent event is stored once. Returns whether it was written."""
        return await self.repo.save_if_new_event(notification)

    async def apply_client_changes(self, account_id: str, changes: list[Notification]) -> tuple[list[Notification], list[str]]:
        """Stream push from the client (marking read, see `Notification.apply_client_change`). Returns the stored
        state of the applied changes, and the ids of the account's notifications whose change wasn't applied
        (replaced by a newer event, already read, or changed meanwhile)."""
        applied, rejected = [], []
        for change in changes:
            current = await self.repo.get(change.id)
            if current is None or current.account_id != account_id:
                continue
            if current.apply_client_change(change) and await self.repo.save_read(current):
                applied.append(current)
            else:
                rejected.append(change.id)
        return applied, rejected

    async def mark_all_read(self, account_id: str) -> int:
        """"Mark all as read": every unread notification of the account."""
        return await self.repo.mark_read(account_id)

    async def mark_read_by_presence(self, p: Presence) -> int:
        """The user viewed what notifications are about, so they are done with them: marks read and resolved the
        notifications of what the active tab shows: its agent session (agent pane open), or its project's Review
        for `handin_ready`. Returns how many changed."""
        n = 0
        if p.agent_session_id and p.agent_open:
            n += await self.repo.mark_read(
                p.account_id, agent_session_id=p.agent_session_id, resolve=True,
                category=[NotificationCategory.TURN_ENDED.value, NotificationCategory.TURN_FAILED.value],
            )
        if p.project_id and p.section == "review":
            n += await self.repo.mark_read(
                p.account_id, project_id=p.project_id, category=NotificationCategory.HANDIN_READY.value, resolve=True,
            )
        return n

    async def mark_seen(self, account_id: str) -> int:
        """The user opened the notification list: everything in it stops counting as new."""
        return await self.repo.mark_seen(account_id)

    async def expire(self, older_than: timedelta) -> int:
        """Soft-deletes notifications older than `older_than` (the delete reaches the stream; a TTL index
        removes them a day later)."""
        return await self.repo.expire(older_than)
