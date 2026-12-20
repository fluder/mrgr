from entity_stream.engines.bus.base import BusEngine


class CDCConsumer:
    """Async iterable over CDC entries from a bus engine topic."""

    def __init__(self, engine: BusEngine, topic: str, group_id: str, auto_offset_reset: str = "earliest") -> None:
        self.engine = engine
        self.topic = topic
        self.group_id = group_id
        self.auto_offset_reset = auto_offset_reset

    async def __aiter__(self):
        async for key, event, _ in self.engine.consume_chunked(self.topic, self.group_id, self.auto_offset_reset):
            yield key, event
