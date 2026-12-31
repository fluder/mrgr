import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, WebSocket

from api.agent_client_handlers import router as agent_client_handler_router
from api.agent_handlers import router as agent_handler_router
from api.deps import (
    account_projects_service_dep,
    account_required_dep,
)
from app.entities import Account
from app.services import AccountsService, ProjectsService
from common.router import Router
from common.tracing import traced
from deps import accounts_service_dep
from api_interface.schemas.old.session import OpenSessionSchema
from infra.agent_relay_connection import AgentRelayConnection
from infra.connection_manager import ws_connection_manager

router = APIRouter()
logger = logging.getLogger("services")


@router.websocket("/ws/agent/")
async def agent_ws_endpoint(
    websocket: WebSocket,
    account: Account = Depends(account_required_dep),
    accounts: AccountsService = Depends(accounts_service_dep),
):
    await websocket.accept()
    logger.info("agent_ws_endpoint: agent connected account_id=%s", account.id)
    conn_router = Router()
    conn_router.include(agent_handler_router)
    conn = AgentRelayConnection(websocket, conn_router, account_id=account.id, disconnect_error="Agent disconnected")
    await ws_connection_manager.register_agent(account.id, conn)
    try:
        await _mark_agent_connected(accounts, account)
        await conn.run()
    finally:
        await ws_connection_manager.unregister_agent(account.id, conn)


@router.websocket("/ws/agent/client/")
async def agent_client_ws_endpoint(
    websocket: WebSocket,
    account: Account = Depends(account_required_dep),
    projects: ProjectsService = Depends(account_projects_service_dep),
):
    await websocket.accept()
    conn_router = Router()
    conn_router.include(agent_client_handler_router)
    conn_router.add_service(projects)
    # 120 s > browser background-timer throttle (~60 s) so hidden tabs aren't evicted.
    conn = AgentRelayConnection(websocket, conn_router, account_id=account.id, session_id=str(uuid.uuid4()), timeout_s=120)
    if not await _open_client_session(websocket, account, conn):
        return
    try:
        await conn.run()
    finally:
        await ws_connection_manager.unregister_client(conn.session_id)
        try:
            from notifications_runtime import notifications_service
            await notifications_service.tab_gone(account.id, conn.session_id)
        except Exception:
            logger.exception("presence 'gone' publish failed")
        agent_conn = ws_connection_manager.get_agent(account.id)
        if agent_conn is not None:
            await agent_conn.request({"type": "close_session"}, session_id=conn.session_id)


async def _mark_agent_connected(accounts: AccountsService, account: Account) -> None:
    """Remember that the account had an agent; a failure is only logged, the next connect tries again."""
    try:
        await asyncio.wait_for(accounts.mark_agent_connected(account), timeout=5)
    except Exception:
        logger.exception("agent_ws_endpoint: storing agent_ever_connected failed account_id=%s", account.id)


@traced(kind="ws", args=False)
async def _open_client_session(websocket: WebSocket, account: Account, conn: AgentRelayConnection) -> bool:
    """Register the client and open its session on the agent; False if no agent is connected."""
    agent_conn = ws_connection_manager.get_agent(account.id)
    if agent_conn is None:  # normal for a new account, not an error
        reason = "Agent not connected" if account.agent_ever_connected else "Agent never connected"
        await websocket.close(code=1013, reason=reason)
        return False
    # No await since the look above, so the agent is still there.
    ws_connection_manager.register_client(conn.session_id, account.id, conn)
    # Open the session on the agent; the frontend will send a session_snapshot
    # message through the relay which the agent handles to reconcile state and
    # launch producers — no snapshot extraction needed here.
    await agent_conn.request(OpenSessionSchema(session_id=conn.session_id))
    return True
