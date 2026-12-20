"""A language server process of one project (code search): started on the first search that needs it."""
from __future__ import annotations

import asyncio
import collections
import logging
import os
import signal
from datetime import datetime, timezone
from typing import Optional

from pydantic import Field, PrivateAttr

from common import Observable
from agent.infra.engines.lsp import mason_registry
from agent.infra.engines.lsp.client import LspClient, LspError, uri_to_path
from agent.shared.types.code_search import CodeDiagnostic
from agent.shared.types.language_server import LanguageServerAttempt
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

_INIT_TIMEOUT = 60.0
_STDERR_MAX = 64 * 1024  # kept tail of stderr, of other stdout output and of the server's log messages, per attempt
_ATTEMPTS_MAX = 5  # starts kept in the log (newest), so a server's log stays under ~640 KiB
_MESSAGE_TYPES = {1: "error", 2: "warning", 3: "info", 4: "log", 5: "debug"}
# Right after initialize a server may still be reading the workspace and answer [] (pyright: ~3 s on this
# repo). Until its first non-empty answer, within this window, an empty answer is asked again.
_WARM_WINDOW = 20.0
_WARM_RETRY = 0.5
_WATCHED_MAX = 20  # files with diagnostics kept per server (the editor's tab cap is lower)
_DIAGNOSTICS_MAX = 200  # diagnostics kept per file (the first ones by position)
_DIAGNOSTIC_TEXT_MAX = 2000  # characters of a diagnostic's message
# Diagnostics with a lower code (TypeScript: syntax errors, 1xxx) are dropped: the editor shows those itself.
_DIAGNOSTIC_MIN_CODE = 2000


