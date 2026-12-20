"""ITechDebtEngine backed by TODO/FIXME comments in the code, found with ripgrep.

Item ids are ``"<file>:<physical line>"``. A marker inside the file's leading
comment header (comment-only lines at the top followed by a blank line) is a
whole-file item and is reported with ``line == 0``.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from agent.shared.interfaces.tech_debt_engine import ITechDebtEngine
from agent.shared.types.tech_debt import TechDebtItem
from agent.utils import safe_abs_path

from .comments import (
    MARKER_RE,
    closer_at,
    find_opener,
    header_end,
    insert_marker,
    remove_marker,
    rewrite_marker,
    split_marker_line,
    strip_eol,
    style_for,
    validate_description,
)

_RG_PATTERN = r"\b(TODO|FIXME)\b"
_IGNORED_DIRS = {".git", ".mrgr"}
_HEADER_SCAN_LINES = 500


class RipgrepTechDebtEngine(ITechDebtEngine):
    def __init__(self, project_dir: str) -> None:
        self.project_dir = project_dir

    # ── scanning ─────────────────────────────────────────────────────────────

    async def scan(self) -> list[TechDebtItem]:
        if not os.path.isdir(self.project_dir):
            return []
        return await self._items_for(await self._rg(["."]))

    def normalize_path(self, file: str) -> str:
        file = (file or "").strip()
        if not file:
            raise ValueError("file is required")
        abs_path = safe_abs_path(self.project_dir, file)
        return os.path.relpath(abs_path, self.project_dir).replace(os.sep, "/")

    # ── edits ────────────────────────────────────────────────────────────────

    async def add(self, file: str, line: int, tag: str, description: str) -> TechDebtItem:
        file = self.normalize_path(file)
        if line < 0:
            raise ValueError("line must be >= 0 (0 means the whole file)")
        abs_path = safe_abs_path(self.project_dir, file)
        if not os.path.isfile(abs_path):
            raise FileNotFoundError(f"file {file!r} does not exist")
        style = style_for(file, strict=True)
        description = validate_description(description, style.suffix.strip() or None)
        lines = await asyncio.to_thread(_read_lines, abs_path)
        idx = insert_marker(lines, line, tag, description, style)
        await asyncio.to_thread(_write_lines, abs_path, lines)
        return await self._item_at(file, idx + 1)

    async def edit(
        self,
        item_id: str,
        *,
        file: str | None = None,
        line: int | None = None,
        tag: str | None = None,
        description: str | None = None,
    ) -> TechDebtItem:
        old_file, old_physical = self._parse_id(item_id)
        item = await self._item_at(old_file, old_physical)
        new_file = self.normalize_path(file) if file is not None else item.file
        new_line = line if line is not None else item.line
        new_tag = tag or item.tag
        new_desc = description if description is not None else item.description

        if new_file != item.file or new_line != item.line:
            await self.remove(item_id)
            if new_file == item.file and item.line and new_line > old_physical:
                new_line -= 1  # the removed comment line shifted everything below up
            return await self.add(new_file, new_line, new_tag, new_desc)

        abs_path = safe_abs_path(self.project_dir, item.file)
        lines = await asyncio.to_thread(_read_lines, abs_path)
        idx = self._locate(item_id, lines)
        text, eol = strip_eol(lines[idx])
        closer = closer_at(text, style_for(item.file))
        new_desc = validate_description(new_desc, closer)
        lines[idx] = rewrite_marker(text, item.tag, new_tag, new_desc, closer) + eol
        await asyncio.to_thread(_write_lines, abs_path, lines)
        return await self._item_at(item.file, idx + 1)

    async def remove(self, item_id: str) -> None:
        file, physical = self._parse_id(item_id)
        item = await self._item_at(file, physical)
        abs_path = safe_abs_path(self.project_dir, file)
        lines = await asyncio.to_thread(_read_lines, abs_path)
        idx = self._locate(item_id, lines)
        remove_marker(lines, idx, style_for(file), file_level=item.line == 0)
        await asyncio.to_thread(_write_lines, abs_path, lines)

    # ── internals ────────────────────────────────────────────────────────────

    @staticmethod
    def _parse_id(item_id: str) -> tuple[str, int]:
        file, sep, line = (item_id or "").rpartition(":")
        if not sep or not file or not line.isdigit():
            raise KeyError(f"invalid tech debt item id {item_id!r}")
        return file, int(line)

    @staticmethod
    def _locate(item_id: str, lines: list[str]) -> int:
        idx = RipgrepTechDebtEngine._parse_id(item_id)[1] - 1
        if not (0 <= idx < len(lines)) or not MARKER_RE.search(lines[idx]):
            raise RuntimeError(f"tech debt item {item_id!r} is stale, refresh and retry")
        return idx

    async def _item_at(self, file: str, physical_line: int) -> TechDebtItem:
        item_id = f"{file}:{physical_line}"
        item = next((i for i in await self._items_for(await self._rg([file])) if i.id == item_id), None)
        if item is None:
            raise RuntimeError(f"tech debt item {item_id!r} is stale, refresh and retry")
        return item

    async def _rg(self, paths: list[str]) -> list[tuple[str, int, str]]:
        rg = shutil.which("rg")
        if rg is None:
            raise RuntimeError("ripgrep (rg) is not installed")
        args = [rg, "--json", "--no-config", "--max-columns", "1000", "--max-filesize", "2M"]
        for d in _IGNORED_DIRS:
            args += ["--glob", f"!{d}"]
        args += ["-e", _RG_PATTERN, "--", *paths]
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=self.project_dir, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        # rg exit codes: 0 = matches, 1 = no matches, 2 = error (may still have partial output)
        if proc.returncode not in (0, 1) and not stdout:
            raise RuntimeError(stderr.decode(errors="replace").strip() or f"rg exited with {proc.returncode}")
        out: list[tuple[str, int, str]] = []
        for raw in stdout.splitlines():
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            if event.get("type") != "match":
                continue
            data = event.get("data") or {}
            path = (data.get("path") or {}).get("text")
            text = (data.get("lines") or {}).get("text")
            line_no = data.get("line_number")
            if path and text is not None and line_no:
                out.append((os.path.normpath(path).replace(os.sep, "/"), line_no, text))
        return out

    async def _items_for(self, matches: list[tuple[str, int, str]]) -> list[TechDebtItem]:
        return await asyncio.to_thread(_build_items, self.project_dir, matches)


def _build_items(root: str, matches: list[tuple[str, int, str]]) -> list[TechDebtItem]:
    by_file: dict[str, list[tuple[int, str]]] = {}
    for file, line_no, text in matches:
        by_file.setdefault(file, []).append((line_no, text))
    items: list[TechDebtItem] = []
    for file, file_matches in by_file.items():
        style = style_for(file)
        header = 0
        try:
            with open(os.path.join(root, file), "r", encoding="utf-8", errors="replace") as f:
                header = header_end([l for _, l in zip(range(_HEADER_SCAN_LINES), f)], style)
        except OSError:
            pass
        for line_no, raw in file_matches:
            text, _ = strip_eol(raw)
            m = MARKER_RE.search(text)
            # Only count markers inside comments (skip string literals, identifiers...).
            if not m or find_opener(text, m.start(), style) is None:
                continue
            _, _, description, _ = split_marker_line(text, closer_at(text, style))
            items.append(TechDebtItem(
                id=f"{file}:{line_no}",
                file=file,
                line=0 if line_no <= header else line_no,
                tag=m.group(1),
                description=description,
            ))
    return items


def _read_lines(abs_path: str) -> list[str]:
    with open(abs_path, "rb") as f:
        data = f.read()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{abs_path!r} is not valid UTF-8") from None
    # Split on "\n" only (like ripgrep) so line numbers agree; "\r\n" stays intact.
    parts = text.split("\n")
    return [p + "\n" for p in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def _write_lines(abs_path: str, lines: list[str]) -> None:
    with open(abs_path, "wb") as f:
        f.write("".join(lines).encode("utf-8"))
