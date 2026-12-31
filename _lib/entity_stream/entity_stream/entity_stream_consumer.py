import json
from datetime import datetime
from hashlib import sha256
from typing import Optional

from fastapi.encoders import jsonable_encoder

from entity_stream.engines.bus.base import BusEngine


class EntityStreamConsumer:
    engine: BusEngine
    stream_topic: str
    resume_token: Optional[str]
    postprocess_mapping: Optional[dict]
    postprocess_kwargs: Optional[dict]

    def __init__(
        self,
        engine: BusEngine,
        stream_topic: str,
        resume_token: Optional[str] = None,
        postprocess_mapping: Optional[dict] = None,
        postprocess_kwargs: Optional[dict] = None,
    ):
        self.engine = engine
        self.stream_topic = stream_topic
        self.resume_token = resume_token
        self.postprocess_mapping = postprocess_mapping or {}
        self.postprocess_kwargs = postprocess_kwargs or {}

    async def __aenter__(self):
        await self.engine.__aenter__()
        return self

    async def __aexit__(self, *excinfo):
        await self.stop()

    async def stop(self, reason=None):
        try:
            await self.engine.__aexit__(None, None, None)
        except Exception:
            pass

    async def consume(self):
        yield {"event_type": "time", "value": datetime.now().timestamp(), "resume_token": None}

        initial, last_offset = await self.engine.read_snapshot(self.stream_topic, self.resume_token)

        yielded_entities = {}  # entity id -> digest of what was sent last, to leave out repeats

        def postprocess_data(data, resume_token):
            entity_id = data["entity"]["id"]
            entity_origin = {key: value for key, value in data.items() if key != "initial_until"}
            digest = sha256(json.dumps(entity_origin, sort_keys=True).encode()).digest()
            if yielded_entities.get(entity_id) == digest:
                return None
            if data["event_type"] == "delete":
                yielded_entities.pop(entity_id, None)
            else:
                yielded_entities[entity_id] = digest
            data["resume_token"] = resume_token
            if data["entity_type"] in self.postprocess_mapping:
                schema = self.postprocess_mapping[data["entity_type"]]
                data["entity"].update(jsonable_encoder(schema.from_orm(
                    **self.postprocess_kwargs,
                    **(data.get("kwargs") or {})
                ).dict()))
            for key in ["stream_ids", "initial_until", "kwargs"]:
                try:
                    del data[key]
                except KeyError:
                    pass
            return data

        for key, initial_data in initial.items():
            if (
                initial_data.get("initial_until") is not None
                and datetime.fromtimestamp(initial_data["initial_until"]) < datetime.now()
            ):
                await self.engine.publish(self.stream_topic, key, None)
                continue
            initial_data["event_type"] = "initial"
            result = postprocess_data(initial_data, None)
            if result:
                yield result

        yield {"event_type": "initial_finished", "resume_token": last_offset}

        async for key, data, offset in self.engine.consume_chunked(self.stream_topic, resume_token=last_offset):
            data = postprocess_data(data, offset)
            if data:
                yield data
