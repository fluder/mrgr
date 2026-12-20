"""On-disk history of an agent session: a small meta file plus an append-only prompt log.

    <id>.json            meta: id, name, cwd, ..., first_prompt, done_count, current (the prompt
                         still running, if any). Rewritten atomically on every save.
    <id>.history.jsonl   one finished prompt per line, {"seq": n, ...prompt}, appended once
                         (a running prompt's events are still refined in place, so it is kept
                         in the meta file until it is done).

Loading reads the log backwards and keeps only the newest prompts holding `min_items` timeline
items, so opening a project doesn't read whole histories. Old files (<id>.json with a full
"history" list) are converted on first load; a crash halfway just converts again next time.
The functions are blocking: call them through asyncio.to_thread.
"""
from __future__ import annotations

import json
import os
import tempfile
from typing import Callable, Optional

FORMAT = 2
_CHUNK = 256 * 1024


def meta_path(root: str, session_id: str) -> str:
    return os.path.join(root, f"{session_id}.json")


def log_path(root: str, session_id: str) -> str:
    return os.path.join(root, f"{session_id}.history.jsonl")


def write_atomic(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def append_prompts(root: str, session_id: str, lines: list[dict]) -> None:
    if not lines:
        return
    text = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    with open(log_path(root, session_id), "a", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def remove(root: str, session_id: str) -> None:
    for path in (meta_path(root, session_id), log_path(root, session_id)):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def _read_tail(path: str, enough: Callable[[list[dict]], bool]) -> tuple[list[dict], Optional[int]]:
    """Prompt lines from the end of the log (oldest first) until enough(lines) holds, and the
    seq of the very last line (None for an empty log). A torn last line (crash mid-append) is
    skipped: its prompt is still in the meta file's "current"."""
    try:
        f = open(path, "rb")
    except FileNotFoundError:
        return [], None
    with f:
        f.seek(0, os.SEEK_END)
        pos = f.tell()
        rest = b""
        lines: list[dict] = []  # newest first
        last_seq: Optional[int] = None
        seen: set = set()
        while pos > 0:
            step = min(_CHUNK, pos)
            pos -= step
            f.seek(pos)
            buf = f.read(step) + rest
            parts = buf.split(b"\n")
            rest = parts[0] if pos > 0 else b""
            complete = parts[1:] if pos > 0 else parts
            for raw in reversed(complete):
                if not raw.strip():
                    continue
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue
                if last_seq is None:
                    last_seq = line.get("seq")
                if line.get("seq") in seen:
                    continue  # appended twice (the meta save after an append failed): keep the newest
                seen.add(line.get("seq"))
                lines.append(line)
            if lines and enough(list(reversed(lines))):
                break
        return list(reversed(lines)), last_seq


def load(root: str, session_id_file: str, enough: Callable[[list[dict]], bool]) -> Optional[dict]:
    """Read one session: its meta dict with "history" = the newest prompt dicts (oldest first,
    the running one last) and "done_count" = prompts in the log. Converts the old format.
    session_id_file: the meta file name (<id>.json)."""
    meta = load_meta(root, session_id_file)
    return None if meta is None else load_history(root, meta, enough)


def load_meta(root: str, session_id_file: str) -> Optional[dict]:
    """Read only the meta file of a session (converted to the current format); load_history adds
    its history later."""
    path = os.path.join(root, session_id_file)
    with open(path, encoding="utf-8") as f:
        meta = json.load(f)
    session_id = meta.get("id")
    if not session_id:
        return None
    if meta.get("format") != FORMAT:
        meta = _migrate(root, session_id, meta)
    return meta


def load_history(root: str, meta: dict, enough: Callable[[list[dict]], bool]) -> dict:
    """The meta dict of load_meta with "history", "saved" and "done_count" (see load)."""
    meta = dict(meta)
    lines, last_seq = _read_tail(log_path(root, meta["id"]), enough)
    done = int(meta.get("done_count") or 0)
    current = meta.get("current")
    if last_seq is not None and last_seq + 1 > done:
        # Crashed after appending, before the meta file was saved: the log is right.
        done = last_seq + 1
    if current is not None and current.get("seq") is not None and current["seq"] < done:
        current = None  # already in the log
    history = [{k: v for k, v in line.items() if k != "seq"} for line in lines]
    if current is not None:
        history.append({k: v for k, v in current.items() if k != "seq"})
    meta["history"] = history
    meta["saved"] = len(lines)  # the first `saved` of history are in the log
    meta["done_count"] = done
    return meta


def _migrate(root: str, session_id: str, meta: dict) -> dict:
    prompts = list(meta.get("history") or [])
    lines = [{"seq": i, **p} for i, p in enumerate(prompts)]
    # The whole log is rewritten (not appended): redoing a half-finished conversion is harmless.
    write_atomic(log_path(root, session_id), "".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lines))
    new_meta = {k: v for k, v in meta.items() if k != "history"}
    new_meta.update(format=FORMAT, done_count=len(prompts), current=None)
    if prompts and not new_meta.get("first_prompt"):
        new_meta["first_prompt"] = prompts[0].get("text")
    write_atomic(meta_path(root, session_id), json.dumps(new_meta, ensure_ascii=False))
    return new_meta
