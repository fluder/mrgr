from inspect import iscoroutine
import json
import logging
import traceback

from common.tracing import traced
from entity_stream.cdc_consumer import CDCConsumer
from entity_stream.schemas.stream_event import StreamEventSchema
from entity_stream.engines.bus.base import BusEngine
from fastapi.encoders import jsonable_encoder
from typing import Any

logger = logging.getLogger("cdc")
logger.setLevel(logging.INFO)


class EntityStreamSerializer:
    def __init__(
        self,
        entity_mapping: dict[Any, type[StreamEventSchema]],
        engine: BusEngine,
        cdc_topic: str,
        stream_topic_prefix: str,
        group_id: str = "entity_stream_serializer",
        auto_offset_reset: str = "earliest",
    ):
        self.entity_mapping = entity_mapping
        self.engine = engine
        self.stream_topic_prefix = stream_topic_prefix
        self._consumer = CDCConsumer(engine, cdc_topic, group_id, auto_offset_reset)

    async def run(self):
        logger.info(
            "Starting EntityStreamSerializer cdc_topic=%s stream_topic_prefix=%s group=%s",
            self._consumer.topic, self.stream_topic_prefix, self._consumer.group_id,
        )
        async with self.engine:
            async for key, event in self._consumer:
                try:
                    if event["collection"] not in self.entity_mapping:
                        logger.debug("Skipping unknown collection: %s", event["collection"])
                        continue
                    await self._handle(key, event)
                except Exception:
                    logger.error("Exception during serializing: %s", traceback.format_exc())

    @traced(name=lambda self, key, event: f"stream {event.get('collection')} {event.get('operation')}", kind="stream",
            attrs=lambda self, key, event: {"stream.collection": event.get("collection", ""),
                                            "stream.operation": event.get("operation", "")})
    async def _handle(self, key, event: dict) -> None:
        """One CDC event of a mapped collection -> its stream event, published to every stream it belongs to
        (a trace root per event when tracing is on)."""
        collection = event["collection"]
        entity_schema_class = self.entity_mapping[collection]
        logger.debug(
            "Processing %s event collection=%s key=%s",
            event["operation"], collection, key,
        )
        stream_event = entity_schema_class.from_debezium_event(
            event["document"], event_type=event["operation"]
        )
        if iscoroutine(stream_event):
            stream_event = await stream_event
        is_delete = event["operation"] == "delete"
        payload = json.dumps(jsonable_encoder(stream_event)).encode("utf8")
        for stream_id in stream_event.stream_ids:
            topic_name = f"{self.stream_topic_prefix}.{stream_id}"
            logger.info(
                "Publishing %s event topic=%s key=%s",
                event["operation"], topic_name, key,
            )
            await self.engine.publish(topic_name, key, payload)
            if is_delete:
                await self.engine.publish(topic_name, key, None)
