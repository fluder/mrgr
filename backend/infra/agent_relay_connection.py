import asyncio
import logging
import time
from typing import AsyncIterator

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from api_interface.rpc_connection import ObservableRpcConnection, RpcTransport
from common.router import Router
from common.tracing import untraced

logger = logging.getLogger("services")

# Bound reassembly for untrusted browser connections — prevents unbounded buffering.
DEFAULT_MAX_PAYLOAD_SIZE = 16 * 1024 * 1024  # 16 MB


class FastApiWsTransport(RpcTransport):
    def __init__(self, websocket: WebSocket):
        self._ws = websocket

    async def send_text(self, text: str) -> None:
        await self._ws.send_text(text)

    async def close(self) -> None:
        if (
            self._ws.client_state == WebSocketState.DISCONNECTED
            or self._ws.application_state == WebSocketState.DISCONNECTED
        ):
            return
        await self._ws.close()

    async def __aiter__(self) -> AsyncIterator[str]:
        try:
            while True:
                yield await self._ws.receive_text()
        except WebSocketDisconnect:
            return


class _TimeTrackingFastApiWsTransport(FastApiWsTransport):
    def __init__(self, websocket: WebSocket):
        super().__init__(websocket)
        self.last_message_at: float = time.monotonic()

    async def __aiter__(self) -> AsyncIterator[str]:
        async for msg in super().__aiter__():
            self.last_message_at = time.monotonic()
            yield msg


class AgentRelayConnection(ObservableRpcConnection):
    """Backend-facing RPC connection over a FastAPI WebSocket.

    Wraps FastApiWsTransport and applies the 16 MB payload cap suitable for
    connections from untrusted browser clients.
    """

    def __init__(
        self,
        websocket: WebSocket,
        router: Router,
        *,
        account_id: str,
        session_id: str | None = None,
        disconnect_error: str = "Connection closed",
        max_size: int | None = DEFAULT_MAX_PAYLOAD_SIZE,
        timeout_s: float | None = None,
    ):
        if timeout_s is not None:
            transport = _TimeTrackingFastApiWsTransport(websocket)
            self._tracking_transport: _TimeTrackingFastApiWsTransport | None = transport
        else:
            transport = FastApiWsTransport(websocket)
            self._tracking_transport = None
        super().__init__(
            transport,
            router,
            account_id=account_id,
            session_id=session_id,
            disconnect_error=disconnect_error,
            max_size=max_size,
        )
        self._timeout_s = timeout_s

    async def run(self) -> None:
        if self._timeout_s is None:
            await super().run()
            return
        watchdog = asyncio.create_task(self._stale_watchdog())
        try:
            await super().run()
        finally:
            watchdog.cancel()

    async def _on_envelope(self, envelope) -> None:
        # Keep-alive message types (instrumentation.RELAY_UNTRACED_TYPES) are handled with tracing suppressed.
        import instrumentation
        if envelope.req_type in instrumentation.RELAY_UNTRACED_TYPES:
            await _untraced_on_envelope(self, envelope)
        else:
            await super()._on_envelope(envelope)

    async def _stale_watchdog(self) -> None:
        timeout_s = self._timeout_s
        transport = self._tracking_transport
        interval = timeout_s / 3
        while True:
            await asyncio.sleep(interval)
            idle = time.monotonic() - transport.last_message_at
            if idle > timeout_s:
                logger.info(
                    "stale client disconnected account_id=%r session_id=%r idle=%.1fs",
                    self.account_id, self.session_id, idle,
                )
                await self.disconnect()
                return


@untraced(strict=True)
async def _untraced_on_envelope(conn: "AgentRelayConnection", envelope) -> None:
    await ObservableRpcConnection._on_envelope(conn, envelope)
