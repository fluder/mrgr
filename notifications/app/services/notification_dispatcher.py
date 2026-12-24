import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Optional
from urllib.parse import urlencode

from app.entities import Notification, NotificationCategory, NotifyEvent, Presence
from app.services.notification_settings import NotificationSettingsService
from app.services.notifications import NotificationsService
from app.services.presence_registry import PresenceRegistry
from app.services.push_subscriptions import PushSubscriptionsService

logger = logging.getLogger("notifications")

__all__ = ["NotificationDispatcher"]


@dataclass
class NotificationDispatcher:
    """Turns incoming events (notify queue) into the timeline + Web Push, by preferences and presence."""
    notifications: NotificationsService
    push: PushSubscriptionsService
    settings: NotificationSettingsService
    presence: PresenceRegistry

    async def handle_notify(self, account_id: str, event: NotifyEvent) -> None:
        prefs = await self.settings.get(account_id)
        project_id = event.project_id

        # Muted notifications still go to the timeline, but as read and without push.
        enabled = prefs.allows(event.category, project_id)
        watching = self.presence.is_watching(account_id, event.category, project_id, event.agent_session_id)
        now = datetime.now()
        title = f"{event.project_name}: {event.title}" if event.project_name else event.title
        # A `separate` event gets its own row; the others share one per category and session.
        collapse_session = None if event.data.get("separate") else event.agent_session_id
        notification = Notification(
            id=Notification.make_id(account_id, event.category, collapse_session, event.id),
            account_id=account_id,
            event_id=event.id,
            category=event.category,
            project_id=project_id,
            agent_session_id=event.agent_session_id,
            title=title,
            body=event.body,
            url=self._deep_link(event.category, project_id, event.agent_session_id),
            data=event.data,
            created_at=now,
            # Already seen (the user is looking at it) or muted: doesn't count as unread.
            read_at=None if enabled and not watching else now,
            updated_at=now,
        )
        # Atomic: a redelivered / re-sent event (same event_id) is not stored or pushed twice.
        if not await self.notifications.store(notification):
            logger.info("notification %s: event %s already dispatched", notification.id, event.id)
            return
        should_push = enabled and not watching
        if should_push:
            await self.push.send(account_id, notification)
        logger.info("notification %s (%s) enabled=%s watching=%s push=%s", notification.id, event.category, enabled, watching, should_push)

    async def handle_presence(self, p: Presence) -> None:
        """Presence from the stream: update the registry; an active tab resolves what it shows."""
        self.presence.apply(p)
        if self.presence.is_active(p):
            await self.notifications.mark_read_by_presence(p)

    @staticmethod
    def _deep_link(category: str, project_id: Optional[str], agent_session_id: Optional[str]) -> str:
        """Where the notification leads: `/?project=..&agent_session=..`, plus `&section=review` for `handin_ready`."""
        params = {}
        if project_id:
            params["project"] = project_id
        if agent_session_id:
            params["agent_session"] = agent_session_id
        if category == NotificationCategory.HANDIN_READY:
            params["section"] = "review"
        return "/?" + urlencode(params) if params else "/"
