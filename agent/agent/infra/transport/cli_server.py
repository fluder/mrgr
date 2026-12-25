"""Local WebSocket endpoint for the `mrgr` CLI run by agent subprocesses.

Speaks the same ObservableRPC protocol as the frontend↔agent link
(`api_interface.rpc_connection`). Each CLI process opens one connection for
one agent session: `ws://<host>:<port>/?session_id=<agent session id>`; the id
is exposed to handlers as `CliConnection.agent_session_id`.

Tracing: each connection is one CLI command, traced as one root span `mrgr <command>` (trace.kind=cli). The
CLI sends its docopt command words in the `command` query parameter (never its arguments); every request of
the connection runs under that span, so its `rpc <chain>` span and the app/infra spans below it share the trace.
The CLI also sends its process start time (`started_ns`, wall clock ns): the span starts then and
`cli.startup_ms` is the time to connect (an older CLI sends none: the span starts at connect). Requests the
handlers count instead of tracing one by one (`polls`, e.g. a deploy's output follow) end up as `cli.polls`.

Jailed agents can't reach the TCP port (own network namespace). Each of them gets its own Unix
socket instead (`add_session_socket`), bind-mounted into its jail. A connection's session is
then **the socket it arrived on**; a `session_id` query that doesn't match is rejected, so a
session can't act as another one."""

from __future__ import annotations

import os
import re
import time

from typing import AsyncIterator
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import Server, ServerConnection, serve, unix_serve
from websockets.exceptions import ConnectionClosed
from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from api_interface.rpc_connection import ObservableRpcConnection, RpcTransport
from api_interface.schemas.proto import ObservableRpcEnvelopeSchema
from common import Observable
from api_interface.ws_chunking import CHUNK_SIZE
from common.router import Router
from common.tracing import tracing_enabled

from agent.log import rpc as logger


class WsServerTransport(RpcTransport):
    def __init__(self, ws: ServerConnection):
        self._ws = ws

    async def send_text(self, text: str) -> None:
        await self._ws.send(text)

    async def close(self) -> None:
        await self._ws.close()

    async def __aiter__(self) -> AsyncIterator[str]:
        try:
            async for message in self._ws:
                yield message
        except ConnectionClosed:
            return


_tracer = trace.get_tracer("mrgr")
# Command words only (as the CLI sends them): anything else is dropped, never put into a span.
_COMMAND = re.compile(r"[a-z][a-z-]{0,30}(?: [a-z][a-z-]{0,30}){0,4}")
_MAX_STARTUP_NS = 60 * 10**9  # a start time older than this (or in the future) is ignored


def _started_ns(value: str, now_ns: int) -> int | None:
    """The CLI's process start time if it is plausible (digits, within the last minute)."""
    if not (value.isascii() and value.isdigit()):  # Unicode digits would make int() raise
        return None
    started = int(value)
    return started if now_ns - _MAX_STARTUP_NS <= started <= now_ns else None


class CliConnection(ObservableRpcConnection):
    def __init__(self, transport: RpcTransport, router: Router, agent_session_id: str,
                 span: trace.Span | None = None):
        self.agent_session_id = agent_session_id
        # Project container opened lazily by handlers; lives as long as the connection.
        self.container: Observable | None = None
        self.span = span  # the command's root span (CliServer._handle)
        self.in_flight = 0  # requests being handled
        self.polls = 0  # requests run without a span of their own (handlers count them; cli.polls)
        super().__init__(transport, router)

    async def close_container(self) -> None:
        container, self.container = self.container, None
        if container is not None:
            # Parentless root: detach explicitly to stop its tasks and file watchers.
            await container._on_detached()

    async def _dispatch_and_reply(self, envelope: ObservableRpcEnvelopeSchema, payload: dict) -> None:
        # Each envelope runs in its own task, which starts without the span (install_task_factory).
        self.in_flight += 1
        try:
            if self.span is None:
                await super()._dispatch_and_reply(envelope, payload)
                return
            with trace.use_span(self.span, end_on_exit=False, record_exception=False, set_status_on_exception=False):
                await super()._dispatch_and_reply(envelope, payload)
        finally:
            self.in_flight -= 1

    async def _get_dispatch_context_extra(self, envelope: ObservableRpcEnvelopeSchema) -> dict:
        return {CliConnection: self}


