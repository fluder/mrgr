from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from common import IntDatetime
from entity_stream.schemas.stream_event import StreamEventSchema, StreamEventType
from app.entities import FileEntry

__all__ = ["FileEntrySchema", "FileEntryStreamEventSchema"]


class FileEntrySchema(BaseModel):
    id: str
    account_id: str
    path: str
    is_dir: bool = False
    is_empty: bool = False
    modified_at: IntDatetime = Field(default_factory=datetime.now)
    is_deleted: bool = False
    created_at: IntDatetime = Field(default_factory=datetime.now)
    updated_at: IntDatetime = Field(default_factory=datetime.now)

    def to_entity(self) -> FileEntry:
        return FileEntry(**self.model_dump())

    @classmethod
    def from_entity(cls, entity: FileEntry) -> "FileEntrySchema":
        return cls(**entity.model_dump())


class FileEntryStreamEventSchema(StreamEventSchema):
    entity: FileEntrySchema

    @classmethod
    def from_debezium_event(cls, event: Any, event_type: StreamEventType):
        return cls(
            stream_ids=[event["account_id"]],
            initial_until=datetime(1970, 1, 1),
            event_type=StreamEventType.DELETE if event.get("is_deleted") else event_type,
            entity_type="file_entry",
            entity=FileEntrySchema(
                id=event["_id"],
                **{k: v for k, v in event.items() if k != "_id"},
            ),
        )
