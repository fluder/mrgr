import asyncio
from typing import Awaitable, Callable

from agent.infra.browser.cdp_session import CDPSession

from agent.log import browser as logger

_POLL_INTERVAL = 0.1

_CURSOR_JS = (
    "(function(x,y){"
    "var e=document.elementFromPoint(x,y);"
    "if(!e)return'default';"
    "var n=e;"
    "while(n&&n.nodeType===1){"
    "var c=window.getComputedStyle(n).cursor;"
    "if(c&&c!=='auto')return c;"
    "n=n.parentElement;"
    "}"
    "return'default';"
    "})(%d,%d)"
)


class CursorTracker:
    """
    Polls the current CSS cursor by evaluating JS via a shared CDPSession.
    Does not open its own WebSocket connection.
    """

    def __init__(
        self,
        cdp_session: CDPSession,
        on_change: Callable[[str], Awaitable[None]],
    ) -> None:
        self._session = cdp_session
        self._on_change = on_change
        self._x: int = 0
        self._y: int = 0
        self._moved = False
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._poll())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def update_position(self, x: int, y: int) -> None:
        self._x = x
        self._y = y
        self._moved = True

    async def _poll(self) -> None:
        last_css = ""
        while True:
            if not self._moved or not self._session.connected:
                await asyncio.sleep(_POLL_INTERVAL)
                continue
            self._moved = False
            x, y = self._x, self._y
            try:
                resp = await self._session.send_cmd("Runtime.evaluate", {
                    "expression": _CURSOR_JS % (x, y),
                    "returnByValue": True,
                    "timeout": 2000,
                })
                if "exceptionDetails" not in resp:
                    val = resp.get("result", {}).get("value")
                    if val and val != last_css:
                        last_css = val
                        logger.debug("cursor: changed to %r (pos=%d,%d)", val, x, y)
                        await self._on_change(val)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.debug("cursor: evaluate error: %s", exc)
            await asyncio.sleep(_POLL_INTERVAL)
