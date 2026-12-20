import asyncio
import json
import logging
from typing import Any, AsyncGenerator, Dict, Optional, Tuple

import nats
from nats.js.api import ConsumerConfig, DeliverPolicy, KeyValueConfig
from nats.js.errors import BadRequestError, KeyNotFoundError

from entity_stream.engines.bus.base import BusEngine

_RESUME_TOKEN_KEY = "__resume_token__"

logger = logging.getLogger("entity_stream.nats")


class NatsBusEngine(BusEngine):
    def __init__(self, nats_url: str):
        self.nats_url = nats_url
        self._nc = None
        self._js = None
        self._watcher = None
        self._kv_cache: dict = {}

    async def __aenter__(self) -> "NatsBusEngine":
        self._nc = await nats.connect(self.nats_url)
        self._js = self._nc.jetstream()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        self._kv_cache.clear()
        if self._watcher:
            try:
                await self._watcher.stop()
            except Exception as e:
                logger.warning("Error stopping NATS watcher: %s", e)
            self._watcher = None
        if self._nc:
            try:
                await self._nc.close()
            except Exception as e:
                logger.warning("Error closing NATS connection: %s", e)
            self._nc = None

    async def publish(self, topic: str, key: bytes, value: Optional[bytes]) -> None:
        kv = await self._kv(topic)
        str_key = (key.decode() if isinstance(key, bytes) else key).replace(":", "_")
        if value is None:
            logger.debug("publish[%s]: delete key=%r", topic, str_key)
            await kv.delete(str_key)
        else:
            logger.debug("publish[%s]: put key=%r bytes=%d", topic, str_key, len(value))
            await kv.put(str_key, value)

    async def read_resume_token(self, topic: str) -> Optional[str]:
        kv = await self._kv(topic)
        try:
            entry = await kv.get(_RESUME_TOKEN_KEY)
            return entry.value.decode()
        except KeyNotFoundError:
            return None

    async def read_snapshot(
        self, topic: str, resume_token: Optional[str]
    ) -> Tuple[Dict[bytes, Any], str]:
        kv = await self._kv(topic)
        self._watcher = await kv.watchall()
        initial: Dict[bytes, Any] = {}
        last_revision = 0
        async for entry in self._watcher:
            if entry is None:
                break
            if entry.key.startswith("__"):
                continue
            key = entry.key.encode()
            if entry.operation is not None:
                initial.pop(key, None)
            else:
                initial[key] = json.loads(entry.value)
            if entry.revision > last_revision:
                last_revision = entry.revision
        return initial, str(last_revision)

    async def save_resume_token(self, topic: str, token: str) -> None:
        kv = await self._kv(topic)
        await kv.put(_RESUME_TOKEN_KEY, token.encode())

    async def consume_chunked(
        self,
        topic: str,
        group_id: Optional[str] = None,
        auto_offset_reset: str = "earliest",
        resume_token: Optional[str] = None,
    ) -> AsyncGenerator[Tuple[bytes, Dict, str], None]:
        if group_id is not None:
            # Durable pull consumer: NATS server persists the ack floor under
            # `group_id`, so on reconnect we resume from where we left off.
            # Pull consumers have no exclusive-binding restriction, so reconnects
            # never raise "consumer is already bound to a subscription".
            bucket = self._bucket(topic)
            stream = f"KV_{bucket}"
            subject = f"$KV.{bucket}.>"
            if resume_token is not None:
                config = ConsumerConfig(
                    deliver_policy=DeliverPolicy.BY_START_SEQUENCE,
                    opt_start_seq=int(resume_token) + 1,
                )
            else:
                deliver_policy = DeliverPolicy.ALL if auto_offset_reset == "earliest" else DeliverPolicy.NEW
                config = ConsumerConfig(deliver_policy=deliver_policy)
            logger.info(
                "consume_chunked[%s]: pull_subscribe durable=%r stream=%r subject=%r",
                topic, group_id, stream, subject,
            )
            sub = await self._js.pull_subscribe(
                subject,
                durable=group_id,
                stream=stream,
                config=config,
            )
            logger.info("consume_chunked[%s]: pull_subscribe ready", topic)
            _timeout_count = 0
            try:
                while True:
                    try:
                        msgs = await sub.fetch(batch=100, timeout=1.0)
                    except (nats.errors.TimeoutError, asyncio.TimeoutError):
                        # fetch() may raise a bare asyncio.TimeoutError (not the nats subclass)
                        _timeout_count += 1
                        if _timeout_count % 30 == 1:
                            logger.debug(
                                "consume_chunked[%s]: fetch timeout #%d (no new messages)",
                                topic, _timeout_count,
                            )
                        continue
                    _timeout_count = 0
                    logger.debug("consume_chunked[%s]: fetched %d message(s)", topic, len(msgs))
                    for msg in msgs:
                        seq = msg.metadata.sequence.stream
                        key = msg.subject[len(f"$KV.{bucket}."):]
                        if key.startswith("__"):
                            logger.debug("consume_chunked[%s]: skip system key=%r seq=%s", topic, key, seq)
                            await msg.ack()
                            continue
                        if msg.headers and "KV-Operation" in msg.headers:
                            logger.debug(
                                "consume_chunked[%s]: skip KV-Operation=%r key=%r seq=%s",
                                topic, msg.headers.get("KV-Operation"), key, seq,
                            )
                            await msg.ack()
                            continue
                        if not msg.data:
                            logger.debug("consume_chunked[%s]: skip empty data key=%r seq=%s", topic, key, seq)
                            await msg.ack()
                            continue
                        try:
                            payload = json.loads(msg.data)
                        except (ValueError, TypeError):
                            logger.warning(
                                "consume_chunked[%s]: skip non-JSON data key=%r seq=%s data=%r",
                                topic, key, seq, msg.data[:100],
                            )
                            await msg.ack()
                            continue
                        logger.debug("consume_chunked[%s]: yielding key=%r seq=%s", topic, key, seq)
                        yield key.encode(), payload, str(seq)
                        logger.debug("consume_chunked[%s]: acking seq=%s", topic, seq)
                        await msg.ack()
            finally:
                try:
                    await sub.unsubscribe()
                except Exception:
                    pass
        else:
            # Reuse the watcher left open by read_snapshot (consumer mode),
            # otherwise create a fresh one. resume_token seeks to a specific
            # revision when starting fresh (ignored when reusing a watcher).
            if self._watcher:
                watcher = self._watcher
                owned = False
            else:
                kv = await self._kv(topic)
                if resume_token is not None:
                    watcher = await kv.watch(">", start_revision=int(resume_token) + 1)
                else:
                    watcher = await kv.watchall()
                owned = True
            try:
                async for entry in watcher:
                    if entry is None:
                        continue
                    if entry.key.startswith("__") or entry.operation is not None:
                        continue
                    yield entry.key.encode(), json.loads(entry.value), str(entry.revision)
            finally:
                if owned:
                    await watcher.stop()

    def _bucket(self, topic: str) -> str:
        return topic.replace(".", "_")

    async def _kv(self, topic: str):
        bucket = self._bucket(topic)
        if bucket not in self._kv_cache:
            try:
                self._kv_cache[bucket] = await self._js.create_key_value(KeyValueConfig(bucket=bucket))
            except BadRequestError as exc:
                if exc.err_code == 10058:
                    # Bucket already exists with different configuration; bind to it
                    self._kv_cache[bucket] = await self._js.key_value(bucket)
                else:
                    raise
        return self._kv_cache[bucket]
