"""Finding a text in the rows of an open chat: the timeline of an agent session or the chat with a member."""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import TYPE_CHECKING, Iterator, Optional

from agent.infra.mrgr_cli.output import ADDED_MARKER

if TYPE_CHECKING:
    from ..session import Session

MAX_HITS = 500
_PART_SECONDS = 0.05  # a search that was ended stops after such a part

# What the page draws of a tool call's input; of other tools the first of _SUMMARY it has.
_DRAWN = {"Read": ("file_path",), "Edit": ("file_path",), "Write": ("file_path",), "Bash": ("description", "command"),
          "Grep": ("pattern", "path", "glob"), "Glob": ("pattern", "path")}
_SUMMARY = ("description", "command", "url", "query", "pattern", "file_path", "path", "prompt")

_running: dict[tuple[int, str], asyncio.Task] = {}  # by page and view


async def find_text(session: "Session", view: str, rows: Iterator[tuple[int, dict]], text: str) -> Optional[dict]:
    """The numbers of the rows ((number, row as a plain dict), newest first) that show `text`, and whether
    there are more than MAX_HITS: {"hits": [...], "more": bool}. A new search of the same page and view
    ends the one before, which answers None; closing the page ends it too."""
    key = (id(session), view)
    if key in _running:
        _running.pop(key).cancel()
    words = text.lower().split()
    if not words:
        return {"hits": [], "more": False}
    task = _running[key] = session.create_task(_search(rows, words))
    try:
        await asyncio.wait({task})
    finally:
        task.cancel()  # the caller itself was cancelled
        if _running.get(key) is task:
            del _running[key]
    return None if task.cancelled() else task.result()


async def _search(rows: Iterator[tuple[int, dict]], words: list[str]) -> dict:
    hits: list[int] = []

    def part() -> bool:
        """Look through some more rows (blocking); whether the search is over."""
        until = time.monotonic() + _PART_SECONDS
        for n, row in rows:
            if any(_holds(shown, words) for shown in _shown(row)):
                hits.append(n)
            if len(hits) > MAX_HITS:
                return True
            if time.monotonic() > until:
                return False
        return True

    while not await asyncio.to_thread(part):
        pass
    return {"hits": hits[:MAX_HITS], "more": len(hits) > MAX_HITS}


def _holds(shown: str, words: list[str]) -> bool:
    shown = shown.lower()
    return all(w in shown for w in words) and (len(words) == 1 or " ".join(words) in " ".join(shown.split()))


def _shown(row: dict) -> Iterator[str]:
    """The texts the page draws of a row (PromptEvent or TeamMessage), folded ones too."""
    if row.get("type") == "tool_use":
        yield from _shown_tool(row)
    elif row.get("type") == "log":
        yield from (row.get("source") or "", row.get("path") or "")
    elif row.get("incoming"):  # drawn instead of the content
        for item in row["incoming"]:
            yield from (item.get(k) or "" for k in ("sender", "task", "event", "text"))
    else:
        yield row.get("content") or row.get("text") or ""
    yield from (a["name"] for a in row.get("attachments") or [])
    yield from (os.path.basename(p.rstrip("/")) for p in row.get("context_files") or [])
    yield from (r.get("label") or r["id"] for r in row.get("context_refs") or [])


def _shown_tool(row: dict) -> Iterator[str]:
    name, content, given = row.get("tool_name") or "", row.get("content") or "", row.get("tool_input") or {}
    drawn = [v if isinstance(v, str) else " ".join(map(str, v)) if isinstance(v, list) else ""
             for v in (given.get(k) for k in _DRAWN.get(name, _SUMMARY))]
    output = row.get("tool_output") or ""
    if name in _DRAWN:
        yield from drawn
        if not drawn[name == "Bash"]:  # the main one: the command, else the first
            yield row.get("command") or content
    else:
        yield name
        yield content or next(filter(None, drawn), "") or (json.dumps(given, ensure_ascii=False, separators=(",", ":")) if given else "")
    if name == "Bash" and (drawn[1] or row.get("command") or content).lstrip().startswith("mrgr "):
        before, marker, _ = f"\n{output}\n".rpartition(f"\n{ADDED_MARKER}\n")
        output = before if marker else output  # what mrgr added is no output
    yield output
