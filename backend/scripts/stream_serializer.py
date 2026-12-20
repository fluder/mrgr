# First, before any module it names: what is traced (nothing when tracing is off).
import instrumentation_stream_serializer  # noqa: F401  isort: skip
import asyncio
import logging.config
import traceback

from api.schemas.account import AccountStreamEventSchema
from api.schemas.project import ProjectStreamEventSchema
from api.schemas.file_entry import FileEntryStreamEventSchema
from api.schemas.deployment_service import DeploymentServiceStreamEventSchema
from entity_stream.entity_stream_serializer import EntityStreamSerializer
from entity_stream.engines.bus.nats import NatsBusEngine
import settings
from common.tracing import install_task_factory, setup_tracing

logging.config.dictConfig({**settings.LOGGING_CONFIG, "disable_existing_loggers": False})
setup_tracing("mrgr-stream-serializer")


async def main():
    install_task_factory()  # tasks never join the trace of the event that started them
    try:
        stream_serializer = EntityStreamSerializer(
            entity_mapping={
                "accounts": AccountStreamEventSchema,
                "projects": ProjectStreamEventSchema,
                "file_entries": FileEntryStreamEventSchema,
                "deployment_services": DeploymentServiceStreamEventSchema,
            },
            engine=NatsBusEngine(nats_url=settings.NATS_URL),
            cdc_topic=settings.NATS_CDC_TOPIC,
            stream_topic_prefix=settings.NATS_STREAM_TOPIC,
        )
        await stream_serializer.run()
    except Exception:
        traceback.print_exc()


if __name__ == "__main__":
    asyncio.run(main())
