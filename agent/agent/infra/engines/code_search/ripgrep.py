"""ICodeSearchEngine backed by ripgrep (`rg --json`): respects .gitignore, skips binary and huge files."""
from __future__ import annotations

import asyncio
import json
import os
import shutil

from agent.shared.interfaces.code_search_engine import ICodeSearchEngine
from agent.shared.types.code_search import TextMatch

_IGNORED_DIRS = (".git", ".jj", ".mrgr", "node_modules")
_MAX_PREVIEW = 300  # characters of the line kept around the match
_TIMEOUT = 30.0


class RipgrepCodeSearchEngine(ICodeSearchEngine):
    def __init__(self, project_dir: str) -> None:
        self.project_dir = project_dir
        self.root = project_dir

    async def list_files(self) -> list[str]:
        if not os.path.isdir(self.project_dir):
            return []
        rg = shutil.which("rg")
        if rg is None:
            raise RuntimeError("ripgrep (rg) is not installed")
        args = [rg, "--files", "--no-config", "--null"]
        for d in _IGNORED_DIRS:
            args += ["--glob", f"!{d}"]
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=self.project_dir, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(_TIMEOUT):
                out, _ = await proc.communicate()
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("rg --files timed out")
        files = [f[2:] if f.startswith("./") else f
                 for f in out.decode(errors="replace").split("\0") if f]
        files.sort()
        return files

    async def search_text(self, query: str, *, case_sensitive: bool = False, regex: bool = False,
                          limit: int = 1000) -> tuple[list[TextMatch], bool]:
        if not query or not os.path.isdir(self.project_dir):
            return [], False
        rg = shutil.which("rg")
        if rg is None:
            raise RuntimeError("ripgrep (rg) is not installed")
        args = [rg, "--json", "--no-config", "--max-columns", "2000", "--max-filesize", "2M", "--sort", "path"]
        args.append("--case-sensitive" if case_sensitive else "--ignore-case")
        if not regex:
            args.append("--fixed-strings")
        for d in _IGNORED_DIRS:
            args += ["--glob", f"!{d}"]
        args += ["-e", query, "--", "."]
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=self.project_dir, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            limit=2 ** 22,  # one JSON line per match; long lines are cut by --max-columns
        )
        matches: list[TextMatch] = []
        truncated = False
        try:
            async with asyncio.timeout(_TIMEOUT):
                assert proc.stdout is not None
                async for raw in proc.stdout:
                    if len(matches) >= limit:
                        truncated = True
                        break
                    matches.extend(_parse(raw, limit - len(matches)))
        except TimeoutError:
            truncated = True
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            stderr = (await proc.stderr.read()).decode(errors="replace").strip() if proc.stderr else ""
            code = await proc.wait()
        # rg exit codes: 0 = matches, 1 = no matches, 2 = error (bad regex, unreadable file...).
        if code == 2 and not matches and not truncated:
            if regex and "regex" in stderr.lower():
                raise ValueError(stderr.splitlines()[-1] if stderr else "invalid regex")
            raise RuntimeError(stderr or "rg failed")
        return matches, truncated


def _parse(raw: bytes, room: int) -> list[TextMatch]:
    try:
        event = json.loads(raw)
    except ValueError:
        return []
    if event.get("type") != "match":
        return []
    data = event["data"]
    path = data["path"].get("text")
    text = data["lines"].get("text")
    if path is None or text is None:  # non-UTF-8 path or line
        return []
    path = path[2:] if path.startswith("./") else path
    line = text.rstrip("\r\n")
    raw_line = line.encode()
    out = []
    for sub in data.get("submatches", [])[:room]:
        # rg gives byte offsets; convert to character columns.
        col = len(raw_line[:sub["start"]].decode(errors="replace"))
        length = len(raw_line[sub["start"]:sub["end"]].decode(errors="replace"))
        out.append(TextMatch(file=path, line=data["line_number"], column=col + 1, length=length,
                             preview=_preview(line, col, length)))
    return out


def _preview(line: str, col: int, length: int) -> str:
    if len(line) <= _MAX_PREVIEW:
        return line
    start = max(0, min(col - _MAX_PREVIEW // 3, len(line) - _MAX_PREVIEW))
    return line[start:start + _MAX_PREVIEW]
