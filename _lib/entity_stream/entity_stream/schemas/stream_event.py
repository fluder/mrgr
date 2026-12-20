from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel

from common import IntDatetime


class StreamEventType(str, Enum):
    UPDATE = "update"
    DELETE = "delete"
    CHECKPOINT = "checkpoint"


class StreamEventSchema(BaseModel):
    stream_ids: list[str]
    initial_until: Optional[IntDatetime] = None
    event_type: StreamEventType
    entity_type: Optional[str] = None
    entity: Any
    kwargs: Optional[Any] = None

    @classmethod
    def from_debezium_event(cls, *args, **kwargs):
        raise NotImplementedError()
