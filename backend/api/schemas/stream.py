from pydantic import BaseModel, Field

from api_interface.schemas.notifications import NotificationSchema, NotificationSettingsSchema

from api.schemas.account import AccountSchema, EditableAccountSchema
from api.schemas.project import ProjectSchema
from api.schemas.file_entry import FileEntrySchema


class StreamPushRequestSchema(BaseModel):
    account: list[EditableAccountSchema] = Field(default_factory=list)
    project: list[ProjectSchema] = Field(default_factory=list)
    file_entry: list[FileEntrySchema] = Field(default_factory=list)
    # Owned by the notifications service (proxied to it). `notification`: marking read.
    notification_settings: list[NotificationSettingsSchema] = Field(default_factory=list)
    notification: list[NotificationSchema] = Field(default_factory=list)


class StreamPushErrorSchema(BaseModel):
    """An entity the backend couldn't apply (e.g. its owning service is down). The backend doesn't know
    its previous state, so the client drops its local change and keeps the streamed value."""
    id: str
    error: str


class StreamPushResponseSchema(BaseModel):
    account: list[AccountSchema] = Field(default_factory=list)
    project: list[ProjectSchema] = Field(default_factory=list)
    file_entry: list[FileEntrySchema] = Field(default_factory=list)
    notification_settings: list[NotificationSettingsSchema] = Field(default_factory=list)
    notification: list[NotificationSchema] = Field(default_factory=list)
    # entity type -> entities that failed (see StreamPushErrorSchema).
    errors: dict[str, list[StreamPushErrorSchema]] = Field(default_factory=dict)
