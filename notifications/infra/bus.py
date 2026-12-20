"""The service's NATS inputs, both published by backend-api (which never waits for this service).
Contract (names, subjects, limits, message schemas): `api_interface.schemas.notifications`.

- notify queue (`NotifyMessageSchema`): one durable pull consumer shared by all replicas, so each event is
  dispatched by one of them; unacked ones are redelivered.
- presence stream (`PresenceMessageSchema`): every replica reads all of it with an ordered (ephemeral) consumer
  starting at the last message per subject, so a (re)started replica rebuilds its in-memory registry at once.

The stream configs are owned here (add or update on connect); backend-api only creates them when missing."""
import asyncio
import logging
from typing import Awaitable, Callable

import nats
from nats.errors import TimeoutError as NatsTimeoutError
from nats.js.api import ConsumerConfig, DeliverPolicy, DiscardPolicy, RetentionPolicy, StreamConfig
from nats.js.errors import NotFoundError

from api_interface.schemas.notifications import NotificationsBusContract as Contract, NotifyMessageSchema, PresenceMessageSchema

logger = logging.getLogger("notifications")

__all__ = ["NotificationsBus"]

_DURABLE = "notification_dispatcher"


class NotificationsBus:
    def __init__(self, nats_url: str, notify_stream: str, notify_subject: str, presence_stream: str, presence_subject: str):
        self._url = nats_url
        self.notify_stream = notify_stream
        self.notify_subject = notify_subject
        self.presence_stream = presence_stream
        self.presence_subject = presence_subject
        self._nc = None
        self._js = None
        self._lock = asyncio.Lock()

    def stream_configs(self) -> list[StreamConfig]:
        return [
            StreamConfig(
                name=self.notify_stream,
                subjects=[f"{self.notify_subject}.>"],
                retention=RetentionPolicy.WORK_QUEUE,
                duplicate_window=Contract.NOTIFY_DUPLICATE_WINDOW_SECONDS,
                max_age=Contract.NOTIFY_MAX_AGE_SECONDS,
            ),
            StreamConfig(
                name=self.presence_stream,
                subjects=[f"{self.presence_subject}.>"],
                retention=RetentionPolicy.LIMITS,
                max_msgs_per_subject=1,
                max_age=Contract.PRESENCE_MAX_AGE_SECONDS,
                discard=DiscardPolicy.OLD,
            ),
        ]

    async def consume_notify(self, handler: Callable[[str, NotifyMessageSchema], Awaitable[None]]) -> None:
        """Runs forever: `handler(account_id, event)`; failures are redelivered (max 5 times)."""
        while True:
            try:
                js = await self._connect()
                psub = await js.pull_subscribe(
                    f"{self.notify_subject}.>", durable=_DURABLE, stream=self.notify_stream,
                    config=ConsumerConfig(ack_wait=60, max_deliver=5),
                )
                logger.info("notify consumer ready")
                while True:
                    try:
                        msgs = await psub.fetch(10, timeout=5)
                    except (NatsTimeoutError, asyncio.TimeoutError):
                        continue
                    for msg in msgs:
                        try:
                            account_id = Contract.account_from_subject(msg.subject)
                            await handler(account_id, NotifyMessageSchema.model_validate_json(msg.data))
                            await msg.ack()
                        except Exception:
                            logger.exception("notification dispatch failed subject=%s", msg.subject)
                            await msg.nak(delay=5)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("notify consumer failed; restarting in 5s")
                await self._reset()
                await asyncio.sleep(5)

    async def consume_presence(self, handler: Callable[[PresenceMessageSchema], Awaitable[None]]) -> None:
        """Runs forever: replays the last presence of every tab, then follows new ones."""
        while True:
            try:
                js = await self._connect()
                queue: asyncio.Queue = asyncio.Queue()

                async def _cb(msg):
                    await queue.put(msg)

                sub = await js.subscribe(
                    f"{self.presence_subject}.>", cb=_cb, ordered_consumer=True,
                    config=ConsumerConfig(deliver_policy=DeliverPolicy.LAST_PER_SUBJECT),
                )
                logger.info("presence consumer ready")
                try:
                    while True:
                        msg = await queue.get()
                        try:
                            await handler(PresenceMessageSchema.model_validate_json(msg.data))
                        except Exception:
                            logger.exception("presence handling failed subject=%s", msg.subject)
                finally:
                    try:
                        await sub.unsubscribe()
                    except Exception:
                        pass
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("presence consumer failed; restarting in 5s")
                await self._reset()
                await asyncio.sleep(5)

    async def close(self) -> None:
        if self._nc is not None:
            await self._nc.close()

    async def _connect(self):
        async with self._lock:
            if self._js is not None and self._nc is not None and self._nc.is_connected:
                return self._js
            self._nc = await nats.connect(self._url, max_reconnect_attempts=-1)
            self._js = self._nc.jetstream()
            for config in self.stream_configs():
                try:
                    await self._js.stream_info(config.name)
                    await self._js.update_stream(config)
                except NotFoundError:
                    await self._js.add_stream(config)
            return self._js

    async def _reset(self) -> None:
        async with self._lock:
            self._js = None
