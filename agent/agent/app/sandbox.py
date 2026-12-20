import logging
import uuid
from typing import Any

from pydantic import Field, PrivateAttr

from agent.shared.interfaces.sandbox import ISandbox
from agent.shared.interfaces.sandbox_engine import ISandboxEngine

from common import Observable
from .sandbox_session import SandboxSession
from agent.infra.logging import status_log
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)


class Sandbox(Observable, ISandbox):
    cwd: str | None = None
    sessions: dict[str, SandboxSession] = Field(default_factory=dict)

    _engine: ISandboxEngine = PrivateAttr()
    _kind: str = PrivateAttr(default="other")

    def __init__(self, *, engine: ISandboxEngine, kind: str = "other", **data):
        """kind: what this sandbox is for (root / vault / container / storage); its sessions are
        counted under that name in the status line."""
        super().__init__(cwd=engine.cwd, **data)
        self._engine = engine
        self._kind = kind

    @ui_exposed
    def create_session(self, session_id: str | None = None) -> SandboxSession:
        session_id = session_id or str(uuid.uuid4())
        session = SandboxSession(id=session_id, engine=self._engine)
        status_log.track(session, f"sandbox_session.{self._kind}")
        self.sessions = {**self.sessions, session_id: session}
        logger.debug("sandbox_session create id=%s total=%d", session_id, len(self.sessions))
        return session

    @ui_exposed
    async def reconcile(self, data: dict[str, Any]) -> None:
        for session_id, session_data in (data.get("sessions") or {}).items():
            dirs = list((session_data.get("directories") or {}).keys())
            files = list((session_data.get("files") or {}).keys())
            try:
                logger.debug("reconcile sandbox_session create id=%s dirs=%s files=%s", session_id, dirs, files)
                session = self.create_session(session_id)
                if dirs:
                    await session.watch_directories(dirs)
                if files:
                    await session.watch_files(files)
                logger.debug("reconcile sandbox_session ready id=%s", session_id)
            except Exception:
                logger.warning(
                    "Failed to reconcile sandbox session %s (dirs=%s files=%s)",
                    session_id, dirs, files, exc_info=True,
                )

    @ui_exposed
    async def destroy_session(self, session_id: str) -> None:
        session = self.sessions.get(session_id)
        if session is None:
            logger.debug("sandbox_session destroy id=%s not_found", session_id)
            return
        self.sessions = {k: v for k, v in self.sessions.items() if k != session_id}
        # Stop its watches here rather than relying on detach propagation to do it.
        await session.close()
        logger.debug("sandbox_session destroy id=%s total=%d", session_id, len(self.sessions))