class LanguageServerRun(Observable):
    server_id: str
    name: str = ""
    languages: list[str] = Field(default_factory=list)
    # idle (installed, not started in this project) | starting | ready | failed
    status: str = Field(default="idle")
    error: Optional[str] = Field(default=None)  # e.g. "exited with code 1", "initialize failed: <msg>"
    # What the running server reports for the files the editor watches (CodeSearchContext.watch_diagnostics);
    # key = project-relative path. Emptied when the server stops or fails.
    diagnostics: dict[str, list[CodeDiagnostic]] = Field(default_factory=dict)

    _client: LspClient | None = PrivateAttr(default=None)
    _start_task: asyncio.Task | None = PrivateAttr(default=None)
    # The last starts with their stderr; fetched on demand (CodeSearchContext.server_log), not synced.
    _attempts: collections.deque = PrivateAttr(default_factory=lambda: collections.deque(maxlen=_ATTEMPTS_MAX))
    _ready_at: float = PrivateAttr(default=0.0)
    _warmed: bool = PrivateAttr(default=False)
    _definition_warmed: bool = PrivateAttr(default=False)  # a definition resolved since the start (see _warming)
    _opened: dict[str, int] = PrivateAttr(default_factory=dict)  # absolute path -> version sent (didOpen/didChange)
    _opened_at_start: set[str] = PrivateAttr(default_factory=set)  # absolute paths opened to load the project
    _watched: dict[str, str] = PrivateAttr(default_factory=dict)  # absolute path -> project-relative path

    @ui_exposed
    def extensions(self) -> tuple[str, ...]:
        try:
            return mason_registry.launch_command(self.server_id)[2] or mason_registry.extensions_for(self.languages)
        except RuntimeError:
            return mason_registry.extensions_for(self.languages)

    @ui_exposed
    async def symbols(self, query: str, timeout: float) -> list[dict]:
        """workspace/symbol of *query*; waits for a starting server within *timeout*. [] when not usable."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        if self.status == "starting" and self._start_task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._start_task), timeout=timeout)
            except (TimeoutError, asyncio.CancelledError):
                return []
        if self.status != "ready" or self._client is None:
            return []
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0 or self._client is None:
                return []
            try:
                items = await self._client.workspace_symbol(query, timeout=remaining)
            except (TimeoutError, LspError):
                return []
            if items:
                self._warmed = True
                return items
            if self._warmed or loop.time() > self._ready_at + _WARM_WINDOW or deadline - loop.time() < _WARM_RETRY:
                return items
            await asyncio.sleep(_WARM_RETRY)

    def _ensure_started(self, root: str, files: list[str]) -> None:
        """Start the server in the background unless it is starting, running or failed. *files*: the project's
        files (relative), for servers that need some opened first (typescript-language-server)."""
        if self.status != "idle":
            return
        self.status = "starting"
        self.error = None
        self._start_task = self.create_task(self._start(root, files), name=f"lsp-start-{self.server_id}")

    async def _start(self, root: str, files: list[str]) -> None:
        client: LspClient | None = None
        try:
            attempt = LanguageServerAttempt(started_at=_now(), cwd=root)
            self._attempts.append(attempt)
            argv, env, _ = mason_registry.launch_command(self.server_id)
            attempt.command = list(argv)
            client = LspClient(argv, cwd=root, env=env, on_stderr=lambda text: _append_stderr(attempt, text),
                               on_stdout=lambda text: _append_stdout(attempt, text),
                               on_exit=lambda code: self._exited(attempt, code),
                               on_message=lambda kind, text: _append_message(attempt, kind, text),
                               on_notification=lambda method, params: self._notified(client, method, params))
            self._client = client
            self._opened = {}
            self._opened_at_start = set()
            await client.start()
            await client.initialize(root, timeout=_INIT_TIMEOUT)
            await self._open_files(client, root, files)
            self._ready_at = asyncio.get_running_loop().time()
            self._warmed = False
            attempt.ready_at = _now()
            self._definition_warmed = False
            self.status = "ready"
        except asyncio.CancelledError:
            raise
        except (OSError, RuntimeError) as e:
            self._fail(f"can't start: {e}")
        except TimeoutError:
            self._fail(f"initialize failed: no answer in {int(_INIT_TIMEOUT)} s")
        except LspError as e:
            self._fail(f"initialize failed: {e}")
        if self.status == "failed" and client is not None:
            await client.stop()

    async def _open_files(self, client: LspClient, root: str, files: list[str]) -> None:
        for rel, language_id in mason_registry.files_to_open(self.server_id, files):
            try:
                with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            await client.did_open(os.path.join(root, rel), language_id, text)
            self._opened[os.path.join(root, rel)] = 1
            self._opened_at_start.add(os.path.join(root, rel))

    def _fail(self, error: str) -> None:
        self.error = error.splitlines()[0] if error else "failed"
        self.status = "failed"
        self._clear_diagnostics()
        attempt = self._attempts[-1] if self._attempts else None
        if attempt is not None and attempt.end is None:
            attempt.end, attempt.ended_at = error or "failed", _now()

    def _exited(self, attempt: LanguageServerAttempt, code: int | None) -> None:
        """The process of *attempt* ended; *code* is None when we stopped it."""
        if attempt.end is None:
            attempt.end, attempt.ended_at = _exit_text(code), _now()
        if code is not None and self.status in ("starting", "ready") and self._attempts and \
                self._attempts[-1] is attempt:
            self._fail(attempt.end)

    def _attempts_log(self) -> list[LanguageServerAttempt]:
        """The kept starts, newest first (copies)."""
        return [a.model_copy() for a in reversed(self._attempts)]

    def _warming(self) -> bool:
        """Ready, but no definition has resolved yet within the warm window: the server may still be loading
        the project and answer [] or the import line of an imported name."""
        return (self.status == "ready" and not self._definition_warmed
                and asyncio.get_running_loop().time() <= self._ready_at + _WARM_WINDOW)

    async def _definition(self, path: str, text: str | None, line: int, character: int,
                         timeout: float, method: str = "definition") -> tuple[list[dict], str]:
        """textDocument/definition (*method* "implementation": textDocument/implementation) at a 0-based position
        of the file *path* (absolute) with content *text* (None: as on disk); waits for a starting server within
        *timeout*. (locations, "") or ([], why nothing: "server not ready in 10 s", "empty answer", ...)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        if self.status == "starting" and self._start_task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._start_task), timeout=timeout)
            except (TimeoutError, asyncio.CancelledError):
                return [], f"server not ready in {timeout:.1f} s"
        client = self._client
        if self.status == "failed":
            return [], f"server failed: {self.error}"
        if self.status != "ready" or client is None:
            return [], f"server {self.status}"
        if text is None:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError as e:
                return [], f"can't read the file: {e}"
        try:
            await self._sync(client, path, text)
            ask = client.implementation if method == "implementation" else client.definition
            items = await ask(path, line, character, timeout=max(0.1, deadline - loop.time()))
        except TimeoutError:
            return [], f"no answer in {timeout:.1f} s"
        except LspError as e:
            return [], f"server error: {e}"
        return items, "" if items else "empty answer"

    async def _sync(self, client: LspClient, path: str, text: str) -> None:
        """Send *text* as the content of the file *path* (absolute): didOpen the first time, then didChange."""
        version = self._opened.get(path)
        if version is None:
            self._opened[path] = 1
            await client.did_open(path, mason_registry.language_id(path), text)
        else:
            self._opened[path] = version + 1
            await client.did_change(path, version + 1, text)

    async def _watch(self, path: str, rel: str, text: str | None) -> bool:
        """Keep the server's diagnostics of the file *path* (absolute; *rel* project-relative) in `diagnostics`
        and send *text* (None: as on disk) as its content. Only while the server is ready: it is never started
        here. False when it isn't ready, the file can't be read or the cap of watched files is reached."""
        client = self._client
        if self.status != "ready" or client is None:
            return False
        if path not in self._watched and len(self._watched) >= _WATCHED_MAX:
            return False
        if text is None:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                return False
        self._watched[path] = rel
        try:
            await self._sync(client, path, text)
        except LspError:
            return False
        return True

    async def _unwatch(self, path: str) -> None:
        """Stop keeping the diagnostics of *path* (absolute) and drop them. A file the server opened to load the
        project stays open with its disk content; others are closed."""
        rel = self._watched.pop(path, None)
        if rel is None:
            return
        self.diagnostics.pop(rel, None)
        client = self._client
        if client is None or self.status != "ready" or path not in self._opened:
            return
        try:
            if path in self._opened_at_start:
                with open(path, encoding="utf-8", errors="replace") as f:
                    await self._sync(client, path, f.read())
            else:
                del self._opened[path]
                await client.did_close(path)
        except (OSError, LspError):
            pass

    def _notified(self, client: LspClient, method: str, params) -> None:
        """A notification of *client*: textDocument/publishDiagnostics of a watched file go to `diagnostics`."""
        if method != "textDocument/publishDiagnostics" or client is not self._client or not isinstance(params, dict):
            return
        uri = params.get("uri")
        path = uri_to_path(uri) if isinstance(uri, str) else None
        if not path:
            return
        rel = self._watched.get(path)
        if rel is None:
            real = os.path.realpath(path)
            rel = next((r for p, r in self._watched.items() if os.path.realpath(p) == real), None)
            if rel is None:
                return
        items = [d for d in (_diagnostic(item) for item in params.get("diagnostics") or []) if d is not None]
        items.sort(key=lambda d: (d.line, d.column))
        self.diagnostics[rel] = items[:_DIAGNOSTICS_MAX]

    def _clear_diagnostics(self) -> None:
        self._watched = {}
        if self.diagnostics:
            self.diagnostics = {}

    async def _stop(self) -> None:
        task, self._start_task = self._start_task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        client, self._client = self._client, None
        self._clear_diagnostics()
        if client is not None:
            await client.stop()

    async def _reset(self) -> None:
        """Stop it and make it idle again (retry)."""
        await self._stop()
        self.error = None
        self.status = "idle"

    async def _on_detached(self) -> None:
        await super()._on_detached()
        await self._stop()


