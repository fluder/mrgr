"""Context variable for the agent session that initiated the current CLI deploy call."""
from contextvars import ContextVar

_caller_session_id: ContextVar[str | None] = ContextVar("_caller_session_id", default=None)
