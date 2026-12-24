import hashlib
import random
from datetime import datetime
from typing import Optional

import jwt
from pydantic import BaseModel, Field, field_validator

import settings
from app.entities.account_id_token import AccountIdToken

__all__ = ["Account"]


class CustomTheme(BaseModel):
    """A user theme: a built-in theme (base) plus colour overrides for the changed tokens only."""
    id: str = Field(max_length=40)
    name: str = Field(max_length=40)
    base: str = Field(max_length=32)
    colors: dict[str, str] = Field(default_factory=dict, max_length=40)

    @field_validator("colors")
    @classmethod
    def _short_values(cls, v: dict[str, str]) -> dict[str, str]:
        if any(len(k) > 32 or len(x) > 32 for k, x in v.items()):
            raise ValueError("colour token or value too long")
        return v


class AccountSettings(BaseModel):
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


class Account(BaseModel):
    id: str
    email: str
    password_hash: Optional[str] = None
    full_name: str = ""
    settings: AccountSettings = Field(default_factory=AccountSettings)
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    is_deleted: bool = False
    # Has an agent of this account ever connected. Sign-up stores False; a document without the field counts as True.
    agent_ever_connected: bool = True

    def merge(self, other: "Account"):
        self.settings = other.settings
        self.updated_at = other.updated_at

    def set_password(self, password: str):
        self.password_hash = hashlib.sha512(password.encode("utf8")).hexdigest()

    def check_password(self, password: str) -> bool:
        return self.password_hash == hashlib.sha512(password.encode("utf8")).hexdigest()

    def generate_token(self) -> AccountIdToken:
        payload = {
            "iss": settings.APP_TOKEN_ISSUER,
            "sub": self.id,
            "email": self.email,
            "iat": int(datetime.now().timestamp()),
            "r": random.randint(1, 10000),
        }
        return AccountIdToken(
            token=jwt.encode(payload, settings.APP_TOKEN_SECRET, algorithm="HS256"),
            account_id=self.id,
        )
