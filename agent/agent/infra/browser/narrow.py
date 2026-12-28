"""Pages narrower than Chromium's smallest window: its window is never less than MIN_WINDOW_WIDTH wide,
so on a smaller display the page would be laid out wider than the display and cut at the right."""
import asyncio

from agent.infra.browser.cdp_session import CDPSession
from agent.log import browser as logger

MIN_WINDOW_WIDTH = 500


class NarrowPages(CDPSession):
    """Lays every page out ``width`` wide. A connection of its own to the browser (not to one tab): it
    is attached to each new tab and pop-up before that loads. The width holds as long as it is connected."""

    def __init__(self, endpoint, width: int) -> None:
        super().__init__(endpoint)
        self._width = width & ~1  # as wide as the video of the display
        self.ready = asyncio.Event()  # connected: pages opened from now on have the width
        self.subscribe(self._on_event)

    async def _find_ws_url(self) -> str | None:
        try:
            return (await self._endpoint.http_json("GET", "/json/version", timeout=2.0))["webSocketDebuggerUrl"]
        except Exception:
            return None

    async def _on_event(self, method: str, params: dict) -> None:
        try:
            if method == "__connected__":
                await self.send_cmd("Target.setAutoAttach", {
                    "autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True, "filter": [{"type": "page"}]})
                self.ready.set()
            elif method == "Target.attachedToTarget":
                sid = params["sessionId"]
                try:
                    await self.send_cmd("Emulation.setDeviceMetricsOverride", {
                        "width": self._width, "height": 0,  # 0 = the window's own
                        "deviceScaleFactor": 0, "mobile": False}, session_id=sid)
                finally:  # it waits for this, also when the width could not be set
                    await self.send_cmd("Runtime.runIfWaitingForDebugger", session_id=sid)
        except Exception as exc:
            logger.warning("browser: page width not set (%s): %s", method, exc)
