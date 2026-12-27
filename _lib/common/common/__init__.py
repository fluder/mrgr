import json
import re
from datetime import datetime
from typing import Annotated, Any, Union

from pydantic import BeforeValidator, PlainSerializer

from .observable import (
    _TrackedList,
    _TrackedDict,
    _json_pointer_escape,
    _NO_ORIGINAL,
    ENTITY_TAG_KEY,
    Observable,
    ObservableRoot,
    _ObservableMixin,  # backward-compat alias for Observable
    is_observable,
)


_URL_USERINFO = re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s]+@")


_URL_SECRET = re.compile(r"(?i)([?&][\w-]*(?:token|key|secret|passw|auth)[\w-]*=)[^&\s'\"]+")


def mask_url_credentials(text: str) -> str:
    """text with the user info of every URL in it masked: 'https://user:token@host/x' ->
    'https://***@host/x', and '?token=...' as '?token=***' (for logs, trace attributes and error texts)."""
    return _URL_SECRET.sub(r"\1***", _URL_USERINFO.sub(r"\1***@", text)) if "://" in text else text


def brief_value(value: Any, max_val: int = 80, *, size_only: bool = False) -> Any:
    """A stand-in, safe for logs and trace attributes, for a value that may hold file contents
    or secrets: None, bools and numbers as they are, short one-line strings as they are (unless
    size_only), anything longer, nested or other by type and size ('<str N chars>', '<dict N>')."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if not size_only and len(value) <= max_val and "\n" not in value:
            return mask_url_credentials(value)
        return f"<str {len(value)} chars>"
    if isinstance(value, (dict, list, tuple, set, bytes)):
        return f"<{type(value).__name__} {len(value)}>"
    return f"<{type(value).__name__}>"


_SECRET_NAME = re.compile(r"token|passw|secret|private_key|cookie|^auth|_auth|credential|api_key|^remote_url$", re.IGNORECASE)


def brief_args(args: "list[tuple[str, Any]]") -> "dict[str, Any]":
    """brief_value of a call's arguments (name, value), in call order. Only the first string
    argument (a path, id or name) is shown; later strings may be contents (write_file) or
    secrets and are shown by size only. An argument whose name looks secret (token, password,
    secret, private_key, cookie, auth, remote_url...) is shown by size only in any position."""
    out: dict[str, Any] = {}
    seen_str = False
    for name, value in args:
        secret = isinstance(value, str) and bool(_SECRET_NAME.search(name))
        out[name] = brief_value(value, size_only=secret or (seen_str and isinstance(value, str)))
        seen_str = seen_str or isinstance(value, str)
    return out


def log_brief(value: Any, max_val: int = 80) -> str:
    """brief_value for a log line: values shown as they are in repr, stand-ins bare."""
    brief = brief_value(value, max_val)
    return repr(brief) if brief is value else str(brief)


def _short(text: str, max_val: int) -> str:
    return text[:max_val] + "…" if len(text) > max_val else text


def log_preview(payload: Any, max_val: int = 120) -> str:
    """Log output of a request: top-level scalars (long strings truncated); nested
    values only by type and size, never their content (may hold file contents/secrets)."""
    if not isinstance(payload, dict):
        return _short(mask_url_credentials(str(payload)), max_val)
    truncated = {
        k: (_short(mask_url_credentials(v), max_val) if isinstance(v, str)
            else log_brief(v) if isinstance(v, (dict, list, tuple)) else v)
        for k, v in payload.items()
    }
    return json.dumps(truncated)


def _parse_timestamp(v: Union[str, int, float, datetime]) -> datetime:
    if isinstance(v, str):
        return datetime.fromisoformat(v).replace(tzinfo=None)
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v)
    if isinstance(v, datetime):
        return v.replace(tzinfo=None)
    return v


IntDatetime = Annotated[
    datetime,
    BeforeValidator(_parse_timestamp),
    PlainSerializer(lambda v: v.timestamp(), return_type=float, when_used="json"),
]
