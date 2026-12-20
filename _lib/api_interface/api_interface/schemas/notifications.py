# TODO: this should be split across directories corresponding to actual service (notifications / backend-api)

"""Inter-service contract of notifications:

- agent → backend-api: `notify` request on the agent connection (`NotifySchema` → `NotifyAckSchema`);
- browser tab → backend-api: `presence` request on the client connection (`PresenceSchema`);
- backend-api → notifications service, over NATS JetStream (`NotificationsBusContract`):
  `NotifyMessageSchema` on the notify work queue, `PresenceMessageSchema` on the presence stream;
- backend-api → notifications service, internal HTTP API `/internal/...` (account in `X-Account-Id`);
  the same request/response schemas are used by backend-api's public `/api/notifications/*`;
- notifications service → frontend, through the entity stream: `NotificationSchema`,
  `NotificationSettingsSchema` (entity types `notification`, `notification_settings`).
"""
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from common import IntDatetime

__all__ = [
    "NotificationsBusContract",
    "NotifySchema", "NotifyAckSchema", "PresenceSchema", "PresenceAckSchema",
    "NotifyMessageSchema", "PresenceMessageSchema",
    "NotificationSchema", "NotificationSettingsSchema",
    "NotificationsStreamPushSchema", "EntityErrorSchema",
    "VapidKeySchema", "SubscribeSchema", "SubscribedSchema", "UnsubscribeSchema",
    "TestPushSchema", "OkSchema", "UpdatedCountSchema", "SentCountSchema",
]


# ── NATS ─────────────────────────────────────────────────────────────────────

class NotificationsBusContract:
    """Stream names, subjects and limits of the two NATS inputs of the notifications service.
    The service owns the streams (adds / updates them); backend-api only creates them when missing,
    so that it can publish before the service has ever started. Both build them from these values."""
    NOTIFY_STREAM = "notifications"
    NOTIFY_SUBJECT = "notify"
    # Work queue: a message is removed once acked; re-sent event ids are dropped within the window.
    NOTIFY_DUPLICATE_WINDOW_SECONDS = 24 * 3600.0
    NOTIFY_MAX_AGE_SECONDS = 7 * 24 * 3600.0

    PRESENCE_STREAM = "presence"
    PRESENCE_SUBJECT = "presence"
    # Last message per tab, kept for an hour (a restarted service replica rebuilds its registry from it).
    PRESENCE_MAX_AGE_SECONDS = 3600.0

    @staticmethod
    def notify_subject(prefix: str, account_id: str, category: str) -> str:
        return f"{prefix}.{account_id}.{category}"

    @staticmethod
    def presence_subject(prefix: str, account_id: str, tab_id: str) -> str:
        return f"{prefix}.{account_id}.{tab_id}"

    @staticmethod
    def account_from_subject(subject: str) -> str:
        return subject.split(".")[1]


class NotifyMessageSchema(BaseModel):
    """backend-api → notify queue: the agent's event plus the project the backend resolved for it
    (projects are owned by the backend). Published with `Nats-Msg-Id` = `id`."""
    id: str
    category: str
    title: str
    body: str = ""
    project_id: Optional[str] = None
    project_name: Optional[str] = None
    agent_session_id: Optional[str] = None
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[datetime] = None


class PresenceMessageSchema(BaseModel):
    """backend-api → presence stream: what a browser tab shows (`tab_id` = its client connection id);
    `gone` when the tab disconnected."""
    account_id: str
    tab_id: str
    project_id: Optional[str] = None
    agent_session_id: Optional[str] = None
    section: Optional[str] = None
    agent_open: bool = False
    visible: bool = False
    focused: bool = False
    gone: bool = False
    at: datetime = Field(default_factory=datetime.now)


# ── Observable RPC (agent / tab → backend-api) ──────────────────────────────

class NotifySchema(BaseModel):
    """agent → backend-api `notify` (agent-wide request, no session). The account is the connection's."""
    model_config = ConfigDict(extra="ignore")

    type: Literal["notify"] = "notify"
    id: str
    category: str
    title: str
    body: str = ""
    project_path: Optional[str] = None
    managed_repo_url: Optional[str] = None
    agent_session_id: Optional[str] = None
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[datetime] = None


class NotifyAckSchema(BaseModel):
    """The agent drops the event from its outbox on this."""
    id: str
    queued: bool = True


class PresenceSchema(BaseModel):
    """browser tab → backend-api `presence`: what the tab shows right now."""
    model_config = ConfigDict(extra="ignore")

    type: Literal["presence"] = "presence"
    project_id: Optional[str] = None
    agent_session_id: Optional[str] = None
    section: Optional[str] = None
    agent_open: bool = False
    visible: bool = False
    focused: bool = False


class PresenceAckSchema(BaseModel):
    ok: bool = True


# ── Entities (entity stream) ────────────────────────────────────────────────

class NotificationSchema(BaseModel):
    """Writable by the client through the stream push: `read_at` only, and only while the row still holds
    `event_id` (a newer event for the same collapse key replaces the content and makes it unread again)."""
    model_config = ConfigDict(extra="ignore")

    id: str
    account_id: str
    # The event whose content the row holds.
    event_id: str = ""
    category: str
    project_id: Optional[str] = None
    agent_session_id: Optional[str] = None
    title: str
    body: str = ""
    url: str = "/"
    data: dict[str, Any] = Field(default_factory=dict)
    created_at: IntDatetime
    read_at: Optional[IntDatetime] = None
    seen_at: Optional[IntDatetime] = None
    resolved_at: Optional[IntDatetime] = None
    updated_at: IntDatetime = Field(default_factory=datetime.now)
    is_deleted: bool = False


class NotificationSettingsSchema(BaseModel):
    """One per account (`id` = account id). Categories missing from `categories` are on."""
    model_config = ConfigDict(extra="ignore")

    id: str
    account_id: str = ""
    enabled: bool = True
    categories: dict[str, bool] = Field(default_factory=dict)
    muted_projects: list[str] = Field(default_factory=list)
    updated_at: IntDatetime
    is_deleted: bool = False


# ── Internal HTTP API (backend-api → notifications service) ─────────────────

class EntityErrorSchema(BaseModel):
    """A pushed entity change that wasn't applied; the client drops it and keeps what the stream shows."""
    id: str
    error: str


class NotificationsStreamPushSchema(BaseModel):
    """`POST /internal/stream/` request and response: the service's entities in a stream push (proxied by
    backend-api's `POST /api/stream/`). The response holds the stored state of each applied entity, and in
    `errors` (entity type -> entities) the changes that weren't applied (e.g. marking read a notification that
    a newer event replaced, or that is already read)."""
    notification_settings: list[NotificationSettingsSchema] = Field(default_factory=list)
    notification: list[NotificationSchema] = Field(default_factory=list)
    errors: dict[str, list[EntityErrorSchema]] = Field(default_factory=dict)


class VapidKeySchema(BaseModel):
    public_key: str


class SubscribeSchema(BaseModel):
    endpoint: str
    keys: dict[str, str]


class SubscribedSchema(BaseModel):
    id: str


class UnsubscribeSchema(BaseModel):
    endpoint: str


class TestPushSchema(BaseModel):
    title: str = "Test notification"
    body: str = "Notifications work on this device."


class OkSchema(BaseModel):
    ok: bool = True


class UpdatedCountSchema(BaseModel):
    updated: int


class SentCountSchema(BaseModel):
    sent: int
