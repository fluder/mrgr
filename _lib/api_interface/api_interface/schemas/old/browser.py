from typing import Literal, Optional

from pydantic import BaseModel


# ── server → agent commands ───────────────────────────────────────────────────

class CreateBrowserSessionSchema(BaseModel):
    type: str = "create_browser_session"
    browser_session_id: str

class DestroyBrowserSessionSchema(BaseModel):
    type: str = "destroy_browser_session"
    browser_session_id: str

class StartBrowserStreamSchema(BaseModel):
    type: str = "start_browser_stream"
    browser_session_id: str

class StopBrowserStreamSchema(BaseModel):
    type: str = "stop_browser_stream"
    browser_session_id: str

class ProlongBrowserStreamSchema(BaseModel):
    type: str = "prolong_browser_stream"
    browser_session_id: str

class BrowserNavigateSchema(BaseModel):
    type: str = "browser_navigate"
    browser_session_id: str
    url: str

# ── input events: frontend → backend → agent ─────────────────────────────────

class BrowserMouseMoveSchema(BaseModel):
    type: str = "browser_mouse_move"
    browser_session_id: str
    x: int
    y: int

class BrowserMouseButtonSchema(BaseModel):
    type: str = "browser_mouse_button"
    browser_session_id: str
    button: int
    pressed: bool

class BrowserScrollSchema(BaseModel):
    type: str = "browser_scroll"
    browser_session_id: str
    dx: float
    dy: float

class BrowserKeySchema(BaseModel):
    type: str = "browser_key"
    browser_session_id: str
    keysym: int
    pressed: bool

class BrowserResizeSchema(BaseModel):
    type: str = "browser_resize"
    browser_session_id: str
    width: int
    height: int
    mobile: bool = False

class BrowserSetQualitySchema(BaseModel):
    type: str = "browser_set_quality"
    browser_session_id: str
    bitrate: int
    framerate: int

# ── agent → server events ─────────────────────────────────────────────────────

class BrowserSessionStateSchema(BaseModel):
    type: str = "browser_session_state"
    browser_session_id: str
    is_alive: bool
    is_streaming: bool
    whep_url: str | None = None

class BrowserCursorUpdateSchema(BaseModel):
    type: str = "browser_cursor_update"
    browser_session_id: str
    css_cursor: str

class BrowserConsoleExecuteSchema(BaseModel):
    type: str = "browser_console_execute"
    browser_session_id: str
    expression: str

# ── agent → server CDP events ─────────────────────────────────────────────────

class BrowserNetworkRequestSchema(BaseModel):
    type: str = "browser_network_request"
    browser_session_id: str
    request_id: str
    url: str
    method: str
    headers: dict[str, str]
    post_data: Optional[str] = None
    resource_type: str
    timestamp: float

class BrowserNetworkResponseSchema(BaseModel):
    type: str = "browser_network_response"
    browser_session_id: str
    request_id: str
    status: int
    status_text: str
    headers: dict[str, str]
    mime_type: str
    timestamp: float

class BrowserNetworkBodySchema(BaseModel):
    type: str = "browser_network_body"
    browser_session_id: str
    request_id: str
    body: str
    base64_encoded: bool
    truncated: bool

class BrowserNetworkFailedSchema(BaseModel):
    type: str = "browser_network_failed"
    browser_session_id: str
    request_id: str
    error_text: str
    timestamp: float

class BrowserConsoleEntrySchema(BaseModel):
    type: str = "browser_console_entry"
    browser_session_id: str
    level: str
    text: str
    timestamp: float

class BrowserConsoleResultSchema(BaseModel):
    type: str = "browser_console_result"
    browser_session_id: str
    expression: str
    result: Optional[str] = None
    error: Optional[str] = None

class BrowserSessionInfoSchema(BaseModel):
    id: str
    cwd: Optional[str] = None
    current_url: Optional[str] = None
    is_alive: bool
    is_streaming: bool

class ProjectBrowserSessionsEventSchema(BaseModel):
    type: Literal["project_browser_sessions"] = "project_browser_sessions"
    session_id: str = ""
    sessions: list[BrowserSessionInfoSchema]
