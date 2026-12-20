"""On-disk team messages of a project: an append-only log.

    messages.jsonl   one record per line, appended:
                       {"m": {...message}}                  a new message
                       {"u": "<id>", "set": {"state": ...}}  a change to one (state, read)
    messages.json    the older format (one JSON list): read before the log, deleted by the first
                     compaction.

Loading folds the records in order (a torn last line, e.g. after a crash mid-append, is skipped).
When the log grows past 2 x the cap it is compacted: the last `cap` messages and every message
still open are written again atomically. The functions are blocking: call them through
asyncio.to_thread.
"""
from __future__ import annotations

import json
import os
from typing import Callable, Optional

from agent.app.agent.history_store import write_atomic

OPEN_STATES = ("queued", "held", "paused")


def is_open(state: str, recipient: str, read: bool) -> bool:
    """Still waiting for something: to be delivered, or to be read by the user."""
    return state in OPEN_STATES or (recipient == "user" and not read)


def log_path(root: str) -> str:
    return os.path.join(root, "messages.jsonl")


def old_path(root: str) -> str:
    return os.path.join(root, "messages.json")


def append(root: str, records: list[dict]) -> None:
    if not records:
        return
    os.makedirs(root, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    try:
        with open(log_path(root), "rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                text = "\n" + text  # a torn last line stays alone (skipped on load)
    except OSError:
        pass  # no log yet, or empty
    with open(log_path(root), "a", encoding="utf-8") as f:
        f.write(text)


def load(root: str) -> tuple[list[dict], int]:
    """Every stored message (dicts, oldest first, changes applied) and the log's line count."""
    msgs: dict[str, dict] = {}
    try:
        with open(old_path(root), encoding="utf-8") as f:
            for m in json.load(f) or []:
                if isinstance(m, dict) and m.get("id"):
                    msgs[m["id"]] = m
    except (OSError, ValueError):
        pass
    lines = 0
    try:
        with open(log_path(root), encoding="utf-8") as f:
            for raw in f:
                if not raw.strip():
                    continue
                lines += 1
                try:
                    rec = json.loads(raw)
                except ValueError:
                    continue  # torn line
                if isinstance(rec.get("m"), dict) and rec["m"].get("id"):
                    msgs[rec["m"]["id"]] = rec["m"]
                elif rec.get("u") in msgs and isinstance(rec.get("set"), dict):
                    msgs[rec["u"]] = {**msgs[rec["u"]], **rec["set"]}
    except OSError:
        pass
    return list(msgs.values()), lines


def find(root: str, match: Callable[[dict], bool]) -> Optional[dict]:
    """The newest stored message that matches (for the rare lookups past the in-memory tail)."""
    msgs, _ = load(root)
    return next((m for m in reversed(msgs) if match(m)), None)


def compact(root: str, cap: int) -> int:
    """Rewrite the log with the last `cap` messages and every open one; delete the old file.
    Returns the new line count."""
    msgs, _ = load(root)
    last = {m["id"] for m in msgs[-cap:]}
    keep = [m for m in msgs if m["id"] in last
            or is_open(m.get("state", "queued"), m.get("recipient", ""), m.get("read", True))]
    write_atomic(log_path(root), "".join(json.dumps({"m": m}, ensure_ascii=False) + "\n" for m in keep))
    try:
        os.remove(old_path(root))
    except FileNotFoundError:
        pass
    return len(keep)
