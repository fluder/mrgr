from enum import Enum

from pydantic import BaseModel


class MsgType(str, Enum):
    request = "request"
    response = "response"
    stream_response = "stream_response"
    stream_response_done = "stream_response_done"
    change_event = "change_event"
    error = "error"
    session_snapshot = "session_snapshot"


class ObservableRpcEnvelopeSchema(BaseModel):
    request_id: str | None = None  # omitted for server-initiated pushes
    session_id: str | None = None  # stamped by the backend router; not set by browser or agent
    msg_type: MsgType | None = None  # same value repeated on every frame of one logical message
    req_type: str | None = None  # mirrors payload["type"]; transport-stamped, not caller-supplied -- enables pre-reassembly routing
    chunk_id: str | None = None  # uuid, same across all frames of one logical message
    chunk_end: bool | None = None  # True on the last (or only) frame; False on intermediate frames
    data: str | None = None  # JSON-serialized payload (Any), or a 512 KB slice of it
    traceparent: str | None = None  # W3C trace context of the sender's span, on request frames only; omitted when tracing is off
