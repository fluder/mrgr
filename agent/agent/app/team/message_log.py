"""On-disk team messages of a project: an append-only log.

    messages.jsonl   one record per line, appended:
                       {"m": {...message}}                  a new message
                       {"u": "<id>", "set": {"state": ...}}  a change to one (state, read)
                     A record with both holds an answer and the question it closes: one line, so
                     that neither is ever stored without the other.
    messages.archive.jsonl  the messages the log no longer holds, {"n": ..., "m": {...message}} by n
    messages.json    the older format (one JSON list): read before the log, deleted by the first
                     compaction.

Loading folds the records in order (a torn last line, e.g. after a crash mid-append, is skipped).
Each message has a number `n` that only grows (messages stored before it existed get the previous
one + 1 on load). When the log grows past 2 x the cap it is compacted: the older messages go to the
archive, then the last `cap` messages and every message still open are written again atomically.
The functions are blocking: call them through asyncio.to_thread.
"""
from __future__ import annotations

import json
import os
from typing import BinaryIO, Callable, Iterator, Optional

from agent.app.agent.history_store import append_lines, find_line, lines_back, write_atomic

OPEN_STATES = ("queued", "held", "paused")


def is_open(state: str, recipient: str, read: bool, question: bool = False) -> bool:
    """Still waiting for something: to be delivered, or to be read by the user. A question always
    counts as open: it can be answered or opened again at any time."""
    return question or state in OPEN_STATES or (recipient == "user" and not read)


def log_path(root: str) -> str:
    return os.path.join(root, "messages.jsonl")


def archive_path(root: str) -> str:
    return os.path.join(root, "messages.archive.jsonl")


def old_path(root: str) -> str:
    return os.path.join(root, "messages.json")


def append(root: str, records: list[dict]) -> None:
    if not records:
        return
    os.makedirs(root, exist_ok=True)
    append_lines(log_path(root), records)


def load(root: str, strict: bool = False) -> tuple[list[dict], int]:
    """The log's messages (dicts, oldest first, changes applied, numbered) and its line count.
    strict: a file that can't be read is an error (a missing one never is)."""
    msgs: dict[str, dict] = {}
    try:
        with open(old_path(root), encoding="utf-8") as f:
            for m in json.load(f) or []:
                if isinstance(m, dict) and m.get("id"):
                    msgs[m["id"]] = m
    except (OSError, ValueError) as e:
        if strict and not isinstance(e, FileNotFoundError):
            raise
    lines = 0
    try:
        with open(log_path(root), "rb") as f:  # bytes: a line cut inside a letter is skipped alone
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
                if rec.get("u") in msgs and isinstance(rec.get("set"), dict):
                    msgs[rec["u"]] = {**msgs[rec["u"]], **rec["set"]}
    except OSError as e:
        if strict and not isinstance(e, FileNotFoundError):
            raise
    n = 0
    for m in msgs.values():
        n = m["n"] = m.get("n") or n + 1
    return list(msgs.values()), lines


def _archived(f: BinaryIO, end: int, mark: bytes = b"") -> Iterator[dict]:
    """The archive's records before the offset `end` whose line holds `mark`, newest first."""
    for raw in lines_back(f, end):
        try:
            if mark in raw:
                yield json.loads(raw)
        except ValueError:
            continue  # torn line


def _last_archived(f: BinaryIO) -> int:
    return next((r["n"] for r in _archived(f, f.seek(0, os.SEEK_END))), 0)


def archived_to(root: str) -> int:
    """The number of the last message in the archive, 0 if there is none."""
    try:
        with open(archive_path(root), "rb") as f:
            return _last_archived(f)
    except FileNotFoundError:
        return 0


def read_back(root: str, before: int, party: str) -> Iterator[dict]:
    """The stored messages numbered under `before` from, to or about `party`, newest first."""
    # The log first: compact() archives before it shortens the log, so a message is in what is read
    # here at least once. One in both is taken from the archive's place, as the log has it.
    msgs, _ = load(root, strict=True)
    try:
        f = open(archive_path(root), "rb")
    except FileNotFoundError:
        yield from (m for m in reversed(msgs) if m["n"] < before and _names(m, party))
        return
    with f:
        last = _last_archived(f)
        yield from (m for m in reversed(msgs) if last < m["n"] < before and _names(m, party))
        logged = {m["n"]: m for m in msgs}
        for r in _archived(f, find_line(f, min(before, last + 1)), json.dumps(party, ensure_ascii=False).encode()):
            if _names(r["m"], party):
                yield logged.get(r["n"]) or r["m"]


def read_on(root: str, after: int, party: str) -> Iterator[dict]:
    """The stored messages numbered over `after` from, to or about `party`, oldest first."""
    msgs, _ = load(root, strict=True)  # the log first, as in read_back
    last, mark = 0, json.dumps(party, ensure_ascii=False).encode()
    try:
        with open(archive_path(root), "rb") as f:
            last = _last_archived(f)
            logged = {m["n"]: m for m in msgs}
            f.seek(find_line(f, after + 1))
            for raw in f:
                try:
                    r = json.loads(raw) if mark in raw else None
                except ValueError:
                    continue  # torn line
                if r and r["n"] <= last and _names(r["m"], party):
                    yield logged.get(r["n"]) or r["m"]
    except FileNotFoundError:
        pass
    yield from (m for m in msgs if m["n"] > max(last, after) and _names(m, party))


def _names(m: dict, party: str) -> bool:
    return party in (m.get("sender"), m.get("recipient"), *(m.get("about") or []))


def find(root: str, match: Callable[[dict], bool]) -> Optional[dict]:
    """The newest stored message that matches (for the rare lookups past the in-memory tail)."""
    msgs, _ = load(root)
    return next((m for m in reversed(msgs) if match(m)), None)


def compact(root: str, cap: int) -> int:
    """Archive the messages before the last `cap`, rewrite the log with those `cap` and every open
    one; delete the old file. Returns the new line count. Changes nothing if a file can't be read."""
    msgs, _ = load(root, strict=True)
    archived = archived_to(root)
    append_lines(archive_path(root), [{"n": m["n"], "m": m} for m in msgs[:-cap] if m["n"] > archived], sync=True)
    last = {m["id"] for m in msgs[-cap:]}
    keep = [m for m in msgs if m["id"] in last
            or is_open(m.get("state", "queued"), m.get("recipient", ""), m.get("read", True), bool(m.get("question")))]
    write_atomic(log_path(root), "".join(json.dumps({"m": m}, ensure_ascii=False) + "\n" for m in keep))
    try:
        os.remove(old_path(root))
    except FileNotFoundError:
        pass
    return len(keep)
