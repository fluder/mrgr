"""Publishes the service's entities (CDC of `mrgr_notifications`) to the per-account stream that the
frontend reads through backend-api's SSE (`stream.<account_id>`)."""
import asyncio
import logging.config
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# First, before any module it names: what is traced (nothing when tracing is off).
import instrumentation_stream_serializer  # noqa: F401  isort: skip

from api.schemas import NotificationSettingsStreamEventSchema, NotificationStreamEventSchema
from entity_stream.entity_stream_serializer import EntityStreamSerializer
from entity_stream.engines.bus.nats import NatsBusEngine
import settings
from common.tracing import install_task_factory, setup_tracing

logging.config.dictConfig({**settings.LOGGING_CONFIG, "disable_existing_loggers": False})
setup_tracing("mrgr-notifications-stream-serializer")


async def main():
    install_task_factory()  # tasks never join the trace of the event that started them
    try:
        await EntityStreamSerializer(
            entity_mapping={
                "notifications": NotificationStreamEventSchema,
                "notification_settings": NotificationSettingsStreamEventSchema,
            },
            engine=NatsBusEngine(nats_url=settings.NATS_URL),
            cdc_topic=settings.NATS_CDC_TOPIC,
            stream_topic_prefix=settings.NATS_STREAM_TOPIC,
        ).run()
    except Exception:
        traceback.print_exc()
        raise


if __name__ == "__main__":
    asyncio.run(main())
