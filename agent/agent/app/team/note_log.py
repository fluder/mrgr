"""A member's notes history log: append-only JSONL lines beside the state note.

    notes/<member-id>.history.jsonl    {"at": "<UTC ISO>", "text": "<line>"} per line

The state note holds the present only (`mrgr notes write|set|append`); earlier lines
go here (`mrgr notes log`). The seed and `mrgr notes history` read the newest lines with
a count and character cap. The reads scan the file from the end in blocks, so a huge log
is never loaded in full.
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import date
from typing import Iterator

from . import storage

_BLOCK = 65536
_APPEND_LOCK = threading.Lock()
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def path(root: str, member_id: str) -> str:
    return os.path.join(root, "notes", f"{storage.safe_id(member_id)}.history.jsonl")


def line_text(text: str) -> str:
    """One log line: whitespace runs collapsed to single spaces, ends trimmed; "" if blank."""
    return " ".join((text or "").split())


def append(path_: str, record: dict) -> None:
    """Add one record as a line of its own: writes at once don't mix, and after a torn last
    line (a crash in the middle of a write) the new record starts on a fresh line."""
    data = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8", "replace")
    with _APPEND_LOCK:
        os.makedirs(os.path.dirname(path_), exist_ok=True)
        with open(path_, "a+b") as f:
            if f.seek(0, os.SEEK_END):
                f.seek(-1, os.SEEK_END)
                if f.read(1) != b"\n":
                    data = b"\n" + data
            f.write(data)


def validate_since(since: str) -> str:
    """A UTC day `YYYY-MM-DD`, or "" for none; ValueError with a clear message otherwise."""
    value = (since or "").strip()
    if not value:
        return ""
    if not _DAY.match(value):
        raise ValueError(f"--since needs a UTC day as YYYY-MM-DD, got {since!r}")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"--since is not a real day: {since!r}") from None
    return value


def _record(raw: bytes) -> dict | None:
    raw = raw.strip()
    if not raw:
        return None
    try:
        rec = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return None
    if not isinstance(rec, dict) or not isinstance(rec.get("text"), str):
        return None
    at = rec.get("at")
    if not isinstance(at, str):
        at = ""
    return {"at": at, "text": rec["text"]}


def _reverse(path_: str) -> Iterator[dict]:
    """Records newest first; a missing file yields nothing, a torn line is skipped."""
    try:
        f = open(path_, "rb")
    except OSError:
        return
    with f:
        f.seek(0, os.SEEK_END)
        pos = f.tell()
        buf = b""
        while pos > 0:
            size = min(_BLOCK, pos)
            pos -= size
            f.seek(pos)
            buf = f.read(size) + buf
            lines = buf.split(b"\n")
            buf = lines[0]
            for raw in reversed(lines[1:]):
                rec = _record(raw)
                if rec is not None:
                    yield rec
        rec = _record(buf)
        if rec is not None:
            yield rec


def _shown(rec: dict) -> str:
    return f"- [{rec['at']}] {rec['text']}"


def _fit(rec: dict, cap: int) -> dict:
    """The newest line when it alone is over the cap: its start, marked as cut. Without this one
    huge line would hide the whole log. The file keeps the full text."""
    over = len(_shown(rec)) - cap
    if over <= 0:
        return rec
    mark = f"… (cut, {len(rec['text'])} characters)"
    return {"at": rec["at"], "text": rec["text"][:max(0, len(rec["text"]) - over - len(mark))] + mark}


def seed_tail(path_: str, lines_cap: int, chars_cap: int) -> dict:
    """Newest whole lines that fit both caps, shown oldest first (only a newest line over the
    cap by itself is cut, see _fit):
    {"lines": [{"at", "text"}], "omitted": bool}. Limits <= 0 show none."""
    lines_cap = max(0, int(lines_cap or 0))
    chars_cap = max(0, int(chars_cap or 0))
    if not lines_cap or not chars_cap:
        any_line = next(_reverse(path_), None) is not None
        return {"lines": [], "omitted": False, "any": any_line}
    picked: list[dict] = []
    used, omitted, any_line = 0, False, False
    for rec in _reverse(path_):
        any_line = True
        if not picked:
            rec = _fit(rec, chars_cap)
        line = _shown(rec)
        if len(picked) >= lines_cap or used + len(line) > chars_cap:
            omitted = True
            break
        picked.append({"at": rec["at"], "text": rec["text"]})
        used += len(line)
    picked.reverse()
    return {"lines": picked, "omitted": omitted, "any": any_line}


def history(path_: str, search: str = "", since: str = "", lines_cap: int = 100,
            chars_cap: int = 8000) -> dict:
    """Filtered newest lines, oldest first within the selection, capped by count and chars.
    {"lines": [rendered], "omitted": bool, "any": bool, "matched": bool}."""
    since = validate_since(since)
    words = [w.lower() for w in (search or "").split() if w]
    lines_cap = max(0, int(lines_cap or 0))
    chars_cap = max(0, int(chars_cap or 0))
    picked: list[str] = []
    used, omitted, any_line, matched = 0, False, False, False
    for rec in _reverse(path_):
        any_line = True
        if since and rec["at"][:10] < since:
            continue
        low = rec["text"].lower()
        if words and not all(w in low for w in words):
            continue
        matched = True
        if not picked:
            rec = _fit(rec, chars_cap)
        line = _shown(rec)
        if len(picked) >= lines_cap or used + len(line) > chars_cap:
            omitted = True
            break
        picked.append(line)
        used += len(line)
    picked.reverse()
    return {"lines": picked, "omitted": omitted, "any": any_line, "matched": matched}
