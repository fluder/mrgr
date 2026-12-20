"""Global code search (Ctrl+Shift+F) over the project's checkout.

Text matches come from the engine (ripgrep); definitions from the installed language servers
(LSP workspace/symbol), one process per server and project, started on the first search that
has files of its languages.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time

from pydantic import Field, PrivateAttr

from common import Observable
from agent.app.language_server import language_server_catalog
from agent.infra.engines.lsp.client import uri_to_path
from agent.shared.interfaces.code_search_engine import ICodeSearchEngine
from agent.shared.types.code_search import CodeLink, CodeSearchResult, SymbolMatch
from agent.shared.types.language_server import LanguageServerLog

from .language_server_run import _WARM_RETRY, LanguageServerRun
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

_MAX_LIMIT = 5000
_MAX_RESOLVE = 500  # texts per resolve call
_FILES_TTL = 30.0  # seconds the file list is reused by resolve
# `path`, `path:line`, `path:line:col`, `path:line-line` (opens at the first), `path#L12`; the path has no spaces or colons.
_REF = re.compile(r"(?P<path>[^\s:#]+)(?::(?P<line>\d+)(?:[:-]\d+)?|#L(?P<hline>\d+)(?:-L?\d+)?)?")
# A bare name in agent text that may be a symbol: `HarnessCatalog`, `refresh()`.
_IDENT = re.compile(r"(?P<name>[A-Za-z_$][\w$]{2,})(?:\(\))?")
_SYMBOL_TIMEOUT = 10.0  # seconds a search waits for the language servers (incl. a starting one)
_RESOLVE_TIMEOUT = 5.0
_DEFINITION_TIMEOUT = 10.0  # seconds a go-to-definition waits (incl. a starting server)
# A line that starts an import / re-export (`export {`, `export *`, not `export class`): a definition answer there is
# the import, not the declaration.
_IMPORT_LINE = re.compile(r"^\s*(?:(?:import|from|use)\b|export\s+(?:type\s+)?[{*])")
_IMPORT_LINES_BACK = 50  # lines a multi-line import list is followed back to its first line
_MAX_SYMBOLS = 200
_MAX_RESOLVE_SYMBOLS = 50  # names looked up per resolve call
# LSP SymbolKind 1..26
_KINDS = ["file", "module", "namespace", "package", "class", "method", "property", "field", "constructor",
          "enum", "interface", "function", "variable", "constant", "string", "number", "boolean", "array",
          "object", "key", "null", "enum_member", "struct", "event", "operator", "type_parameter"]
_KIND_RANK = {"class": 0, "interface": 0, "struct": 0, "enum": 0, "module": 0, "namespace": 0,
              "function": 1, "method": 1, "constructor": 1}


class CodeSearchContext(Observable):
    # Installed language servers and their process state in this project; key = server id.
    servers: dict[str, LanguageServerRun] = Field(default_factory=dict)

    _engine: ICodeSearchEngine = PrivateAttr()
    _files: list[str] | None = PrivateAttr(default=None)
    _file_set: frozenset[str] = PrivateAttr(default=frozenset())
    _file_exts: frozenset[str] = PrivateAttr(default=frozenset())
    _files_at: float = PrivateAttr(default=0.0)
    _files_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)

    def __init__(self, engine: ICodeSearchEngine):
        super().__init__()
        self._engine = engine
        self._sync_servers()
        language_server_catalog.watch(self)

    @ui_exposed
    async def search(self, query: str, case_sensitive: bool = False, regex: bool = False,
                     limit: int = 1000) -> CodeSearchResult:
        """Find *query* in the project's files (gitignored files are skipped): definitions the language
        servers know first (`symbols`), then the text matches."""
        limit = max(1, min(int(limit or 1000), _MAX_LIMIT))
        if not query.strip():
            return CodeSearchResult(query=query)
        text_task = asyncio.ensure_future(self._engine.search_text(
            query, case_sensitive=bool(case_sensitive), regex=bool(regex), limit=limit))
        try:
            symbols = await self._symbols(query, bool(case_sensitive), bool(regex))
        except Exception:
            symbols = []
        text, truncated = await text_task
        return CodeSearchResult(query=query, symbols=symbols, text=text, truncated=truncated)

    @ui_exposed
    async def definition(self, file: str, line: int, column: int, text: str | None = None) -> CodeLink | None:
        """Where the symbol at *line*/*column* (1-based, column in UTF-16 units as Monaco counts) of the project
        file *file* is defined, by the language server of its language (textDocument/definition); *text* is the
        editor's current content of the file (None: as on disk). Starts the server if it is idle. None when no
        server handles the file, it isn't ready in time, or the definition is outside the project."""
        ref = self._parse_ref(file)
        if ref is None or not isinstance(line, int) or not isinstance(column, int) or line < 1 or column < 1:
            return None
        rel = ref[0]
        root = self._engine.root
        path = os.path.join(root, rel)
        where = f"{rel}:{line}:{column}"
        if not os.path.isfile(path):
            logger.info("definition %s: no result (not a file of the project)", where)
            return None
        self._sync_servers()
        ext = _ext(rel)
        runs = [r for r in self.servers.values() if ext in r.extensions()]
        if not runs:
            logger.info("definition %s: no result (no language server for .%s files)", where, ext)
            return None
        usable = [r for r in runs if r.status != "failed"]
        if not usable:
            logger.info("definition %s: no result (server failed: %s)", where,
                        "; ".join(f"{r.server_id}: {r.error}" for r in runs))
            return None
        run = next((r for r in usable if r.status == "ready"), usable[0])
        if run.status == "idle":
            run._ensure_started(root, await self._project_files())
        text = text if isinstance(text, str) else None
        real_root = os.path.realpath(root)
        here = os.path.relpath(os.path.realpath(path), real_root).replace(os.sep, "/")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _DEFINITION_TIMEOUT
        tries = 0
        while True:
            tries += 1
            found, reason = await self._ask_definition(run, path, here, text, line - 1, column - 1, real_root,
                                                       deadline)
            if found is not None and not reason:
                run._definition_warmed = True
                break
            # A server still loading the project answers [] or the import line: ask again within the warm window.
            if reason not in ("empty answer", "only the import line") or not run._warming() \
                    or deadline - loop.time() < _WARM_RETRY:
                break
            await asyncio.sleep(_WARM_RETRY)
        if not reason and tries > 1:
            logger.info("definition %s: resolved after %d tries (server was loading)", where, tries)
        if reason:
            logger.info("definition %s: %s (%s, %d %s)", where, "no result" if found is None else "import line kept",
                        reason, tries, "try" if tries == 1 else "tries")
        if found is None:
            return None
        target_rel, target_line, _ = found
        return CodeLink(text=f"{target_rel}:{target_line}", file=target_rel, line=target_line, matches=1)

    @ui_exposed
    async def watch_diagnostics(self, file: str, text: str | None = None) -> bool:
        """Keep the errors the running language servers of *file*'s language report for the project file *file*
        in their `diagnostics` (key = *file*), and send *text* (the editor's content; None: as on disk) as its
        content. Call it again with the new text after an edit. When no server of the file's language is ready or
        starting, an idle one is started in the background, as a go-to-definition does (a failed one is not: only
        retry_server restarts it). False when no server of the file's language is ready yet (call again once one
        is), the file isn't a project file, or a server's cap of watched files is reached."""
        ref = self._parse_ref(file) if isinstance(file, str) else None
        if ref is None:
            return False
        rel = ref[0]
        path = os.path.join(self._engine.root, rel)
        if not os.path.isfile(path):
            return False
        self._sync_servers()
        ext = _ext(rel)
        matching = [r for r in self.servers.values() if ext in r.extensions()]
        if matching and not any(r.status in ("ready", "starting") for r in matching):
            idle = next((r for r in matching if r.status == "idle"), None)
            if idle is not None:
                idle._ensure_started(self._engine.root, await self._project_files())
        runs = [r for r in matching if r.status == "ready"]
        text = text if isinstance(text, str) else None
        watched = [await run._watch(path, rel, text) for run in runs]
        return any(watched)

    @ui_exposed
    async def unwatch_diagnostics(self, file: str) -> None:
        """Stop keeping the diagnostics of the project file *file* (watch_diagnostics) and drop them."""
        ref = self._parse_ref(file) if isinstance(file, str) else None
        if ref is None:
            return
        path = os.path.join(self._engine.root, ref[0])
        for run in list(self.servers.values()):
            await run._unwatch(path)

    @ui_exposed
    async def retry_server(self, server_id: str) -> None:
        """Restart a language server of this project (e.g. a failed one)."""
        run = self.servers.get(server_id)
        if run is None:
            raise ValueError(f"language server '{server_id}' is not installed")
        await run._reset()
        await self._project_files()
        if self._wants(run):
            run._ensure_started(self._engine.root, self._files or [])

    @ui_exposed
    async def server_log(self, server_id: str) -> LanguageServerLog:
        """Full log of a language server in this project: its last install output and its last starts
        (command, cwd, how it ended, stderr), newest first. Fetched on demand, it is not in the synced state."""
        run = self.servers.get(server_id)
        if run is None:
            raise ValueError(f"language server '{server_id}' is not installed")
        installed = language_server_catalog.installed.get(server_id)
        return LanguageServerLog(
            server_id=server_id, name=run.name, status=run.status, error=run.error,
            version=installed.installed_version if installed is not None else None,
            install_log=await language_server_catalog.install_log(server_id),
            attempts=run._attempts_log())

    @ui_exposed
    async def resolve(self, texts: list[str]) -> list[CodeLink]:
        """Which of *texts* (inline code / link targets of agent messages) name project files.

        Accepts repo-relative paths, `path:line` (and `path:line:col`, `path:line-line`, `path#L12`), and absolute paths
        under the open checkout's root. A path that exists links to its file; otherwise it is matched
        against the ends of the project's file paths (`tasks.py`, `team/tasks.py:544`). Texts that match
        nothing are left out of the result. A bare name (`HarnessCatalog`, `refresh()`) links to its definition
        when the running language servers know exactly one with that name."""
        out: list[CodeLink] = []
        seen: set[str] = set()
        files: list[str] | None = None
        names: dict[str, str] = {}  # text -> symbol name, for texts that are bare names
        for text in list(texts or [])[:_MAX_RESOLVE]:
            if not isinstance(text, str) or text in seen:
                continue
            seen.add(text)
            ref = self._parse_ref(text)
            if ref is None:
                m = _IDENT.fullmatch(text.strip())
                if m is not None:
                    names[text] = m.group("name")
                continue
            path, line = ref
            if os.path.isfile(os.path.join(self._engine.root, path)):
                out.append(CodeLink(text=text, file=path, line=line, matches=1))
                continue
            if files is None:
                files = await self._project_files()
            tail = "/" + path
            hits = [f for f in files if f == path or f.endswith(tail)]
            if len(hits) == 1:
                out.append(CodeLink(text=text, file=hits[0], line=line, matches=1))
            elif hits:
                out.append(CodeLink(text=text, line=line, matches=len(hits)))
        if names:
            symbols = await self._resolve_symbols(sorted(set(names.values())))
            for text, name in names.items():
                sym = symbols.get(name)
                if sym is not None:
                    out.append(CodeLink(text=text, file=sym.file, line=sym.line, matches=1))
        return out

    async def _ask_definition(self, run: LanguageServerRun, path: str, here: str, text: str | None, line: int,
                              character: int, real_root: str, deadline: float) -> tuple[tuple | None, str]:
        """One definition lookup at a 0-based position: ((relative path, 1-based line, character) or None, why it
        isn't a resolved declaration or "")."""
        loop = asyncio.get_running_loop()
        items, reason = await run._definition(path, text, line, character, max(0.1, deadline - loop.time()))
        found = self._first_target(items, real_root)
        if found is None:
            return None, reason or _miss_reason(items, real_root)
        if found[0] != here or not _is_import_line(path, text, found[1]):
            return found, ""
        # Some servers (tsserver on a default import or an import cycle) answer a use of an imported name with
        # the import line itself: ask for the implementation, else once more at that import line.
        items, _ = await run._definition(path, text, line, character, max(0.1, deadline - loop.time()),
                                         method="implementation")
        impl = self._first_target(items, real_root, skip=here)
        if impl is None:
            items, _ = await run._definition(path, text, found[1] - 1, found[2], max(0.1, deadline - loop.time()))
            impl = self._first_target(items, real_root, skip=here)
        return (impl, "") if impl is not None else (found, "only the import line")

    @staticmethod
    def _first_target(items: list, real_root: str, skip: str | None = None) -> tuple[str, int, int] | None:
        """The first location of *items* in a project file other than *skip*: (relative path, 1-based line,
        0-based character)."""
        for item in items:
            if not isinstance(item, dict):
                continue
            uri = item.get("targetUri") or item.get("uri") or ""
            where = item.get("targetSelectionRange") or item.get("range") or {}
            target = uri_to_path(uri) if isinstance(uri, str) else None
            if not target:
                continue
            real = os.path.realpath(target)
            if not real.startswith(real_root + os.sep) or not os.path.isfile(real):
                continue
            target_rel = os.path.relpath(real, real_root).replace(os.sep, "/")
            if target_rel == skip:
                continue
            start = where.get("start") or {}
            return target_rel, int(start.get("line") or 0) + 1, int(start.get("character") or 0)
        return None

    # ---- language servers ------------------------------------------------------------------------------

    def _sync_servers(self) -> None:
        wanted = {s.info.id: s for s in language_server_catalog.ready_servers()}
        if set(wanted) == set(self.servers):
            return
        # Dropped runs are detached and stop their process (LanguageServerRun._on_detached).
        kept = {k: v for k, v in self.servers.items() if k in wanted}
        for server_id, server in wanted.items():
            if server_id not in kept:
                kept[server_id] = LanguageServerRun(
                    server_id=server_id, name=server.info.name or server_id, languages=list(server.info.languages))
        self.servers = kept

    async def _on_servers_changed(self) -> None:
        """The catalog installed or removed a server: stop removed ones now, list new ones as idle."""
        gone = [run for k, run in self.servers.items()
                if k not in {s.info.id for s in language_server_catalog.ready_servers()}]
        for run in gone:
            await run._stop()
        self._sync_servers()

    def _wants(self, run: LanguageServerRun) -> bool:
        exts = run.extensions()
        return any(e in self._file_exts for e in exts)

    async def _symbols(self, query: str, case_sensitive: bool, regex: bool) -> list[SymbolMatch]:
        self._sync_servers()
        if not self.servers:
            return []
        await self._project_files()
        root = self._engine.root
        for run in self.servers.values():
            if run.status == "idle" and self._wants(run):
                run._ensure_started(root, self._files or [])
        runs = [r for r in self.servers.values() if r.status in ("starting", "ready")]
        if not runs:
            return []
        if regex:
            try:
                pattern = re.compile(query, 0 if case_sensitive else re.IGNORECASE)
            except re.error:
                return []
            words = re.findall(r"[A-Za-z0-9_]+", query)
            lsp_query = max(words, key=len) if words else ""
            if not lsp_query:
                return []
            match = lambda name: pattern.search(name) is not None  # noqa: E731
        else:
            lsp_query = query.strip()
            needle = lsp_query if case_sensitive else lsp_query.lower()
            match = lambda name: needle in (name if case_sensitive else name.lower())  # noqa: E731
        results = await asyncio.gather(*(r.symbols(lsp_query, _SYMBOL_TIMEOUT) for r in runs))
        out: dict[tuple, SymbolMatch] = {}
        for run, items in zip(runs, results):
            for item in items:
                sym = self._to_symbol(item, run.server_id)
                if sym is not None and match(sym.name):
                    out.setdefault((sym.file, sym.line, sym.name), sym)
        low = lsp_query.lower()

        def rank(s: SymbolMatch) -> tuple:
            name = s.name.lower()
            closeness = 0 if name == low else 1 if name.startswith(low) else 2
            return closeness, _KIND_RANK.get(s.kind_name, 2), len(s.name), s.file, s.line

        return sorted(out.values(), key=rank)[:_MAX_SYMBOLS]

    def _to_symbol(self, item: dict, server_id: str) -> SymbolMatch | None:
        """A workspace/symbol item as a SymbolMatch of a project file, or None (outside / ignored file)."""
        try:
            name = str(item["name"])
            location = item.get("location") or {}
            path = uri_to_path(location.get("uri") or "")
        except (KeyError, TypeError, AttributeError):
            return None
        if not path:
            return None
        root = os.path.realpath(self._engine.root)
        real = os.path.realpath(path)
        if not real.startswith(root + os.sep):
            return None
        rel = os.path.relpath(real, root).replace(os.sep, "/")
        if rel not in self._file_set:
            return None
        start = ((location.get("range") or {}).get("start") or {})
        kind = item.get("kind") if isinstance(item.get("kind"), int) else 0
        return SymbolMatch(
            name=name, kind=kind, kind_name=_KINDS[kind - 1] if 1 <= kind <= len(_KINDS) else "",
            container=str(item.get("containerName") or ""), file=rel,
            line=int(start.get("line", 0)) + 1, column=int(start.get("character", 0)) + 1, server_id=server_id)

    async def _resolve_symbols(self, names: list[str]) -> dict[str, SymbolMatch]:
        """Names with exactly one definition (exact, case-sensitive) the language servers know.
        Starts the project's servers; a starting one is waited for within _RESOLVE_TIMEOUT."""
        self._sync_servers()
        if not self.servers or not names:
            return {}
        await self._project_files()
        for run in self.servers.values():
            if run.status == "idle" and self._wants(run):
                run._ensure_started(self._engine.root, self._files or [])
        runs = [r for r in self.servers.values() if r.status in ("starting", "ready")]
        if not runs:
            return {}

        async def one(name: str) -> tuple[str, SymbolMatch | None]:
            results = await asyncio.gather(*(r.symbols(name, _RESOLVE_TIMEOUT) for r in runs))
            hits: dict[tuple, SymbolMatch] = {}
            for run, items in zip(runs, results):
                for item in items:
                    sym = self._to_symbol(item, run.server_id)
                    if sym is not None and sym.name == name:
                        hits.setdefault((sym.file, sym.line), sym)
            return name, next(iter(hits.values())) if len(hits) == 1 else None

        found = await asyncio.gather(*(one(n) for n in names[:_MAX_RESOLVE_SYMBOLS]))
        return {name: sym for name, sym in found if sym is not None}

    def _parse_ref(self, text: str) -> tuple[str, int | None] | None:
        """(repo-relative path, line or None) when *text* looks like a file reference, else None."""
        text = text.strip()
        if not text or len(text) > 1000 or "://" in text:
            return None
        m = _REF.fullmatch(text)
        if m is None:
            return None
        path = m.group("path")
        line_s = m.group("line") or m.group("hline")
        line = int(line_s) if line_s and int(line_s) > 0 else None
        if path.endswith("/") or path.startswith("-"):
            return None
        if os.path.isabs(path):
            root = os.path.realpath(self._engine.root)
            real = os.path.realpath(path)
            if real != root and not real.startswith(root + os.sep):
                return None
            path = os.path.relpath(real, root)
        while path.startswith("./"):
            path = path[2:]
        parts = path.split("/")
        if any(p in ("", ".", "..") for p in parts):
            return None
        # A bare word (no dir, no extension) is a name, not a file: symbols come with step 3.
        if len(parts) == 1 and "." not in parts[0].strip("."):
            return None
        return path, line

    async def _project_files(self) -> list[str]:
        async with self._files_lock:
            if self._files is None or time.monotonic() - self._files_at > _FILES_TTL:
                try:
                    self._files = await self._engine.list_files()
                except RuntimeError:
                    self._files = []
                self._files_at = time.monotonic()
                self._file_set = frozenset(self._files)
                self._file_exts = frozenset(_ext(f) for f in self._files)
            return self._files


def _miss_reason(items: list, real_root: str) -> str:
    """Why none of the server's locations *items* is a project file."""
    for item in items:
        uri = item.get("targetUri") or item.get("uri") if isinstance(item, dict) else None
        target = uri_to_path(uri) if isinstance(uri, str) else None
        if target:
            real = os.path.realpath(target)
            if not real.startswith(real_root + os.sep):
                return f"target outside the project: {target}"
            return f"target is not a file: {target}"
    return "no usable location in the answer" if items else "empty answer"


def _is_import_line(path: str, text: str | None, line: int) -> bool:
    """Whether the 1-based *line* of the file (*text*, None: as on disk) is in an import / re-export statement."""
    if text is None:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return False
    lines = text.splitlines()
    if not 0 < line <= len(lines):
        return False
    # The line itself, or the first line of the multi-line list it is in (`import {` / `from x import (` ... `a,`).
    for i in range(line - 1, max(-1, line - 1 - _IMPORT_LINES_BACK), -1):
        if _IMPORT_LINE.match(lines[i]):
            return True
        if i < line - 1 and not lines[i].rstrip().endswith((",", "{", "(")):
            return False
    return False


def _ext(path: str) -> str:
    """Lower-case extension without the dot; the lower-case file name when it has none (`dockerfile`)."""
    name = path.rsplit("/", 1)[-1].lower()
    return name.rsplit(".", 1)[-1] if "." in name.strip(".") else name
