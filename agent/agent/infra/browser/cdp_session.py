import asyncio
import json
from typing import Awaitable, Callable

from agent.log import browser as logger

_RECONNECT_DELAY = 1.0
_CMD_TIMEOUT = 5.0

# Listeners receive CDP domain events (method, params) plus lifecycle events:
#   "__connected__"    — WS just opened; subscribers should re-enable their domains
#   "__disconnected__" — WS closed
EventListenerT = Callable[[str, dict], Awaitable[None]]


class CDPSession:
    """
    Single persistent CDP WebSocket connection shared by all consumers
    (CDPMonitor, CursorTracker, etc.) for one browser session.

    Subscribers receive every CDP domain event plus __connected__ /
    __disconnected__ lifecycle notifications.  send_cmd() is available to
    any subscriber without opening a second WebSocket.
    """

    def __init__(self, endpoint) -> None:
        # LocalCdp (port on 127.0.0.1) or JailCdp (inside the browser's jail): see browser/jailed.py
        self._endpoint = endpoint
        self._task: asyncio.Task | None = None
        self._ws = None
        self.ws_url: str | None = None  # the tab it is connected to; None when not connected
        self._cmd_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._listeners: list[EventListenerT] = []
        self._running = False

    # ── lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    # ── public API ────────────────────────────────────────────────────────────

    @property
    def connected(self) -> bool:
        return self._ws is not None

    def subscribe(self, listener: EventListenerT) -> None:
        if listener not in self._listeners:
            self._listeners.append(listener)

    def unsubscribe(self, listener: EventListenerT) -> None:
        try:
            self._listeners.remove(listener)
        except ValueError:
            pass

    async def send_cmd(self, method: str, params: dict | None = None, *, timeout: float = _CMD_TIMEOUT,
                       session_id: str | None = None) -> dict:
        """Send a CDP command (to an attached target: ``session_id``) and return its result dict.
        Raises if not connected."""
        if self._ws is None:
            raise RuntimeError("not connected")
        self._cmd_id += 1
        cid = self._cmd_id
        fut: asyncio.Future = asyncio.get_event_loop().create_future()
        self._pending[cid] = fut
        try:
            msg = {"id": cid, "method": method, "params": params or {}}
            if session_id:
                msg["sessionId"] = session_id
            await self._ws.send(json.dumps(msg))
            return await asyncio.wait_for(asyncio.shield(fut), timeout)
        finally:
            self._pending.pop(cid, None)

    # ── internals ─────────────────────────────────────────────────────────────

    def _dispatch(self, method: str, params: dict) -> None:
        for listener in list(self._listeners):
            asyncio.create_task(listener(method, params))

    async def _find_ws_url(self) -> str | None:
        try:
            for tab in await self._endpoint.http_json("GET", "/json/list", timeout=2.0) or []:
                if tab.get("type") == "page":
                    return tab.get("webSocketDebuggerUrl")
        except Exception:
            pass
        return None

    async def _run(self) -> None:
        while self._running:
            ws_url = await self._find_ws_url()
            if not ws_url:
                await asyncio.sleep(_RECONNECT_DELAY)
                continue
            try:
                async with self._endpoint.ws_connect(ws_url, max_size=4 * 1024 * 1024) as ws:
                    self._ws = ws
                    self.ws_url = ws_url
                    logger.debug("cdp: connected (%s)", ws_url)
                    # __connected__ tasks are scheduled now; they run once _read_loop
                    # suspends on its first 'async for' iteration, so send_cmd works.
                    self._dispatch("__connected__", {})
                    try:
                        await self._read_loop(ws)
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        logger.debug("cdp: session error: %s", exc)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("cdp: connect error: %s", exc)
            finally:
                self._ws = None
                self.ws_url = None
                self._dispatch("__disconnected__", {})
                # Fail, don't cancel: a cancelled future raises CancelledError in the caller, which
                # escapes `except Exception` and drops the RPC reply (the CLI then hangs 30 s).
                for fut in self._pending.values():
                    if not fut.done():
                        fut.set_exception(ConnectionError("CDP connection closed (tab replaced or browser restarted)"))
                self._pending.clear()
            if self._running:
                await asyncio.sleep(_RECONNECT_DELAY)

    async def _read_loop(self, ws) -> None:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except Exception:
                continue
            if "id" in msg:
                fut = self._pending.get(msg["id"])
                if fut and not fut.done():
                    err = msg.get("error")
                    if err:
                        fut.set_exception(RuntimeError(err.get("message", "CDP error")))
                    else:
                        fut.set_result(msg.get("result", {}))
            elif "method" in msg:
                self._dispatch(msg["method"], msg.get("params", {}))
