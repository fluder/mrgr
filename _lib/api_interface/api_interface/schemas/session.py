from typing import Any, Literal, Optional

from pydantic import BaseModel


class SessionChangeEventSchema(BaseModel):
    """Payload of a `change_event` message streaming one RFC 6902 JSON Patch op
    from an observable `Session` (see `agent.app.session.Session.stream_changes`)."""

    type: Literal["session_change"] = "session_change"
    op: Literal["add", "remove", "replace", "move", "copy", "test"]
    path: str
    value: Any = None
    from_path: Optional[str] = None


class SessionChangeBatchEventSchema(BaseModel):
    """Payload streaming a batch of RFC 6902 ops that were produced by the same
    synchronous Python mutation and must be applied atomically on the frontend."""

    type: Literal["session_change_batch"] = "session_change_batch"
    ops: list[SessionChangeEventSchema]
