from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from common import IntDatetime
from entity_stream.schemas.stream_event import StreamEventSchema, StreamEventType
from app.entities import DeploymentService

__all__ = ["DeploymentServiceSchema", "DeploymentServiceStreamEventSchema"]


class DeploymentServiceSchema(BaseModel):
    id: str
    account_id: str
    name: str
    environment: str
    status: str
    updated_at: IntDatetime = Field(default_factory=datetime.now)
    is_deleted: bool = False

    def to_entity(self) -> DeploymentService:
        return DeploymentService(**self.model_dump())

    @classmethod
    def from_entity(cls, entity: DeploymentService) -> "DeploymentServiceSchema":
        return cls(**entity.model_dump())


class DeploymentServiceStreamEventSchema(StreamEventSchema):
    entity: DeploymentServiceSchema

    @classmethod
    def from_debezium_event(cls, event: Any, event_type: StreamEventType):
        return cls(
            stream_ids=[event["account_id"]],
            event_type=StreamEventType.DELETE if event.get("is_deleted") else event_type,
            entity_type="deployment_service",
            entity=DeploymentServiceSchema(
                id=event["_id"],
                **{k: v for k, v in event.items() if k != "_id"},
            ),
        )
