"""Producer side of the notifications service's NATS inputs. backend-api only publishes here and never
waits for the notifications service, so `notify` / `presence` keep working while it is down (the
streams buffer them). Contract (names, subjects, limits, message schemas): `api_interface.schemas.notifications`.

- notify: `NotifyMessageSchema` on the work queue, `Nats-Msg-Id` = event id (re-sends are dropped);
- presence: `PresenceMessageSchema`, last message per tab.

The notifications service owns the stream configs (it adds or updates them); here they are only created
when missing, from the same contract, so that publishing works before the service has ever started."""
import asyncio
import logging

import nats
from nats.js.api import DiscardPolicy, RetentionPolicy, StreamConfig
from nats.js.errors import NotFoundError

from api_interface.schemas.notifications import NotificationsBusContract as Contract, NotifyMessageSchema, PresenceMessageSchema

logger = logging.getLogger("services")

__all__ = ["NotificationQueue"]


class NotificationQueue:
    def __init__(self, nats_url: str, notify_stream: str, notify_subject: str, presence_stream: str, presence_subject: str):
        self._url = nats_url
        self._notify_stream = notify_stream
        self._notify_subject = notify_subject
        self._presence_stream = presence_stream
        self._presence_subject = presence_subject
        self._nc = None
        self._js = None
        self._lock = asyncio.Lock()

    async def publish_notify(self, account_id: str, message: NotifyMessageSchema) -> None:
        js = await self._connect()
        await js.publish(
            Contract.notify_subject(self._notify_subject, account_id, message.category),
            message.model_dump_json().encode(),
            headers={"Nats-Msg-Id": message.id},
        )

    async def publish_presence(self, message: PresenceMessageSchema) -> None:
        js = await self._connect()
        await js.publish(
            Contract.presence_subject(self._presence_subject, message.account_id, message.tab_id),
            message.model_dump_json().encode(),
        )

    async def close(self) -> None:
        if self._nc is not None:
            await self._nc.close()

    def _stream_configs(self) -> list[StreamConfig]:
        return [
            StreamConfig(
                name=self._notify_stream,
                subjects=[f"{self._notify_subject}.>"],
                retention=RetentionPolicy.WORK_QUEUE,
                duplicate_window=Contract.NOTIFY_DUPLICATE_WINDOW_SECONDS,
                max_age=Contract.NOTIFY_MAX_AGE_SECONDS,
            ),
            StreamConfig(
                name=self._presence_stream,
                subjects=[f"{self._presence_subject}.>"],
                retention=RetentionPolicy.LIMITS,
                max_msgs_per_subject=1,
                max_age=Contract.PRESENCE_MAX_AGE_SECONDS,
                discard=DiscardPolicy.OLD,
            ),
        ]

    async def _connect(self):
        async with self._lock:
            if self._js is not None and self._nc is not None and self._nc.is_connected:
                return self._js
            self._nc = await nats.connect(self._url, max_reconnect_attempts=-1)
            self._js = self._nc.jetstream()
            for config in self._stream_configs():
                try:
                    await self._js.stream_info(config.name)
                except NotFoundError:
                    await self._js.add_stream(config)
            return self._js
