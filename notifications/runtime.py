"""Process-wide components of the notifications service and its background loops."""
import asyncio
import logging
from datetime import timedelta

from pymongo import AsyncMongoClient

import settings
from common.tracing import traced, untraced
from api_interface.schemas.notifications import NotifyMessageSchema, PresenceMessageSchema
from app.entities import NotifyEvent, Presence
from app.services import (
    AuthService, NotificationDispatcher, NotificationSettingsService, NotificationsService, PresenceRegistry, PushSubscriptionsService,
)
from infra.backend_auth import BackendAuthClient
from infra.bus import NotificationsBus
from infra.repositories import (
    ConfigRepository, NotificationSettingsRepository, NotificationsRepository, PushSubscriptionsRepository,
)
from infra.webpush import WebPushSender

logger = logging.getLogger("notifications")

mongo_client = AsyncMongoClient(settings.MONGO_PATH)
db = mongo_client[settings.MONGO_DB]

notifications_repo = NotificationsRepository(db=db)
push_subscriptions_repo = PushSubscriptionsRepository(db=db)

# App services: the only thing the API layer uses.
notifications_service = NotificationsService(repo=notifications_repo)
push_service = PushSubscriptionsService(
    repo=push_subscriptions_repo,
    sender=WebPushSender(ConfigRepository(db), settings.VAPID_SUBJECT),
    expiration=timedelta(hours=settings.PUSH_SUBSCRIPTION_EXPIRATION_HOURS),
)
settings_service = NotificationSettingsService(repo=NotificationSettingsRepository(db=db))
auth_service = AuthService(
    client=BackendAuthClient(settings.BACKEND_URL, timeout=settings.BACKEND_TIMEOUT),
    cache_seconds=settings.AUTH_CACHE_SECONDS,
)
presence_registry = PresenceRegistry(ttl=timedelta(seconds=settings.PRESENCE_TTL_SECONDS))
bus = NotificationsBus(
    settings.NATS_URL,
    settings.NATS_NOTIFY_STREAM, settings.NATS_NOTIFY_SUBJECT,
    settings.NATS_PRESENCE_STREAM, settings.NATS_PRESENCE_SUBJECT,
)
dispatcher = NotificationDispatcher(
    notifications=notifications_service,
    push=push_service,
    settings=settings_service,
    presence=presence_registry,
)

_tasks: list[asyncio.Task] = []


async def _expire_loop() -> None:
    while True:
        try:
            n = await notifications_service.expire(timedelta(days=settings.NOTIFICATION_RETENTION_DAYS))
            if n:
                logger.info("expired %d notifications", n)
        except Exception:
            logger.exception("notification expiry failed")
        await asyncio.sleep(3600)


@traced(name=lambda account_id, msg: f"nats notify {msg.category}", kind="nats",
        attrs=lambda account_id, msg: {"notify.category": msg.category})
async def _on_notify(account_id: str, msg: NotifyMessageSchema) -> None:
    """One message of the notify queue (a trace root per message when tracing is on)."""
    await dispatcher.handle_notify(account_id, NotifyEvent.model_validate(msg.model_dump()))


async def _on_presence(msg: PresenceMessageSchema) -> None:
    await dispatcher.handle_presence(Presence.model_validate(msg.model_dump()))


async def start() -> None:
    try:
        await notifications_repo.ensure_indexes()
        await push_subscriptions_repo.ensure_indexes()
    except Exception:
        logger.exception("notification indexes")
    # Presence first, so the registry is (mostly) rebuilt before events are dispatched.
    # Presence messages are keep-alives (every open tab re-sends its own): not traced at all.
    _tasks.append(asyncio.create_task(untraced(bus.consume_presence, strict=True)(_on_presence)))
    await asyncio.sleep(1)
    _tasks.append(asyncio.create_task(bus.consume_notify(_on_notify)))
    _tasks.append(asyncio.create_task(_expire_loop()))


async def stop() -> None:
    for t in _tasks:
        t.cancel()
    await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()
    await bus.close()
    await auth_service.client.close()
