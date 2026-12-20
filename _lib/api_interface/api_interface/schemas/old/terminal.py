from typing import Literal, Optional

from pydantic import BaseModel

from .claude import ClaudePromptEventSchema


class TerminalSessionInfoSchema(BaseModel):
    id: str
    cwd: Optional[str] = None
    is_alive: bool
    claude_session_id: Optional[str] = None


class ProjectTerminalSessionsEventSchema(BaseModel):
    type: Literal["project_terminal_sessions"] = "project_terminal_sessions"
    session_id: str = ""
    sessions: list[TerminalSessionInfoSchema]


class CreateTerminalSessionSchema(BaseModel):
    type: Literal["create_terminal_session"] = "create_terminal_session"
    terminal_session_id: str


class AttachTerminalSessionSchema(BaseModel):
    type: Literal["attach_terminal_session"] = "attach_terminal_session"
    terminal_session_id: str


class DetachTerminalSessionSchema(BaseModel):
    type: Literal["detach_terminal_session"] = "detach_terminal_session"
    terminal_session_id: str


class TerminalInputSchema(BaseModel):
    type: Literal["terminal_input"] = "terminal_input"
    terminal_session_id: str
    data: str


class TerminalResizeSchema(BaseModel):
    type: Literal["terminal_resize"] = "terminal_resize"
    terminal_session_id: str
    rows: int
    cols: int


class CloseTerminalSessionSchema(BaseModel):
    type: Literal["close_terminal_session"] = "close_terminal_session"
    terminal_session_id: str


class GenerateTerminalCommandSchema(BaseModel):
    type: Literal["generate_terminal_command"] = "generate_terminal_command"
    prompt: str
    terminal_session_id: str
    project_id: str


class GenerateTerminalCommandCwdSchema(BaseModel):
    type: Literal["generate_terminal_command"] = "generate_terminal_command"
    prompt: str
    terminal_session_id: str
    cwd: str


class TerminalCommandEventSchema(ClaudePromptEventSchema):
    type: Literal["terminal_command"] = "terminal_command"
    command: str
    explanation: str
