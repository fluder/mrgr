import json
import logging
import traceback
from typing import Any, AsyncGenerator, Dict, Optional, Tuple

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer, TopicPartition
from aiokafka.admin import AIOKafkaAdminClient
from aiokafka.admin.config_resource import ConfigResource, ConfigResourceType

from entity_stream.engines.bus.base import BusEngine

logger = logging.getLogger("cdc")

_MAX_CHUNK_SIZE = 5000
_TOPIC_CONFIG = {
    "segment.ms": "60000",
    "delete.retention.ms": "60000",
    "min.compaction.lag.ms": "60000",
    "max.compaction.lag.ms": "60000",
    "cleanup.policy": "compact",
}


class KafkaBusEngine(BusEngine):
    def __init__(self, bootstrap_servers: str, configure_topics: bool = True):
        self.bootstrap_servers = bootstrap_servers
        self.configure_topics = configure_topics
        self._producer: Optional[AIOKafkaProducer] = None
        self._consumer: Optional[AIOKafkaConsumer] = None
        self._seen_topics: set = set()

    async def __aenter__(self) -> "KafkaBusEngine":
        self._producer = AIOKafkaProducer(
            bootstrap_servers=self.bootstrap_servers,
            max_request_size=32777216,
            metadata_max_age_ms=30000000,
            retry_backoff_ms=1000,
        )
        await self._producer.start()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._consumer:
            try:
                await self._consumer.stop()
            except Exception:
                pass
        if self._producer:
            try:
                await self._producer.stop()
            except Exception:
                pass
        self._consumer = self._producer = None

    async def publish(self, topic: str, key: bytes, value: Optional[bytes]) -> None:
        await self._producer.send_and_wait(topic, value, key=key)
        if self.configure_topics and topic not in self._seen_topics:
            await self._configure_topic(topic)
            self._seen_topics.add(topic)

    async def read_resume_token(self, topic: str) -> Optional[str]:
        config_topic = topic + ".config"
        consumer = AIOKafkaConsumer(
            config_topic,
            bootstrap_servers=self.bootstrap_servers,
            auto_offset_reset="earliest",
            enable_auto_commit=False,
        )
        await consumer.start()
        partition = list(consumer.assignment())[0]
        highwater_offset = (await consumer.end_offsets([partition]))[partition]
        if highwater_offset == 0:
            await consumer.stop()
            return None
        consumer.seek(partition, highwater_offset - 1)
        resume_token = None
        try:
            async for msg in consumer:
                if msg.value:
                    resume_token = json.loads(msg.value.decode()).get("resume_token")
                break
        finally:
            await consumer.stop()
        return resume_token

    async def read_snapshot(
        self, topic: str, resume_token: Optional[str]
    ) -> Tuple[Dict[bytes, Any], str]:
        tp = TopicPartition(topic, 0)
        self._consumer = AIOKafkaConsumer(
            bootstrap_servers=self.bootstrap_servers,
            metadata_max_age_ms=30000000,
            retry_backoff_ms=1000,
            consumer_timeout_ms=1000,
        )
        self._consumer.assign([tp])
        await self._consumer.start()
        last_offset = (await self._consumer.end_offsets([tp]))[tp]
        self._consumer.seek(tp, int(resume_token) if resume_token else 0)
        initial: Dict[bytes, Any] = {}
        deleted: set = set()
        try:
            if last_offset > 0:
                async for msg in self._consumer:
                    if msg.value is None:
                        if msg.offset == last_offset - 1:
                            break
                        continue
                    data = json.loads(msg.value)
                    if data["event_type"] in ["update", "insert"]:
                        initial[msg.key] = data
                        deleted.discard(msg.key)
                    else:
                        initial.pop(msg.key, None)
                        deleted.add(msg.key)
                    if msg.offset == last_offset - 1:
                        break
        except Exception:
            traceback.print_exc()
        for key in deleted:
            await self._producer.send(topic, None, key=key)
        return initial, str(last_offset)

    async def save_resume_token(self, topic: str, token: str) -> None:
        config_topic = topic + ".config"
        await self._producer.send_and_wait(
            config_topic,
            json.dumps({"resume_token": token}).encode(),
            key=b"0",
        )

    async def consume_chunked(
        self,
        topic: str,
        group_id: Optional[str] = None,
        auto_offset_reset: str = "earliest",
        resume_token: Optional[str] = None,
    ) -> AsyncGenerator[Tuple[bytes, Dict, str], None]:
        consumer_kwargs: Dict[str, Any] = dict(
            bootstrap_servers=self.bootstrap_servers,
            auto_offset_reset=auto_offset_reset,
            enable_auto_commit=False,
        )
        if group_id:
            consumer_kwargs["group_id"] = group_id
        self._consumer = AIOKafkaConsumer(topic, **consumer_kwargs)
        await self._consumer.start()
        tp = TopicPartition(topic, 0)
        if resume_token:
            self._consumer.seek(tp, int(resume_token))
        last_offset = (await self._consumer.end_offsets([tp]))[tp]
        logger.debug("Starting chunked consumption topic=%s last_offset=%d", topic, last_offset)
        buf: Dict[bytes, Any] = {}
        i = 0
        async for msg in self._consumer:
            i += 1
            buf[msg.key] = msg
            if msg.offset >= last_offset - 1 or i >= _MAX_CHUNK_SIZE:
                logger.debug("Flushing chunk: %d unique keys offset=%d", len(buf), msg.offset)
                for item in buf.values():
                    yield item.key, json.loads(item.value), str(item.offset)
                if group_id:
                    await self._consumer.commit()
                buf = {}
                i = 0
                last_offset = (await self._consumer.end_offsets([tp]))[tp]

    async def _configure_topic(self, topic: str) -> None:
        admin = AIOKafkaAdminClient(bootstrap_servers=self.bootstrap_servers)
        await admin.start()
        try:
            resource = ConfigResource(ConfigResourceType.TOPIC, topic, configs=_TOPIC_CONFIG)
            await admin.alter_configs([resource])
        except Exception:
            logger.error("Error configuring topic %s", topic, exc_info=True)
        finally:
            await admin.close()
