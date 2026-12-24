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
import re
import tempfile
from typing import BinaryIO, Callable, Iterator, Optional

FORMAT = 2
# A timeline item's number: its prompt's seq * PROMPT_STEP + its place in the prompt (0: the prompt itself).
PROMPT_STEP = 1_000_000
WINDOW = 150  # items in one window of older ones, at most
_NUMBER = re.compile(rb'\{"(?:seq|n)": (\d+),')  # with the comma: a number cut short is none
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
    append_lines(log_path(root, session_id), lines, sync=True)


def append_lines(path: str, records: list[dict], sync: bool = False) -> None:
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    try:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                text = "\n" + text  # a torn last line stays alone (skipped on load)
    except OSError:
        pass  # no log yet, or empty
    with open(path, "a", encoding="utf-8") as f:
        f.write(text)
        if sync:
            f.flush()
            os.fsync(f.fileno())


def remove(root: str, session_id: str) -> None:
    for path in (meta_path(root, session_id), log_path(root, session_id)):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass


def lines_back(f: BinaryIO, end: int) -> Iterator[bytes]:
    """The lines of f before the offset `end` (a line's start or the file's end), newest first."""
    rest: list[bytes] = []  # the chunks of a line whose start is not read yet, last one first
    while end > 0:
        step = min(_CHUNK, end)
        end -= step
        f.seek(end)
        first, *parts = f.read(step).split(b"\n")
        if parts:
            parts[-1] += b"".join(reversed(rest))
            rest = []
            yield from (raw for raw in reversed(parts) if raw.strip())
        rest.append(first)
    if (raw := b"".join(reversed(rest))).strip():
        yield raw


def find_line(f: BinaryIO, number: int) -> int:
    """The offset where the lines numbered `number` or more start (binary search: the numbers, each
    line's first key, only grow; damaged lines without one are passed over)."""
    lo, hi = 0, f.seek(0, os.SEEK_END)
    while lo < hi:
        mid = (lo + hi) // 2
        f.seek(mid)
        if mid > lo:
            f.seek(mid - 1)
            f.readline()  # to the next line's start
        found = None
        while (start := f.tell()) < hi and not (found := _NUMBER.match(f.readline())):
            pass
        if found is None:
            hi = mid
        elif int(found[1]) >= number:
            hi = start
        else:
            lo = f.tell()
    return lo


def prompts_before(root: str, session_id: str, seq: int) -> Iterator[dict]:
    """The prompt lines of the log with a lower seq, newest first."""
    with open(log_path(root, session_id), "rb") as f:
        for raw in lines_back(f, find_line(f, seq)):
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            if line["seq"] < seq:  # appended twice: the newest one only
                seq = line["seq"]
                yield line


def _read_tail(path: str, enough: Callable[[list[dict]], bool]) -> tuple[list[dict], Optional[int]]:
    """Prompt lines from the end of the log (oldest first) until enough(lines) holds, and the
    seq of the very last line (None for an empty log). A torn last line (crash mid-append) is
    skipped: its prompt is still in the meta file's "current"."""
    try:
        f = open(path, "rb")
    except FileNotFoundError:
        return [], None
    with f:
        lines: list[dict] = []  # newest first
        last_seq: Optional[int] = None
        seen: set = set()
        for raw in lines_back(f, f.seek(0, os.SEEK_END)):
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
            if enough(list(reversed(lines))):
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
    meta["history"] = lines if current is None else [*lines, current]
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