SESSION_SOCKET_DIR = os.getenv("MRGR_CLI_SOCKET_DIR", "/run/mrgr/rpc")
_current: "CliServer | None" = None


def current() -> "CliServer | None":
    return _current


class CliServer:
    def __init__(self, router: Router, host: str, port: int):
        self._router = router
        self._host = host
        self._port = port
        self._server: Server | None = None
        self._session_servers: dict[str, tuple[Server, str]] = {}

    async def start(self) -> None:
        global _current
        self._server = await serve(self._handle, self._host, self._port, max_size=CHUNK_SIZE + 4096)
        _current = self
        logger.info("cli: listening on ws://%s:%d", self._host, self._port)

    async def stop(self) -> None:
        global _current
        for sid in list(self._session_servers):
            await self.remove_session_socket(sid)
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        if _current is self:
            _current = None

    async def add_session_socket(self, session_id: str, path: str | None = None) -> str:
        """A Unix socket that serves only ``session_id``; returns its path. ``path`` defaults to
        the shared session socket dir (nsjail bind-mounts it); Fence jails put it in their own
        runtime dir."""
        await self.remove_session_socket(session_id)
        if path is None:
            os.makedirs(SESSION_SOCKET_DIR, mode=0o750, exist_ok=True)
            safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in session_id)[:80]
            path = os.path.join(SESSION_SOCKET_DIR, f"{safe}.sock")
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass

        async def handler(ws: ServerConnection) -> None:
            await self._handle(ws, bound_session_id=session_id)

        server = await unix_serve(handler, path, max_size=CHUNK_SIZE + 4096)
        os.chmod(path, 0o600)  # the jail's uid is the same as mrgr-agent's
        self._session_servers[session_id] = (server, path)
        logger.debug("cli: session socket %s for %s", path, session_id)
        return path

    async def remove_session_socket(self, session_id: str) -> None:
        entry = self._session_servers.pop(session_id, None)
        if entry is None:
            return
        server, path = entry
        server.close()
        await server.wait_closed()
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass

    async def _handle(self, ws: ServerConnection, bound_session_id: str | None = None) -> None:
        query = parse_qs(urlsplit(ws.request.path).query) if ws.request else {}
        agent_session_id = (query.get("session_id") or [None])[0]
        if bound_session_id is not None:
            if agent_session_id and agent_session_id != bound_session_id:
                logger.warning("cli: session %s tried to act as %s", bound_session_id, agent_session_id)
                await ws.close(1008, "session_id does not match this socket")
                return
            agent_session_id = bound_session_id
        if not agent_session_id:
            await ws.close(1008, "session_id query parameter is required")
            return
        logger.debug("cli: connected agent_session_id=%s", agent_session_id)
        command = (query.get("command") or [""])[0]
        command = command if _COMMAND.fullmatch(command) else ""
        attributes = {"trace.kind": "cli", "cli.command": command, "session_id": agent_session_id}
        started = None
        if tracing_enabled():
            now_ns = time.time_ns()
            started = _started_ns((query.get("started_ns") or [""])[0], now_ns)
        if started is not None:
            attributes["cli.startup_ms"] = round((now_ns - started) / 1e6, 1)
        span = _tracer.start_span(f"mrgr {command}".rstrip(), context=otel_context.Context(), attributes=attributes,
                                  start_time=started)
        conn = CliConnection(WsServerTransport(ws), self._router, agent_session_id, span)
        try:
            with trace.use_span(span, end_on_exit=False, record_exception=False, set_status_on_exception=False):
                try:
                    await conn.run()
                finally:
                    if conn.polls:
                        span.set_attribute("cli.polls", conn.polls)
                    if conn.in_flight:  # the CLI went away (timeout, Ctrl-C) while a request was handled
                        span.set_attribute("cli.pending_requests", conn.in_flight)
                        span.set_status(Status(StatusCode.ERROR, "connection closed with a pending request"))
                    await conn.close_container()
        finally:
            span.end()
