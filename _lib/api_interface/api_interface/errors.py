"""Typed RPC errors.

A handler exception is serialized to a payload tagged with its type `code`
(the exception class name) plus its fields, so the peer can reconstruct a
typed error instead of pattern-matching a message string.

Domain exceptions subclass `RpcError` and declare their data as pydantic
dataclass fields; those fields are codegen'd to typed TypeScript error classes
(see frontend/app_store/errors) exactly like Observable models are codegen'd to
stores. `RpcError` subclasses `RuntimeError` so existing ``except RuntimeError``
handlers around RPC calls still catch them.

    @rpc_error
    class MergeConflictError(RpcError):
        files: list[str]
        def __str__(self) -> str:
            return f"merge conflict: {', '.join(self.files)}"
"""
from __future__ import annotations

import dataclasses
from typing import Any

from pydantic import TypeAdapter
from pydantic.dataclasses import dataclass as _pyd_dataclass

CODE_KEY = "code"  # reserved payload key: the exception type identifier
MESSAGE_KEY = "message"  # reserved payload key: the human-readable message


@_pyd_dataclass
class RpcError(RuntimeError):
    """Base for exceptions serialized to a typed RPC error payload.

    Subclasses are distinguished by `code` (their class name); declare data as
    pydantic dataclass fields and override `_message` for the wire message.
    """

    @property
    def code(self) -> str:
        return type(self).__name__

    def __str__(self) -> str:
        return self.code


def rpc_error(cls: type) -> type:
    """Decorator for `RpcError` subclasses that declare fields.

    Equivalent to `@pydantic.dataclasses.dataclass` but named for intent, so a
    subclass reads as a typed error rather than an incidental dataclass.
    """
    return _pyd_dataclass(cls)


def error_payload(error: str | BaseException) -> dict:
    """Build a JSON-serializable typed error payload from an exception or message.

    Shape: {code, message, **fields}. `code` is the exception class name (or a
    custom string code), `message` is str(exc), and an RpcError's declared
    fields are spread alongside them for the typed frontend class to read.
    """
    if isinstance(error, str):
        return {CODE_KEY: "RpcError", MESSAGE_KEY: error}

    raw_code = getattr(error, CODE_KEY, None)
    code = raw_code if isinstance(raw_code, str) and raw_code else type(error).__name__
    payload: dict[str, Any] = {CODE_KEY: code, MESSAGE_KEY: str(error)}

    if isinstance(error, RpcError):
        try:
            fields = TypeAdapter(type(error)).dump_python(error, mode="json")
        except Exception:
            fields = {f.name: getattr(error, f.name, None) for f in dataclasses.fields(error)}
        for key, value in fields.items():
            if key not in (CODE_KEY, MESSAGE_KEY):
                payload[key] = value
    return payload


class RemoteRpcError(RuntimeError):
    """A typed error reconstructed from an error frame received over RPC.

    Carries the originating peer's `code` and raw payload across a Python→Python
    hop. The payload's typed fields are available via `fields`.
    """

    def __init__(self, code: str, message: str, fields: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.fields = fields or {}

    @classmethod
    def from_payload(cls, payload: Any) -> "RemoteRpcError":
        if isinstance(payload, dict) and isinstance(payload.get(CODE_KEY), str):
            fields = {k: v for k, v in payload.items() if k not in (CODE_KEY, MESSAGE_KEY)}
            return cls(payload[CODE_KEY], payload.get(MESSAGE_KEY) or "", fields)
        # disconnect sentinels / legacy string payloads
        return cls("RpcError", payload if isinstance(payload, str) else str(payload))
