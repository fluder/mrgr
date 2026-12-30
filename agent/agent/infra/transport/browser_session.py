from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from pydantic import BaseModel
from common.tracing import traced

if TYPE_CHECKING:
    from agent.infra.transport.server_connection import ServerConnection

logger = logging.getLogger(__name__)


class BrowserSession:
    def __init__(self, session_id: str, conn: ServerConnection, session_factory):
        self.session_id = session_id
        self.conn = conn
        self.session = session_factory.create()
        self._tasks: list[asyncio.Task] = []
        self._producer_ready = asyncio.Event()

    async def start(self) -> None:
        # Producers are launched after apply_snapshot() is called via the
        # session_snapshot RPC, ensuring reconcile completes before the initial
        # state dump in session_producer.
        logger.debug("browser_session start session_id=%s waiting for snapshot", self.session_id)

    @traced
    async def apply_snapshot(self, state: dict | None) -> None:
        if state:
            logger.debug("browser_session apply_snapshot session_id=%s reconciling", self.session_id)
            try:
                await self.session.model_reconcile(state)
            except Exception:
                logger.warning("browser_session reconcile failed session_id=%s", self.session_id, exc_info=True)
            logger.debug("browser_session apply_snapshot session_id=%s reconcile done", self.session_id)
        else:
            logger.debug("browser_session apply_snapshot session_id=%s fresh", self.session_id)
        self._launch_producers()

    async def send_change_event(self, payload: dict | BaseModel) -> None:
        await self.conn.send_change_event(payload, session_id=self.session_id)

    async def flush_pending_changes(self) -> None:
        from agent.api.producers.session import to_change_event
        from api_interface.schemas.session import SessionChangeBatchEventSchema
        await self._producer_ready.wait()
        ops = self.session.drain_stream_ops()
        if ops:
            from agent.app.team.tasks import project_lazy_ops
            ops = project_lazy_ops(self.session, ops)
            await self.send_change_event(SessionChangeBatchEventSchema(ops=[to_change_event(op) for op in ops]))

    async def stop(self) -> None:
        logger.debug("browser_session stop session_id=%s", self.session_id)
        self._producer_ready.set()  # unblock any flush_pending_changes() waiting on a producer that never started
        for task in self._tasks:
            task.cancel()
        await self.session.close()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    def _launch_producers(self) -> None:
        for fn in self.conn._router.producers:
            self._tasks.append(self.conn._router.dispatch_task(fn, {BrowserSession: self}))
