"""Chunking/reassembly for `ObservableRpcEnvelopeSchema.data`.

Shared by every side of the ObservableRPC protocol (agent, backend) that
speaks in terms of a `(msg_type, payload)` pair instead of raw envelopes --
see `docs/observable-rpc-protocol.md` for the wire format this implements.
"""

import json
import uuid
from typing import Any

from .schemas.proto import ObservableRpcEnvelopeSchema, MsgType

CHUNK_SIZE = 512 * 1024  # 512 KB per frame


def build_frames(
    payload: Any,
    msg_type: MsgType,
    *,
    request_id: str | None = None,
    session_id: str | None = None,
    traceparent: str | None = None,
) -> list[ObservableRpcEnvelopeSchema]:
    """Split *payload* into envelope frames sharing one `chunk_id`.
    `req_type` mirrors `payload["type"]` for pre-reassembly routing; `traceparent` goes on every frame."""
    data = json.dumps(payload)
    req_type = payload.get("type") if isinstance(payload, dict) else None
    chunk_id = str(uuid.uuid4())
    frames: list[ObservableRpcEnvelopeSchema] = []
    i = 0
    while i < len(data) or i == 0:
        end = min(i + CHUNK_SIZE, len(data))
        # Shrink slice until the serialized envelope fits within CHUNK_SIZE.
        # json.dumps re-escapes the data string field (" → \", \ → \\), so a
        # CHUNK_SIZE-char slice can produce a larger wire frame. Size is
        # measured in UTF-8 bytes: `data` is ASCII, but model_dump_json writes
        # non-ASCII metadata (request_id, session_id, req_type) unescaped.
        while True:
            frame = ObservableRpcEnvelopeSchema(
                request_id=request_id,
                session_id=session_id,
                msg_type=msg_type,
                req_type=req_type,
                chunk_id=chunk_id,
                chunk_end=end >= len(data),
                data=data[i:end],
                traceparent=traceparent,
            )
            wire_len = len(frame.model_dump_json(exclude_none=True).encode())
            if wire_len <= CHUNK_SIZE or end <= i + 1:
                break
            end = i + max(1, int((end - i) * (CHUNK_SIZE / wire_len) * 0.9))
        frames.append(frame)
        if end >= len(data):
            break
        i = end
    return frames


class PayloadTooLargeError(Exception):
    """Raised by `ChunkReassembler.feed()` when a chunk_id's total exceeds max_size."""

    def __init__(self, chunk_id: str, size: int, max_size: int) -> None:
        super().__init__(f"payload for chunk_id={chunk_id!r} exceeds max_size ({size} > {max_size} bytes)")
        self.chunk_id = chunk_id
        self.size = size
        self.max_size = max_size


class ChunkReassembler:
    """Buffers frames by `chunk_id`, yields `(msg_type, payload)` on chunk_end.
    `max_size` bounds buffered bytes per chunk_id; leave unset where unneeded
    (e.g. the agent, which only reassembles its own trusted backend's traffic)."""

    def __init__(self, max_size: int | None = None) -> None:
        self._buffers: dict[str, list[str]] = {}
        self._sizes: dict[str, int] = {}
        self.max_size = max_size

    def feed(self, envelope: ObservableRpcEnvelopeSchema) -> tuple[MsgType, Any] | None:
        chunk_id = envelope.chunk_id or ""
        data = envelope.data or ""
        if self.max_size is not None:
            size = self._sizes.get(chunk_id, 0) + len(data)
            if size > self.max_size:
                self._buffers.pop(chunk_id, None)
                self._sizes.pop(chunk_id, None)
                raise PayloadTooLargeError(chunk_id, size, self.max_size)
            self._sizes[chunk_id] = size
        parts = self._buffers.setdefault(chunk_id, [])
        parts.append(data)
        if not envelope.chunk_end:
            return None
        self._sizes.pop(chunk_id, None)
        raw = "".join(self._buffers.pop(chunk_id))
        payload = json.loads(raw) if raw else None
        return envelope.msg_type, payload
