"""SocketClient: the connection of quick.py to mrgr-agent's Unix socket, with the standard library only.

The same protocol as ws_client.py (ObservableRPC over WebSocket, see docs/observable-rpc-protocol.md),
as far as one call at a time needs it."""

import binascii
import json
import os
import socket
import time

from .client import CallError, connect_failed, connect_query

_OPEN_TIMEOUT = 10.0
# An agent that hangs with an open socket, as in the full client (the defaults of websockets):
_PING_AFTER = 20.0  # seconds without a sign of the agent until it is asked for one
_PONG_WAIT = 20.0  # and until the connection counts as closed
_CHUNK = 256 * 1024 - 512  # characters of data per frame: at most doubled by the second escaping, so below 512 KB
_CLOSED = "mrgr-agent closed the connection"
_POLICY_VIOLATION = 1008  # close code, e.g. for another session's socket
_CONTINUATION, _TEXT, _CLOSE, _PING, _PONG = 0, 1, 8, 9, 10


class SocketClient:
    """Opening it sends nothing (OSError: no agent there); the first request does the handshake."""

    def __init__(self, base: str) -> None:
        self._base = base
        self._buffer = bytearray()
        self.connected = False
        self.used = False  # a request was sent, maybe only a part of it
        self._sock = socket.socket(socket.AF_UNIX)
        try:
            self._sock.settimeout(_OPEN_TIMEOUT)
            self._sock.connect("/" + base[len("unix:"):].lstrip("/"))
        except OSError:
            self._sock.close()
            raise

    def request(self, chain: list[dict], timeout: float | None):
        if not self.connected:
            self._handshake()
        self.used = True
        deadline = None if timeout is None else time.monotonic() + timeout
        try:
            return self._call({"type": "rpc_call", "chain": chain}, deadline)
        except TimeoutError:
            raise CallError("TimeoutError", f"no reply from mrgr-agent within {timeout:g}s") from None
        except OSError as exc:
            raise CallError("RpcError", _CLOSED) from exc

    def close(self) -> None:
        if self.connected:
            try:
                self._send(_CLOSE, (1000).to_bytes(2, "big"))
            except (OSError, CallError):
                pass
        self._sock.close()

    def _handshake(self) -> None:
        query = connect_query(os.environ.get("MRGR_AGENT_SESSION_ID"))
        key = binascii.b2a_base64(os.urandom(16), newline=False).decode()  # only guards against caching proxies
        request = (f"GET /{'?' if query else ''}{query} HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\n"
                   f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        deadline = time.monotonic() + _OPEN_TIMEOUT
        try:
            self._sock.sendall(request.encode())
            while (end := self._buffer.find(b"\r\n\r\n")) < 0:
                self._receive(deadline)
        except TimeoutError:
            connect_failed(self._base, TimeoutError("timed out during opening handshake"))
        except OSError:
            connect_failed(self._base, OSError("did not receive a valid HTTP response"))
        status = bytes(self._buffer[:end]).split(b"\r\n")[0].split(b" ")
        if status[0] != b"HTTP/1.1" or len(status) < 2:
            connect_failed(self._base, OSError("did not receive a valid HTTP response"))
        if status[1] != b"101":
            connect_failed(self._base, OSError(f"server rejected WebSocket connection: HTTP {status[1].decode()}"))
        del self._buffer[:end + 4]
        self.connected = True

    def _call(self, payload: dict, deadline: float | None):
        request_id, chunk_id = os.urandom(16).hex(), os.urandom(16).hex()
        data = json.dumps(payload)
        for i in range(0, len(data), _CHUNK):
            envelope = {"request_id": request_id, "msg_type": "request", "req_type": payload["type"],
                        "chunk_id": chunk_id, "chunk_end": i + _CHUNK >= len(data), "data": data[i:i + _CHUNK]}
            self._send(_TEXT, json.dumps(envelope).encode(), deadline)
        parts: dict[str, list[str]] = {}
        items: list = []
        while True:
            envelope = json.loads(self._message(deadline))
            if envelope.get("request_id") != request_id:
                continue  # e.g. the late answer of a call that timed out
            parts.setdefault(envelope.get("chunk_id"), []).append(envelope.get("data") or "")
            if not envelope.get("chunk_end"):
                continue
            raw = "".join(parts.pop(envelope.get("chunk_id")))
            answer = json.loads(raw) if raw else None
            if envelope["msg_type"] == "error":
                raise _call_error(answer)
            if envelope["msg_type"] == "response":
                return answer
            if envelope["msg_type"] == "stream_response_done":
                return items
            items.append(answer)

    def _message(self, deadline: float | None) -> bytes:
        """The next text message; answers pings on the way."""
        message = b""
        while True:
            opcode, final, body = self._frame(deadline)
            if opcode == _CLOSE and body[:2] == _POLICY_VIOLATION.to_bytes(2, "big"):  # refused, with the reason
                close = f"{_POLICY_VIOLATION} (policy violation) {body[2:].decode()}"
                raise CallError("RpcError", f"{_CLOSED}: received {close}; then sent {close}")
            if opcode == _CLOSE:
                raise ConnectionError(_CLOSED)
            if opcode == _PING:
                self._send(_PONG, body, deadline)
            elif opcode in (_TEXT, _CONTINUATION):
                message += body
                if final:
                    return message

    def _frame(self, deadline: float | None) -> tuple[int, bool, bytes]:
        # Taken from the buffer only once complete: a call that times out leaves the stream readable.
        while True:
            head, size = 2, self._buffer[1] & 127 if len(self._buffer) > 1 else 0
            if size > 125:
                head = 4 if size == 126 else 10
                size = int.from_bytes(self._buffer[2:head], "big")
            if len(self._buffer) >= head and len(self._buffer) >= head + size:
                first, body = self._buffer[0], bytes(self._buffer[head:head + size])
                del self._buffer[:head + size]
                return first & 15, bool(first & 128), body
            self._receive(deadline)

    def _receive(self, deadline: float | None) -> None:
        data = self._wait(deadline, _PING_AFTER)
        if data is None:
            self._send(_PING, b"", deadline)
            data = self._wait(deadline, _PONG_WAIT)
        if not data:
            self._sock.close()  # nothing more on it, or the next request would wait again
            raise ConnectionError(_CLOSED)
        self._buffer += data

    def _wait(self, deadline: float | None, longest: float) -> bytes | None:
        """What arrives next, b"" at the end of the stream; None: nothing within `longest` seconds."""
        self._limit(deadline, longest)
        try:
            return self._sock.recv(256 * 1024)
        except TimeoutError:
            if deadline is not None and time.monotonic() >= deadline:
                raise
            return None

    def _send(self, opcode: int, body: bytes, deadline: float | None = None) -> None:
        size = len(body)
        if size < 126:
            head = bytes([128 | opcode, 128 | size])
        elif size < 65536:
            head = bytes([128 | opcode, 128 | 126]) + size.to_bytes(2, "big")
        else:
            head = bytes([128 | opcode, 128 | 127]) + size.to_bytes(8, "big")
        self._limit(deadline, _PING_AFTER + _PONG_WAIT)
        try:
            self._sock.sendall(head + bytes(4) + body)  # a client must mask; the zero mask changes nothing
        except BaseException as exc:  # timed out, Ctrl-C: half a frame may be out, nothing can follow it
            self._sock.close()
            if isinstance(exc, ConnectionError):
                raise CallError("RpcError", f"{_CLOSED}: no close frame received or sent") from exc
            if isinstance(exc, TimeoutError) and (deadline is None or time.monotonic() < deadline):
                raise ConnectionError(_CLOSED) from exc
            raise

    def _limit(self, deadline: float | None, longest: float) -> None:
        left = longest if deadline is None else min(longest, deadline - time.monotonic())
        if left <= 0:
            raise TimeoutError
        self._sock.settimeout(left)


def _call_error(payload) -> CallError:
    """Like RemoteRpcError.from_payload."""
    if isinstance(payload, dict) and isinstance(payload.get("code"), str):
        fields = {k: v for k, v in payload.items() if k not in ("code", "message")}
        return CallError(payload["code"], payload.get("message") or "", fields)
    return CallError("RpcError", payload if isinstance(payload, str) else str(payload))
