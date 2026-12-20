import asyncio
from typing import AsyncIterator

import websockets

from api_interface.schemas.proto import ObservableRpcEnvelopeSchema
from api_interface.ws_chunking import CHUNK_SIZE, ChunkReassembler
from api_interface.rpc_connection import ObservableRpcConnection, RpcTransport
from common.router import Router

from agent.infra.transport.browser_session import BrowserSession
from agent.infra.transport.browser_session_registry import BrowserSessionRegistry
import agent.settings as settings
from common.tracing import traced

from agent.log import connection as logger


class WsClientTransport(RpcTransport):
    def __init__(self, ws: websockets.WebSocketClientProtocol):
        self._ws = ws

    async def send_text(self, text: str) -> None:
        await self._ws.send(text)

    async def close(self) -> None:
        await self._ws.close()

    def __aiter__(self) -> AsyncIterator[str]:
        return self._ws.__aiter__()


class ServerConnection(ObservableRpcConnection):
    def __init__(self, router: Router, session_factory):
        self.browser_sessions = BrowserSessionRegistry(self, session_factory)
        conn_router = Router()
        conn_router.include(router, *self.context.values())
        super().__init__(None, conn_router)

    @property
    def context(self) -> dict:
        return {
            BrowserSessionRegistry: self.browser_sessions,
            ServerConnection: self,
        }

    # ── ObservableRpcConnection overrides ─────────────────────────────────────

    async def _get_dispatch_context_extra(self, envelope: ObservableRpcEnvelopeSchema) -> dict:
        bs = self.browser_sessions.get(envelope.session_id) if envelope.session_id else None
        return {BrowserSession: bs}

    async def _post_dispatch(self, envelope: ObservableRpcEnvelopeSchema) -> None:
        if envelope.session_id:
            bs = self.browser_sessions.get(envelope.session_id)
            if bs is not None:
                await bs.flush_pending_changes()


async def connect_mrgr_server(conn: ServerConnection, *, reconnect_delay: float = 5.0) -> None:
    ws_url = settings.API_URL.rstrip("/").replace("http://", "ws://").replace("https://", "wss://")
    ws_url = f"{ws_url}/ws/agent/?token="
    log_url = f"{ws_url}***"  # never log the token
    ws_url += settings.TOKEN

    @traced(kind="ws")
    async def _open_ws() -> websockets.ClientConnection:
        # No arguments: the URL carries the token and must not become a span attribute.
        return await websockets.connect(ws_url, max_size=CHUNK_SIZE + 4096)

    async def _connect() -> None:
        await conn.browser_sessions.close_all()

        logger.info(f"Connecting to {log_url}")
        async with await _open_ws() as ws:
            conn._transport = WsClientTransport(ws)
            conn._reassembler = ChunkReassembler()
            logger.info(f"Connected. Root folder: {settings.ROOT_FOLDER!r}")

            try:
                await conn.run()
            finally:
                conn._transport = None

    while True:
        try:
            await _connect()
        except Exception:
            logger.exception("Disconnected — reconnecting in %.0fs", reconnect_delay)
            await asyncio.sleep(reconnect_delay)
