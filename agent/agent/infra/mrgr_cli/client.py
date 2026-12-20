"""Connection to mrgr-agent's CLI endpoint: ObservableRPC over WebSocket,
the same protocol as the frontend↔agent link (see agent/infra/transport/cli_server.py).

Calls are `rpc_call` chains rooted at the agent session's `project` or `container`
(see agent/api/handlers/cli.py), e.g. `rpc(TERMINALS, terminal_id, call("send_keys", "ls\\n"))`."""

import asyncio
import atexit
import os
import sys
import uuid
from typing import AsyncIterator
from urllib.parse import quote

from websockets.asyncio.client import ClientConnection, connect, unix_connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from api_interface.errors import RemoteRpcError as CallError
from api_interface.rpc_connection import ObservableRpcConnection, RpcTransport
from api_interface.ws_chunking import CHUNK_SIZE
from common.router import Router

from .output import fail, print_added

# Chain roots: `project` (the owning Project) or `container` (its opened container); see agent/api/handlers/cli.py.
DEPLOYMENT = "project.deployment"
TERMINALS = "project.deployment.terminal_sessions"
BROWSERS = "project.deployment.browser_sessions"
PROCESSES = "project.deployment.processes.processes"
WORKSPACE = "container.workspace"
SESSION_DEPLOYMENT = "session_deployment"  # deploys of this session's own worktree

# The docopt command words of this invocation ("task show"), sent in the connect query: mrgr-agent names
# the command's trace after them. Never raw argv: arguments carry message text, paths, ids.
_command = ""


def set_command(args: dict, argv: list[str]) -> None:
    """Keep the argv tokens that are docopt commands of this invocation (keys without <> or --, set
    True), each once: only words of the usage text, never argument values."""
    words: list[str] = []
    for token in argv:
        if (token not in words and not token.startswith(("-", "<")) and args.get(token) is True):
            words.append(token)
    global _command
    _command = " ".join(words)


def agent_session_id() -> str:
    sid = os.environ.get("MRGR_AGENT_SESSION_ID")
    if sid:
        return sid
    cwd_name = os.path.basename(os.getcwd())
    try:
        uuid.UUID(cwd_name)
    except ValueError:
        print("error: MRGR_AGENT_SESSION_ID not set — run mrgr from inside an mrgr agent session", file=sys.stderr)
        sys.exit(1)
    return cwd_name


def call(name: str, *args, **kwargs) -> dict:
    """A method-call step of a chain."""
    return {"method": name, "args": list(args), "kwargs": kwargs}


def _chain(steps) -> list[dict]:
    chain: list[dict] = []
    for step in steps:
        if isinstance(step, dict):
            chain.append(step)
        else:
            chain.extend({"method": part} for part in str(step).split("."))
    return chain


class _WsTransport(RpcTransport):
    def __init__(self, ws: ClientConnection):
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


class _Client:
    """One connection per CLI invocation, driven from sync code on a private event loop."""

    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._ws: ClientConnection | None = None
        self._conn: ObservableRpcConnection | None = None
        self._reader: asyncio.Task | None = None

    def request(self, chain: list[dict], timeout: float | None):
        try:
            return self._loop.run_until_complete(self._request(chain, timeout))
        except asyncio.TimeoutError:
            raise CallError("TimeoutError", f"no reply from mrgr-agent within {timeout:g}s") from None

    def close(self) -> None:
        if self._ws is not None:
            self._loop.run_until_complete(self._ws.close())
            if self._reader is not None:
                self._loop.run_until_complete(asyncio.gather(self._reader, return_exceptions=True))
        self._loop.close()

    async def _connect(self) -> None:
        base = os.environ.get("MRGR_RPC_URL", "ws://127.0.0.1:7771").rstrip("/")
        try:
            if base.startswith("unix:"):
                # Jailed agents: a per-session socket; the server knows the session from it.
                path = base[len("unix:"):].lstrip("/")
                sid = os.environ.get("MRGR_AGENT_SESSION_ID")
                query = "&".join(f"{k}={quote(v)}" for k, v in (("session_id", sid), ("command", _command)) if v)
                uri = "ws://localhost/" + (f"?{query}" if query else "")
                self._ws = await unix_connect("/" + path, uri=uri, max_size=CHUNK_SIZE + 4096)
            else:
                url = f"{base}/?session_id={quote(agent_session_id())}" + (f"&command={quote(_command)}" if _command else "")
                self._ws = await connect(url, max_size=CHUNK_SIZE + 4096)
        except (OSError, InvalidHandshake) as exc:
            print(f"error: cannot connect to mrgr-agent at {base}: {exc}", file=sys.stderr)
            print("       is mrgr-agent running? check MRGR_RPC_URL env var", file=sys.stderr)
            sys.exit(1)
        self._conn = ObservableRpcConnection(_WsTransport(self._ws), Router(), disconnect_error="mrgr-agent closed the connection")
        self._reader = asyncio.create_task(self._conn.run())

    async def _request(self, chain: list[dict], timeout: float | None):
        if self._conn is None:
            await self._connect()
        try:
            return await self._conn.request({"type": "rpc_call", "chain": chain}, timeout=timeout)
        except ConnectionClosed as exc:
            raise CallError("RpcError", f"mrgr-agent closed the connection: {exc}") from exc


_client = _Client()
atexit.register(_client.close)


def rpc_raw(*steps, timeout: float | None = 30.0):
    """Resolve a chain on this agent session's Session, like a frontend rpc_call.

    Steps are dotted attribute paths / list item ids (str) or `call(...)` steps.
    Raises CallError (code + fields) for errors reported by mrgr-agent."""
    return _client.request(_chain(steps), timeout)


def run_async(main) -> object:
    """Run ``main(rpc_async, closed)`` on the CLI's event loop, for commands that serve connections
    (`mrgr browser cdp`): ``await rpc_async(*steps)`` is rpc_raw without blocking the loop, ``closed``
    a future done when mrgr-agent closes the connection."""
    async def _run():
        if _client._conn is None:
            await _client._connect()

        async def rpc_async(*steps, timeout: float | None = 30.0):
            return await _client._request(_chain(steps), timeout)

        return await main(rpc_async, _client._reader)
    return _client._loop.run_until_complete(_run())


def rpc(*steps, timeout: float | None = 30.0):
    """Like _call_raw, but prints the error and exits."""
    try:
        return rpc_raw(*steps, timeout=timeout)
    except CallError as exc:
        fail(str(exc))


def _preview_messages() -> None:
    """Team members: messages that arrived during the turn, after any command that reached
    mrgr-agent (see ProjectTeam.preview). Silent for sessions that aren't members."""
    if _client._conn is None:
        return
    try:
        text = _client.request(_chain([TEAM, call("preview")]), 2.0)  # never holds a command up
    except Exception:
        return
    if text:
        print_added(text)


TEAM = "team"
atexit.register(_preview_messages)  # runs before _client.close (atexit is last-in, first-out)
