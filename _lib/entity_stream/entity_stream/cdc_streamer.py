import json
import logging
from typing import Optional

from common.tracing import traced

from entity_stream.engines.db.base import CDCEngine
from entity_stream.engines.bus.base import BusEngine

try:
    import pymongo
except ImportError:
    MongoCDCEngine = None
else:
    from entity_stream.engines.db.mongo import MongoCDCEngine

try:
    import psycopg2
except ImportError:
    PostgresCDCEngine = None
else:
    from entity_stream.engines.db.postgres import PostgresCDCEngine

logger = logging.getLogger("consumer")


class CDCStreamer:
    """Watches a database via a CDCEngine and publishes events to a BusEngine topic."""

    def __init__(self, engine: CDCEngine, bus: BusEngine, topic: str) -> None:
        self.engine = engine
        self.bus = bus
        self.topic = topic
        self.resume_token = None

    async def watch_database(self):
        async with self.bus:
            self.resume_token = await self.bus.read_resume_token(self.topic)
            logger.info(f"Starting watch_database, resume_token={self.resume_token}")

            if self.resume_token:
                self.engine.set_resume_token(self.resume_token)

            try:
                async with self.engine as cdc:
                    count = 0
                    async for key, event, resume_token in cdc.events():
                        await self._publish(key, event, resume_token)
                        count += 1
                        if count % 100 == 0:
                            logger.info(
                                "Published %d events to %s (resume_token=%s)",
                                count, self.topic, self.resume_token,
                            )
            except Exception as e:
                logger.error(f"Error in watch_database: {e}", exc_info=True)
                raise

    @traced(name=lambda self, key, event, resume_token: f"cdc {event.get('collection')} {event.get('operation')}", kind="cdc",
            attrs=lambda self, key, event, resume_token: {"cdc.collection": event.get("collection") or "",
                                                          "cdc.operation": event.get("operation") or ""})
    async def _publish(self, key, event: dict, resume_token: Optional[str]) -> None:
        """One database change -> the CDC topic, then its resume token (a trace root per change when tracing is on)."""
        logger.debug(
            "Publishing event: topic=%s key=%s operation=%s collection=%s",
            self.topic, key,
            event.get("operation"), event.get("collection"),
        )
        await self.bus.publish(
            self.topic,
            key.encode() if isinstance(key, str) else key,
            json.dumps(event, default=str).encode(),
        )
        if resume_token:
            await self.bus.save_resume_token(self.topic, resume_token)
            self.resume_token = resume_token
