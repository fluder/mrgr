"""Stream events of the service's entities. The entity schemas themselves (and the rest of the
inter-service contract) are declared in `api_interface.schemas.notifications`."""
from typing import Any

from api_interface.schemas.notifications import NotificationSchema, NotificationSettingsSchema
from app.entities import Notification, NotificationSettings
from entity_stream.schemas.stream_event import StreamEventSchema, StreamEventType

__all__ = [
    "NotificationStreamEventSchema", "NotificationSettingsStreamEventSchema",
    "settings_to_schema", "settings_from_schema", "notification_to_schema", "notification_from_schema",
]


def settings_to_schema(s: NotificationSettings) -> NotificationSettingsSchema:
    return NotificationSettingsSchema.model_validate(s.model_dump())


def settings_from_schema(schema: NotificationSettingsSchema, account_id: str) -> NotificationSettings:
    return NotificationSettings(**{**schema.model_dump(), "id": account_id, "account_id": account_id})


def notification_to_schema(n: Notification) -> NotificationSchema:
    return NotificationSchema.model_validate(n.model_dump())


def notification_from_schema(schema: NotificationSchema, account_id: str) -> Notification:
    return Notification(**{**schema.model_dump(), "account_id": account_id})


class NotificationStreamEventSchema(StreamEventSchema):
    entity: NotificationSchema

    @classmethod
    def from_debezium_event(cls, event: Any, event_type: StreamEventType):
        fields = NotificationSchema.model_fields
        return cls(
            stream_ids=[event["account_id"]],
            event_type=StreamEventType.DELETE if event.get("is_deleted") else event_type,
            entity_type="notification",
            entity=NotificationSchema(id=event["_id"], **{k: v for k, v in event.items() if k in fields and k != "id"}),
        )


class NotificationSettingsStreamEventSchema(StreamEventSchema):
    entity: NotificationSettingsSchema

    @classmethod
    def from_debezium_event(cls, event: Any, event_type: StreamEventType):
        entity = NotificationSettings(id=event["_id"], **{k: v for k, v in event.items() if k != "_id"})
        return cls(
            stream_ids=[entity.account_id],
            event_type=StreamEventType.DELETE if entity.is_deleted else event_type,
            entity_type="notification_settings",
            entity=settings_to_schema(entity),
        )
