from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from entity_stream.schemas.stream_event import StreamEventSchema, StreamEventType
from app.entities import Account
from app.entities.account import AccountSettings, CustomTheme
from common import IntDatetime


class AccountSettingsSchema(BaseModel):
    ui_split_sizes: list[float] = Field(default_factory=list)
    ui_agent_sizes: list[float] = Field(default_factory=list)
    ui_agent_open: bool = False
    theme_desktop: str = "darcula"
    theme_mobile: str = "darcula"
    language: str = "en"
    max_open_tabs_desktop: int = 10
    max_open_tabs_mobile: int = 2
    editor_font_size_desktop: int = 13
    editor_font_size_mobile: int = 13
    # UI scale in percent (50-200), separate per device class.
    ui_scale_desktop: int = 100
    ui_scale_mobile: int = 100
    # Mobile portrait: collapsed accordion tab sits at the bottom (Code, Review, Deploy).
    mobile_accordion_collapsed_bottom: bool = True
    # Editor on touch devices: hide indent guides only while scrolling fast (False = guides always visible).
    editor_hide_guides_at_high_speed: bool = True
    # Touch scroll speed (px/ms) above which guides are hidden; they come back below half of it.
    editor_guides_hide_speed: float = 2.0
    # Editor sticky scroll (pinned scope headers at the top of the editor).
    editor_sticky_scroll: bool = True
    # Touch fling tuning: friction per 60 fps frame, stop speed (px per frame) and release-speed window (ms).
    touch_inertia_friction: float = 0.97
    touch_inertia_stop_speed: float = 0.5
    touch_inertia_window_ms: float = 100.0
    # Touch scroll axis lock in the editor: movement (px) before the dominant axis is locked, dominant/other ratio needed to lock, perpendicular movement (px) that breaks the lock.
    touch_axis_lock_px: float = 8.0
    touch_axis_lock_ratio: float = 2.0
    touch_axis_escape_px: float = 20.0
    # Last agent picked in any tab; new agent sessions start with it. Empty = none yet / agent default.
    agent_last_backend: str = ""
    agent_last_model: str = ""
    agent_last_effort: str = ""
    # Agent pane team list (open / width in px).
    ui_team_list_open: bool = True
    ui_team_list_width: int = 220
    # User themes (see CustomTheme); a custom id may be stored in theme_desktop / theme_mobile.
    custom_themes: list[CustomTheme] = Field(default_factory=list, max_length=30)


class AgentStateSchema(BaseModel):
    state: Literal["connected", "offline", "never"]


class AccountSchema(BaseModel):
    id: str
    email: str
    full_name: str
    settings: AccountSettingsSchema
    updated_at: IntDatetime

    @classmethod
    def from_entity(cls, account: Account) -> "AccountSchema":
        return cls(
            id=account.id,
            email=account.email,
            full_name=account.full_name,
            settings=AccountSettingsSchema(**account.settings.model_dump()),
            updated_at=account.updated_at,
        )


class EditableAccountSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    settings: AccountSettingsSchema
    updated_at: IntDatetime

    def to_entity(self, account: Account) -> Account:
        updated = account.model_copy(deep=True)
        updated.settings = AccountSettings(**self.settings.model_dump())
        updated.updated_at = self.updated_at
        return updated


class AccountStreamEventSchema(StreamEventSchema):
    entity: AccountSchema

    @classmethod
    def from_debezium_event(cls, event: Any, event_type: StreamEventType):
        settings_data = event.get("settings", {})
        return cls(
            stream_ids=[event["_id"]],
            event_type=StreamEventType.DELETE if event.get("is_deleted") else event_type,
            entity_type="account",
            entity=AccountSchema(
                id=event["_id"],
                email=event.get("email", ""),
                full_name=event.get("full_name", ""),
                settings=AccountSettingsSchema(**(settings_data or {})),
                updated_at=event.get("updated_at"),
            )
        )


class RegisterRequestSchema(BaseModel):
    email: str
    password: str
    full_name: str


class SignInRequestSchema(BaseModel):
    email: str
    password: str


class AuthResponseSchema(BaseModel):
    token: str
    id: str
    email: str
    full_name: str


class AccountProfileSchema(BaseModel):
    id: str
    email: str
    full_name: str
    can_change_email: bool


class ChangeNameRequestSchema(BaseModel):
    full_name: str


class ChangePasswordRequestSchema(BaseModel):
    old_password: str
    new_password: str


class ChangeEmailRequestSchema(BaseModel):
    password: str
    new_email: str


class ConfirmEmailRequestSchema(BaseModel):
    token: str


class StreamKeySchema(BaseModel):
    account_id: str
    key: str
