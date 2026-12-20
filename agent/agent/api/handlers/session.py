
from api_interface.schemas.old.session import OpenSessionSchema

from common.router import Router

from agent.infra.transport.browser_session import BrowserSession
from agent.infra.transport.browser_session_registry import BrowserSessionRegistry

router = Router()
from agent.log import rpc as logger
from common.tracing import traced


@router.register("open_session")
@traced(kind="session")
async def handle_open_session(req: OpenSessionSchema, browser_sessions: BrowserSessionRegistry) -> None:
    await browser_sessions.open(req.session_id)
    logger.info("BrowserSession opened: %s", req.session_id)


@router.register("session_snapshot")
@traced(kind="session")
async def handle_session_snapshot(req: dict, browser_session: BrowserSession) -> None:
    await browser_session.apply_snapshot(req or None)
    logger.info("BrowserSession snapshot applied: %s", browser_session.session_id)


@router.register("close_session")
async def handle_close_session(browser_session: BrowserSession, browser_sessions: BrowserSessionRegistry) -> None:
    browser_sessions.remove(browser_session.session_id)
    await browser_session.stop()
    logger.info("BrowserSession closed: %s", browser_session.session_id)
