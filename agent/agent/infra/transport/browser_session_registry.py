
from agent.infra.transport.browser_session import BrowserSession

from agent.log import rpc as logger


class BrowserSessionRegistry:
    def __init__(self, conn, session_factory) -> None:
        self._conn = conn
        self._session_factory = session_factory
        self._sessions: dict[str, BrowserSession] = {}

    def get(self, session_id: str) -> BrowserSession | None:
        return self._sessions.get(session_id)

    async def open(self, session_id: str) -> BrowserSession:
        old = self._sessions.get(session_id)
        if old is not None:
            logger.debug("browser_session_registry replacing existing session %s", session_id)
            await old.stop()
        session = BrowserSession(session_id, self._conn, self._session_factory)
        self._sessions[session_id] = session
        await session.start()
        return session

    def remove(self, session_id: str) -> BrowserSession | None:
        return self._sessions.pop(session_id, None)

    def __len__(self) -> int:
        return len(self._sessions)

    def __iter__(self):
        return iter(self._sessions.values())

    async def close_all(self) -> None:
        for session in self._sessions.values():
            await session.stop()
        self._sessions.clear()
