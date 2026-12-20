from typing import Literal, Optional

from pydantic import BaseModel


class CreateClaudeCwdSessionSchema(BaseModel):
    type: Literal["create_claude_session"] = "create_claude_session"
    id: str = ""
    cwd: str | None = None
    backend: str = "json"
    model: str | None = None
    effort: str | None = None
    branch: str | None = None  # branch whose worktree the session runs in (None -> repo's current branch)


class RunCwdPromptSchema(BaseModel):
    type: Literal["run_prompt"] = "run_prompt"
    prompt: str
    claude_session_id: str
    cwd: str
    context_file_paths: list[str] = []
    readonly_mode: bool = False
    model: str | None = None
    effort: str | None = None


class AgentPermissionResponsePayloadSchema(BaseModel):
    id: str
    granted: int


class AgentPermissionResponseSchema(BaseModel):
    permission_response: AgentPermissionResponsePayloadSchema


class SessionInfoSchema(BaseModel):
    id: str
    cwd: Optional[str] = None
    is_alive: bool
    is_streaming: bool = False
    terminal_session_id: Optional[str] = None


class ProjectSessionsClaudeEventSchema(BaseModel):
    type: Literal["project_sessions"] = "project_sessions"
    session_id: str = ""
    sessions: list[SessionInfoSchema]


class ClaudePromptEventSchema(BaseModel):
    session_id: str = ""
    claude_session_id: str
    event_id: str = ""
    datetime: str = ""


class UserClaudePromptEventSchema(ClaudePromptEventSchema):
    type: Literal["user"] = "user"
    content: str


class TextClaudePromptEventSchema(ClaudePromptEventSchema):
    type: Literal["text"] = "text"
    content: str


class ToolUseClaudePromptEventSchema(ClaudePromptEventSchema):
    type: Literal["tool_use"] = "tool_use"
    tool_name: str
    tool_input: dict


class ProgressClaudePromptEventSchema(ClaudePromptEventSchema):
    type: Literal["progress"] = "progress"


class LogClaudePromptEventSchema(ClaudePromptEventSchema):
    type: Literal["log"] = "log"
    source: str
    path: str


class DoneClaudePromptEventSchema(ClaudePromptEventSchema):
    type: Literal["done"] = "done"


class PermissionRequestClaudePromptEventSchema(ClaudePromptEventSchema):
    type: Literal["permission_request"] = "permission_request"
    id: str
    tool_name: str
    tool_input: dict
    responded: bool = False




class CreateClaudeProjectSessionSchema(BaseModel):
    type: Literal["create_claude_session"] = "create_claude_session"
    id: str
    project_id: str
    backend: str = "json"
    model: str | None = None
    effort: str | None = None


class InterruptClaudeSessionSchema(BaseModel):
    type: Literal["interrupt_claude_session"] = "interrupt_claude_session"
    claude_session_id: str


class CloseClaudeSessionSchema(BaseModel):
    type: Literal["close_claude_session"] = "close_claude_session"
    claude_session_id: str


class RunProjectPromptSchema(BaseModel):
    type: Literal["run_prompt"] = "run_prompt"
    prompt: str
    claude_session_id: str
    project_id: str
    context_file_paths: list[str] = []
