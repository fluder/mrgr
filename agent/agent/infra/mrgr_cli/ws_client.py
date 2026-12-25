"""WsClient: the connection to mrgr-agent for every command (websockets, on a private event loop)."""

import asyncio
import os
from typing import AsyncIterator

from websockets.asyncio.client import ClientConnection, connect, unix_connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from api_interface.errors import RemoteRpcError
from api_interface.rpc_connection import ObservableRpcConnection, RpcTransport
from api_interface.ws_chunking import CHUNK_SIZE
from common.router import Router

from .client import CallError, agent_session_id, connect_failed, connect_query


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


class WsClient:
    """One connection per CLI invocation, driven from sync code on a private event loop."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self._ws: ClientConnection | None = None
        self._conn: ObservableRpcConnection | None = None
        self.reader: asyncio.Task | None = None

    @property
    def connected(self) -> bool:
        return self._conn is not None

    def request(self, chain: list[dict], timeout: float | None):
        try:
            return self.loop.run_until_complete(self.request_async(chain, timeout))
        except asyncio.TimeoutError:
            raise CallError("TimeoutError", f"no reply from mrgr-agent within {timeout:g}s") from None

    def close(self) -> None:
        if self._ws is not None:
            self.loop.run_until_complete(self._ws.close())
            if self.reader is not None:
                self.loop.run_until_complete(asyncio.gather(self.reader, return_exceptions=True))
        self.loop.close()

    async def connect(self) -> None:
        base = os.environ.get("MRGR_RPC_URL", "ws://127.0.0.1:7771").rstrip("/")
        try:
            if base.startswith("unix:"):
                # Jailed agents: a per-session socket; the server knows the session from it.
                path = base[len("unix:"):].lstrip("/")
                query = connect_query(os.environ.get("MRGR_AGENT_SESSION_ID"))
                uri = "ws://localhost/" + (f"?{query}" if query else "")
                self._ws = await unix_connect("/" + path, uri=uri, max_size=CHUNK_SIZE + 4096)
            else:
                url = f"{base}/?{connect_query(agent_session_id())}"
                self._ws = await connect(url, max_size=CHUNK_SIZE + 4096)
        except (OSError, InvalidHandshake) as exc:
            connect_failed(base, exc)
        self._conn = ObservableRpcConnection(_WsTransport(self._ws), Router(), disconnect_error="mrgr-agent closed the connection")
        self.reader = asyncio.create_task(self._conn.run())

    async def request_async(self, chain: list[dict], timeout: float | None):
        if not self.connected:
            await self.connect()
        try:
            return await self._conn.request({"type": "rpc_call", "chain": chain}, timeout=timeout)
        except RemoteRpcError as exc:
            raise CallError(exc.code, str(exc), exc.fields) from exc
        except ConnectionClosed as exc:
            raise CallError("RpcError", f"mrgr-agent closed the connection: {exc}") from exc
