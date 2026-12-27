"""`mrgr task diff`: the diff of a task's handed-in changes, laid out within a limit of lines and characters."""
from __future__ import annotations

import posixpath

DEFAULT_LINES = 400
_LINE_CHARS = 300  # a longer line (minified code) is cut
_CHARS_PER_LINE = 150  # the total limit of characters, for each line of the line limit
_ROW_CHARS = 80  # a line of the file list without its path, also the mark of a cut file


def repo_paths(paths: list[str]) -> list[str]:
    """The given files / folders as paths below the repository root ("." = the root itself)."""
    result = []
    for path in paths:
        clean = posixpath.normpath(path) if path.strip() else ""
        if not clean or clean.startswith("/") or clean.split("/")[0] == "..":
            raise ValueError(f"path {path!r}: give a file or folder relative to the repository root, inside it")
        result.append(clean)
    return result


def untouched(paths: list[str], files: list[tuple[list[tuple], str]]) -> list[str]:
    """Those of paths (see repo_paths()) that no file of the diff equals or lies below."""
    touched = [entry[1] for entries, _ in files for entry in entries]
    return [p for p in paths if p != "." and not any(t == p or t.startswith(p + "/") for t in touched)]


def lay_out(files: list[tuple[list[tuple], str]], limit: int, stat: bool) -> dict:
    """The file list and the diff in at most `limit` lines and _CHARS_PER_LINE characters for each of
    them: whole files as long as they fit, the first one that does not is cut, the later ones are
    only counted.

    :param files: read_diff()'s answer.
    :return: files (`lines`: the length of the file's diff, `shown`: how many of them are in
        `diff`), more_files (left out of the list), diff, left_out (over all files: how many are
        not shown whole, their missing lines, the limit that shows any one of them whole)."""
    rows, out = [], []
    left_out = {"files": 0, "lines": 0, "limit": 0}
    left = max(limit - sum(len(entries) for entries, _ in files), 0)
    chars = limit * _CHARS_PER_LINE - _ROW_CHARS - sum(_list_chars(entries) for entries, _ in files)
    for entries, text in files:
        lines = [_cut(line) for line in text.rstrip("\n").split("\n")]
        binary = _is_binary(lines)
        too_large = _is_too_large(lines)
        shown = 0
        while not (binary or too_large or stat) and shown < min(len(lines), left) and len(lines[shown]) < chars:
            chars -= len(lines[shown]) + 1
            shown += 1
        out += lines[:shown]
        if 0 < shown < len(lines):
            out.append(f"[... cut here: {shown} of {len(lines)} lines of this file shown]")
        left = left - shown if shown == len(lines) or binary or too_large or stat else 0
        if shown < len(lines) and not binary and not too_large:
            need = _list_chars(entries) + _ROW_CHARS + sum(len(line) + 1 for line in lines)
            left_out = {"files": left_out["files"] + 1, "lines": left_out["lines"] + len(lines) - shown,
                        "limit": max(left_out["limit"], len(lines) + len(entries), -(-need // _CHARS_PER_LINE))}
        for i, (kind, path, added, removed) in enumerate(entries):
            last = i == len(entries) - 1  # a rename: its old path, then its new one with the diff
            rows.append({"type": kind.value[0].upper(), "path": path, "added": added, "removed": removed,
                         "binary": binary, "too_large": too_large,
                         "lines": len(lines) if last and not binary and not too_large else 0,
                         "shown": shown if last else 0})
    listed, chars = 0, limit * _CHARS_PER_LINE
    for row in rows[:limit]:
        chars -= len(row["path"]) + _ROW_CHARS
        if chars < 0 and listed:
            break
        listed += 1
    return {"files": rows[:listed], "more_files": len(rows) - listed, "diff": "\n".join(out), "left_out": left_out}


def _cut(line: str) -> str:
    return line if len(line) <= _LINE_CHARS else f"{line[:_LINE_CHARS]} [... line cut, {len(line)} characters]"


def _list_chars(entries: list[tuple]) -> int:
    return sum(len(entry[1]) + _ROW_CHARS for entry in entries)


def _is_binary(lines: list[str]) -> bool:
    for line in lines:
        if line.startswith("@@"):
            return False
        if line.startswith(("Binary files ", "GIT binary patch")):
            return True
    return False


def _is_too_large(lines: list[str]) -> bool:
    return any(line.startswith("Too large to compare") for line in lines)
