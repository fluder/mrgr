from typing import Any, Literal, Optional

from pydantic import BaseModel


class OpenSessionSchema(BaseModel):
    type: Literal["open_session"] = "open_session"
    session_id: str
    last_session_state: Optional[dict[str, Any]] = None


class CloseSessionSchema(BaseModel):
    type: Literal["close_session"] = "close_session"
    session_id: str


class SetCwdSchema(BaseModel):
    type: Literal["set_cwd"] = "set_cwd"
    cwd: str


class SelectProjectSchema(BaseModel):
    type: Literal["select_project"] = "select_project"
    project_id: str
