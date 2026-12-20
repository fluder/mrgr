"""Small stdio LSP client: JSON-RPC with Content-Length framing.

Only what code search needs: initialize/initialized, textDocument/didOpen + didChange + didClose, workspace/symbol,
textDocument/definition, shutdown/exit. Requests the server sends us get a minimal answer so it doesn't wait on them.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

logger = logging.getLogger(__name__)

_STOP_TIMEOUT = 3.0


class LspError(Exception):
    pass


def path_to_uri(path: str) -> str:
    return Path(path).absolute().as_uri()


def uri_to_path(uri: str) -> str | None:
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return None
    return unquote(parsed.path)


class LspClient:
    """One language server process. *on_stderr* gets its stderr text; *on_stdout* the stdout lines that are not
    LSP messages (e.g. an error printed before it exits); *on_message* the (type, text) of its
    window/logMessage and window/showMessage notifications; *on_notification* the (method, params) of its other
    notifications (e.g. textDocument/publishDiagnostics); *on_exit* its exit code once it ends."""

    def __init__(self, argv: list[str], cwd: str, env: dict[str, str] | None = None,
                 on_stderr: Callable[[str], None] | None = None,
                 on_stdout: Callable[[str], None] | None = None,
                 on_exit: Callable[[int | None], None] | None = None,
                 on_message: Callable[[int, str], None] | None = None,
                 on_notification: Callable[[str, Any], None] | None = None) -> None:
        self.argv = argv
        self.cwd = cwd
        self.env = env
        self._on_stderr = on_stderr
        self._on_stdout = on_stdout
        self._on_exit = on_exit
        self._on_message = on_message
        self._on_notification = on_notification
        self._proc: asyncio.subprocess.Process | None = None
        self._next_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._tasks: list[asyncio.Task] = []
        self._write_lock = asyncio.Lock()
        self._closing = False
        self.capabilities: dict = {}

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def start(self) -> None:
        """Start the process (raises OSError when it can't be started)."""
        self._proc = await asyncio.create_subprocess_exec(
            *self.argv, cwd=self.cwd, env={**os.environ, **(self.env or {})},
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            limit=2 ** 24, start_new_session=True,
        )
        self._tasks = [
            asyncio.create_task(self._read_loop(), name=f"lsp-read-{self._proc.pid}"),
            asyncio.create_task(self._stderr_loop(), name=f"lsp-stderr-{self._proc.pid}"),
        ]

    async def initialize(self, root: str, timeout: float) -> dict:
        root_uri = path_to_uri(root)
        result = await self.request("initialize", {
            "processId": os.getpid(),
            "clientInfo": {"name": "mrgr"},
            "rootUri": root_uri,
            "rootPath": root,
            "workspaceFolders": [{"uri": root_uri, "name": os.path.basename(root) or root}],
            "capabilities": {
                "workspace": {
                    "symbol": {"dynamicRegistration": False},
                    "workspaceFolders": True,
                    "configuration": True,
                },
                "textDocument": {"synchronization": {"dynamicRegistration": False},
                                 "definition": {"dynamicRegistration": False, "linkSupport": True},
                                 "implementation": {"dynamicRegistration": False, "linkSupport": True},
                                 "publishDiagnostics": {"relatedInformation": False}},
                "window": {"workDoneProgress": False},
            },
        }, timeout=timeout)
        self.capabilities = (result or {}).get("capabilities") or {}
        await self.notify("initialized", {})
        return self.capabilities

    async def did_open(self, path: str, language_id: str, text: str) -> None:
        await self.notify("textDocument/didOpen", {
            "textDocument": {"uri": path_to_uri(path), "languageId": language_id, "version": 1, "text": text}})

    async def did_change(self, path: str, version: int, text: str) -> None:
        """The whole new content of an opened file (a change without range = full text)."""
        await self.notify("textDocument/didChange", {
            "textDocument": {"uri": path_to_uri(path), "version": version}, "contentChanges": [{"text": text}]})

    async def did_close(self, path: str) -> None:
        await self.notify("textDocument/didClose", {"textDocument": {"uri": path_to_uri(path)}})

    async def definition(self, path: str, line: int, character: int, timeout: float) -> list[dict]:
        """textDocument/definition at a 0-based position: Location / LocationLink dicts as the server sent them."""
        return await self._locations("textDocument/definition", path, line, character, timeout)

    async def implementation(self, path: str, line: int, character: int, timeout: float) -> list[dict]:
        """textDocument/implementation at a 0-based position: Location / LocationLink dicts as the server sent them."""
        return await self._locations("textDocument/implementation", path, line, character, timeout)

    async def workspace_symbol(self, query: str, timeout: float) -> list[dict]:
        """SymbolInformation / WorkspaceSymbol dicts as the server sent them."""
        result = await self.request("workspace/symbol", {"query": query}, timeout=timeout)
        return result if isinstance(result, list) else []

    async def stop(self) -> None:
        """shutdown + exit, then kill if it doesn't end."""
        if self._proc is None:
            return
        self._closing = True
        if self._proc.returncode is None:
            try:
                await self.request("shutdown", None, timeout=_STOP_TIMEOUT)
                await self.notify("exit", None)
                await asyncio.wait_for(self._proc.wait(), timeout=_STOP_TIMEOUT)
            except (LspError, TimeoutError, OSError, ConnectionError):
                pass
        if self._proc.returncode is None:
            try:
                os.killpg(self._proc.pid, 9)
            except (ProcessLookupError, PermissionError):
                pass
            await self._proc.wait()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._fail_pending(LspError("language server stopped"))

    async def request(self, method: str, params: Any, timeout: float) -> Any:
        if not self.running:
            raise LspError("language server is not running")
        self._next_id += 1
        msg_id = self._next_id
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = fut
        try:
            await self._send({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params})
            try:
                return await asyncio.wait_for(fut, timeout=timeout)
            except TimeoutError:
                await self.notify("$/cancelRequest", {"id": msg_id})
                raise
        finally:
            self._pending.pop(msg_id, None)

    async def notify(self, method: str, params: Any) -> None:
        if self.running:
            await self._send({"jsonrpc": "2.0", "method": method, "params": params})

    async def _locations(self, method: str, path: str, line: int, character: int, timeout: float) -> list[dict]:
        result = await self.request(method, {
            "textDocument": {"uri": path_to_uri(path)}, "position": {"line": line, "character": character}},
            timeout=timeout)
        if isinstance(result, dict):
            return [result]
        return result if isinstance(result, list) else []

    async def _send(self, msg: dict) -> None:
        body = json.dumps(msg).encode()
        assert self._proc is not None and self._proc.stdin is not None
        async with self._write_lock:
            try:
                self._proc.stdin.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
                await self._proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as e:
                raise LspError(f"language server pipe closed: {e}")

    async def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        stdout = self._proc.stdout
        try:
            while True:
                length = None
                while True:
                    line = await stdout.readline()
                    if not line:
                        return
                    line = line.strip()
                    if not line:
                        break
                    text = line.decode(errors="replace")
                    key, _, value = text.partition(":")
                    key = key.strip().lower()
                    if key == "content-length":
                        length = int(value.strip())
                    elif key != "content-type" and self._on_stdout is not None:
                        self._on_stdout(text + "\n")
                if length is None:
                    continue
                body = await stdout.readexactly(length)
                try:
                    msg = json.loads(body)
                except ValueError:
                    continue
                await self._dispatch(msg)
        except (asyncio.IncompleteReadError, ConnectionError):
            return
        finally:
            code = await self._proc.wait()
            self._fail_pending(LspError(f"exited with code {code}"))
            if self._on_exit is not None:
                self._on_exit(None if self._closing else code)

    async def _dispatch(self, msg: dict) -> None:
        if "id" in msg and "method" not in msg:
            fut = self._pending.get(msg["id"])
            if fut is not None and not fut.done():
                if "error" in msg:
                    err = msg["error"] or {}
                    fut.set_exception(LspError(str(err.get("message") or err)))
                else:
                    fut.set_result(msg.get("result"))
            return
        if "id" not in msg and msg.get("method") in ("window/logMessage", "window/showMessage"):
            params = msg.get("params") or {}
            if self._on_message is not None and isinstance(params, dict):
                kind = params.get("type")
                self._on_message(kind if isinstance(kind, int) else 4, str(params.get("message") or ""))
            return
        if "id" not in msg:
            method = msg.get("method")
            if self._on_notification is not None and isinstance(method, str):
                try:
                    self._on_notification(method, msg.get("params"))
                except Exception:
                    logger.exception("language server notification %s: handler failed", method)
            return
        if "id" in msg:  # a request from the server
            method = msg.get("method")
            params = msg.get("params") or {}
            if method == "workspace/configuration":
                reply = {"result": [None] * len(params.get("items") or [])}
            elif method == "workspace/workspaceFolders":
                reply = {"result": [{"uri": path_to_uri(self.cwd), "name": os.path.basename(self.cwd)}]}
            elif method in ("window/workDoneProgress/create", "client/registerCapability",
                            "client/unregisterCapability", "window/showMessageRequest"):
                reply = {"result": None}
            else:
                reply = {"error": {"code": -32601, "message": f"method not supported: {method}"}}
            try:
                await self._send({"jsonrpc": "2.0", "id": msg["id"], **reply})
            except LspError:
                pass

    async def _stderr_loop(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        while True:
            chunk = await self._proc.stderr.read(4096)
            if not chunk:
                return
            if self._on_stderr is not None:
                self._on_stderr(chunk.decode(errors="replace"))

    def _fail_pending(self, error: Exception) -> None:
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(error)