def _diagnostic(item) -> CodeDiagnostic | None:
    """An LSP Diagnostic as a CodeDiagnostic (1-based), or None when malformed or its code is below
    _DIAGNOSTIC_MIN_CODE (or not a number)."""
    try:
        code = item.get("code")
        if isinstance(code, str) and code.isdigit():
            code = int(code)
        if not isinstance(code, int) or isinstance(code, bool) or code < _DIAGNOSTIC_MIN_CODE:
            return None
        start, end = item["range"]["start"], item["range"]["end"]
        severity = item.get("severity")
        return CodeDiagnostic(
            line=int(start["line"]) + 1, column=int(start["character"]) + 1,
            end_line=int(end["line"]) + 1, end_column=int(end["character"]) + 1,
            severity=severity if isinstance(severity, int) and 1 <= severity <= 4 else 1, code=code,
            message=str(item.get("message") or "")[:_DIAGNOSTIC_TEXT_MAX], source=str(item.get("source") or ""))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _exit_text(code: int | None) -> str:
    if code is None:
        return "stopped"
    if code < 0:
        try:
            return f"killed by signal {signal.Signals(-code).name}"
        except ValueError:
            return f"killed by signal {-code}"
    return f"exited with code {code}"


def _append_message(attempt: LanguageServerAttempt, kind: int, text: str) -> None:
    out = attempt.messages + f"[{_MESSAGE_TYPES.get(kind, 'log')}] {text.rstrip()}\n"
    if len(out) > _STDERR_MAX:
        out = out[-_STDERR_MAX:]
        attempt.messages_truncated = True
    attempt.messages = out


def _append_stderr(attempt: LanguageServerAttempt, text: str) -> None:
    out = attempt.stderr + text
    if len(out) > _STDERR_MAX:
        out = out[-_STDERR_MAX:]
        attempt.stderr_truncated = True
    attempt.stderr = out


def _append_stdout(attempt: LanguageServerAttempt, text: str) -> None:
    out = attempt.stdout + text
    if len(out) > _STDERR_MAX:
        out = out[-_STDERR_MAX:]
        attempt.stdout_truncated = True
    attempt.stdout = out
