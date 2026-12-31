from __future__ import annotations

import asyncio
import json
import logging
import math
import time
import uuid
from typing import TYPE_CHECKING, Optional

from common import Observable
from pydantic import Field, PrivateAttr

import agent.settings as settings
from agent.infra.browser.session import DEFAULT_SIZE, BrowserSessionManager, browser_size
from agent.infra.logging import status_log
from agent.shared.exposure import ui_exposed, cli_exposed

if TYPE_CHECKING:
    from agent.app.session import Session

logger = logging.getLogger(__name__)

_manager: BrowserSessionManager | None = None


def _browser_manager() -> BrowserSessionManager:
    """One manager per process: it hands out X display numbers, so separate managers would collide."""
    global _manager
    if _manager is None:
        _manager = BrowserSessionManager(stream_timeout=settings.BROWSER_STREAM_TIMEOUT)
    _manager.start()
    return _manager

_SYNC_INTERVAL = 1.0
_SMALL_INTERVAL = 0.5  # one round of the small video's loop
_SMALL_SETTLE = 1.5  # it must have run this long before the page gets its address
_SMALL_RETRY = 3.0  # pause between two starts of a small video that ended by itself
_SMALL_WARN_INTERVAL = 60.0  # its failures: one warning in this time, the others are debug lines
_NETWORK_LOG_LIMIT = 500
_CONSOLE_LOG_LIMIT = 200
PAGE_LOAD_TIMEOUT = 10.0  # command line: open and navigate return after this at the latest


# Clipboard text; where the clipboard API is missing or refuses (non-secure pages),
# the selected text of the focused input/textarea or of the page.
_CLIPBOARD_JS = """(async () => {
  try { return await navigator.clipboard.readText(); } catch (e) {}
  const el = document.activeElement;
  if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA')) {
    try {
      if (el.selectionStart !== el.selectionEnd) return el.value.slice(el.selectionStart, el.selectionEnd);
    } catch (e) {}
  }
  return String(window.getSelection() || '');
})()"""


# Whether (x, y) is on a text field or on selected text; booleans only, never page text.
# Same editable rules as FocusTracker (focus.py); elementFromPoint through open shadow roots,
# selection by the client rects of the page selection, or the active input/textarea's box when it
# has a non-empty selection.
_HIT_TEST_JS = """(function(x,y){
  var NOTEXT=/^(checkbox|radio|button|submit|reset|file|image|range|color|hidden)$/i;
  function editable(el){
    while(el&&el.nodeType===1){
      if(el.isContentEditable)return true;
      if(el.tagName==='TEXTAREA')return !el.readOnly&&!el.disabled;
      if(el.tagName==='INPUT')return !NOTEXT.test(el.type)&&!el.readOnly&&!el.disabled;
      el=el.parentElement||(el.getRootNode&&el.getRootNode().host)||null;
    }
    return false;
  }
  function at(x,y){
    var el=document.elementFromPoint(x,y);
    while(el&&el.shadowRoot){
      var inner=el.shadowRoot.elementFromPoint(x,y);
      if(!inner||inner===el)break;
      el=inner;
    }
    return el;
  }
  function has(r){return x>=r.left&&x<=r.right&&y>=r.top&&y<=r.bottom;}
  var field=editable(at(x,y));
  var onsel=false;
  try{
    var s=window.getSelection();
    if(s&&!s.isCollapsed&&s.rangeCount>0){
      for(var i=0;i<s.rangeCount&&!onsel;i++){
        var rs=s.getRangeAt(i).getClientRects();
        for(var j=0;j<rs.length;j++){if(has(rs[j])){onsel=true;break;}}
      }
    }
  }catch(e){}
  if(!onsel){
    try{
      var a=document.activeElement;
      while(a&&a.shadowRoot&&a.shadowRoot.activeElement)a=a.shadowRoot.activeElement;
      if(a&&(a.tagName==='INPUT'||a.tagName==='TEXTAREA')&&typeof a.selectionStart==='number'
        &&a.selectionStart!==a.selectionEnd&&has(a.getBoundingClientRect()))onsel=true;
    }catch(e){}
  }
  return JSON.stringify({is_text_field:!!field,is_on_selected_text:!!onsel});
})(%d,%d)"""


class BrowserSession(Observable):
    id: str
    cwd: Optional[str]
    current_url: Optional[str]
    width: int
    height: int
    bitrate: int
    framerate: int
    refresh_rate: int = 60  # display refresh (Hz): what the page's requestAnimationFrame runs at
    is_alive: bool
    is_streaming: bool
    opened_while_loading: bool = False  # `mrgr browser open` returned before the page was loaded
    whep_url: Optional[str] = None
    small_whep_url: Optional[str] = None  # the small video (432 px, 5 fps); None while it doesn't run
    devtools_open: bool = False
    # Populated only when devtools_open; private buffers always accumulate below
    network_log: list[dict] = Field(default_factory=list)
    console_log: list[dict] = Field(default_factory=list)
    css_cursor: str = "default"
    # The focused element takes text (input, textarea, contenteditable): the phone shows its keyboard.
    focus_editable: bool = False
    # Text is selected in the page or the focused field (Copy makes sense).
    has_selection: bool = False
    name: Optional[str] = None
    # Whose localhost this browser sees (agent sessions run in jails, each with its own localhost).
    attached_session_id: Optional[str] = None
    attached_label: Optional[str] = None
    # Who opened it: None = the user (UI); else the team member / agent session (`mrgr browser open`).
    owner: Optional[str] = None
    owner_session_id: Optional[str] = None
    # UTC epoch seconds when its card appeared for that agent (set once), None without an agent owner.
    card_shown_at: Optional[float] = None

    _manager: object = PrivateAttr(default=None)
    _injector: object = PrivateAttr(default=None)
    # Keys and mouse buttons down per viewer (id of its Session): (injector method, keysym or button)
    _held: dict[int, set[tuple[str, int]]] = PrivateAttr(default_factory=dict)
    _touch: Optional[object] = PrivateAttr(default=None)  # the finger that is down: a new object per touch_start
    _ended: asyncio.Event = PrivateAttr(default_factory=asyncio.Event)
    _rtsp_base_url: str = PrivateAttr(default="")
    _whep_base_url: str = PrivateAttr(default="")
    _small_task: Optional[asyncio.Task] = PrivateAttr(default=None)
    _synced_network: int = PrivateAttr(default=0)
    _synced_console: int = PrivateAttr(default=0)
    _network_buffer: list = PrivateAttr(default_factory=list)
    _console_buffer: list = PrivateAttr(default_factory=list)
    _attached_jail: Optional[str] = PrivateAttr(default=None)  # explicit jail (login browser)

    def __init__(
        self,
        id: str,
        manager: "BrowserSessionManager",
        rtsp_base_url: str,
        whep_base_url: str,
        url: str,
        cwd: Optional[str] = None,
        name: Optional[str] = None,
        owner: Optional[str] = None,
        owner_session_id: Optional[str] = None,
        width: int = DEFAULT_SIZE[0],
        height: int = DEFAULT_SIZE[1],
    ):
        super().__init__(
            id=id,
            cwd=cwd,
            current_url=None,
            width=width,
            height=height,
            bitrate=2000,
            framerate=30,
            is_alive=True,
            is_streaming=False,
            css_cursor="default",
            name=name,
            owner=owner,
            owner_session_id=owner_session_id,
            card_shown_at=time.time() if owner_session_id else None,
        )
        status_log.track(self, "browser")
        self._manager = manager
        self._rtsp_base_url = rtsp_base_url
        self._whep_base_url = whep_base_url
        infra = manager.get(id)
        if infra is not None:
            if infra.jail is not None:
                # Input goes to the jail's host process: nothing outside the jail speaks X.
                self._injector = infra.jail
                infra.jail.resolve_target = self._localhost_target
            else:
                from agent.infra.browser.input import InputInjector
                self._injector = InputInjector(infra.display)
            infra.on_focus = self._on_focus
        self.create_task(self._run(url))

    @classmethod
    async def open(cls, url: str, session_id: Optional[str] = None, name: Optional[str] = None,
                   owner: Optional[str] = None, owner_session_id: Optional[str] = None,
                   width: Optional[int] = None, height: Optional[int] = None) -> "BrowserSession":
        """Start a streamed Chromium at `url`, in the default size unless one is given; the owner must
        `_close()` it."""
        session_id = session_id or str(uuid.uuid4())
        manager = _browser_manager()
        width, height = browser_size(width, height)
        await manager.create(session_id, width, height)
        return cls(
            id=session_id,
            manager=manager,
            rtsp_base_url=settings.MEDIAMTX_RTSP_URL,
            whep_base_url=settings.MEDIAMTX_WHEP_URL,
            url=url,
            name=name,
            owner=owner,
            owner_session_id=owner_session_id,
            width=width,
            height=height,
        )

    @ui_exposed
    async def attach_session(self, session_id: Optional[str], label: Optional[str] = None) -> Optional[str]:
        """Point this browser's localhost at an agent session; returns the session it was taken from."""
        previous = self.attached_session_id
        if previous == session_id and not self._attached_jail:
            return None
        self._attached_jail = None
        self.attached_session_id = session_id
        self.attached_label = label or (f"session {session_id[:8]}" if session_id else None)
        await self._after_switch()
        logger.info("browser %s: localhost attached to %s (was %s)", self.id, session_id, previous)
        return previous

    @ui_exposed
    async def attach_jail(self, jail_id: str, label: str) -> None:
        """Attach to a specific jail (the harness login terminal, whose CLI serves the OAuth callback)."""
        self._attached_jail = jail_id
        self.attached_session_id = None
        self.attached_label = label
        await self._after_switch()

    @ui_exposed
    @cli_exposed
    async def detach(self) -> None:
        await self.attach_session(None)

    @ui_exposed
    @cli_exposed
    def attachment(self) -> dict:
        return {"attached_session_id": self.attached_session_id, "label": self.attached_label}

    # ── CDP tunnel (`mrgr browser cdp`) ──────────────────────────────────────

    @ui_exposed
    @cli_exposed
    async def cdp_connect(self, port: int, token: str) -> None:
        """One connection of a `mrgr browser cdp` tunnel: joins 127.0.0.1:``port`` in the CALLING
        session's jail (the CLI's back-channel listener; the session comes from the CLI connection,
        never from the request) with Chromium's DevTools port, after writing ``token`` there so the
        CLI can pair it. Only the session that opened the browser may do this. The splice ends when
        either side closes, or with the browser."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        from agent.app.jails import jails
        from agent.infra.browser.jail_proxy import splice
        from agent.infra.engines import jail as jail_engines
        caller = _caller_session_id.get()
        if not caller or caller != self.owner_session_id:
            raise PermissionError(f"browser {self.id} isn't yours: `mrgr browser cdp` attaches only to a "
                                  "browser this session opened (`mrgr browser open`)")
        port = int(port)
        if not 0 < port < 65536 or not (isinstance(token, str) and len(token) == 32
                                        and all(c in "0123456789abcdef" for c in token)):
            raise ValueError("bad tunnel port or token")
        infra = self._manager.get(self.id)
        cdp = getattr(infra, "cdp", None)
        if cdp is None:
            raise RuntimeError(f"browser {self.id} isn't running")
        if jail_engines.enabled():
            entry = jails.for_session(caller)
            if entry is None or not entry.jail_id:
                raise ValueError("this session's agent isn't running (send it a prompt to start it)")
            back = await jail_engines.connect_port(entry.jail_id, port)
        else:  # unjailed: the CLI shares this host's localhost
            back = await (await jail_engines.get_engine()).connect_port("", port)
        bw = None
        try:
            br, bw = await asyncio.open_connection(sock=back)
            bw.write(token.encode() + b"\n")
            await bw.drain()
            ur, uw = await asyncio.open_connection(sock=await cdp.connect())
        except BaseException:
            bw.close() if bw is not None else back.close()
            raise
        self.create_task(splice(br, bw, ur, uw), name=f"cdp-tunnel-{self.id[:8]}")
        logger.info("browser %s: CDP tunnel connection for session %s", self.id, caller)

    @ui_exposed
    @cli_exposed
    async def navigate(self, url: str) -> bool:
        """Open `url` in a new tab. From the CLI: also wait for the page; False if it is still loading."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        deadline = time.monotonic() + PAGE_LOAD_TIMEOUT
        await self._manager.navigate(self.id, url)
        infra = self._manager.get(self.id)
        if infra:
            self.current_url = infra.current_url
        if not _caller_session_id.get():
            return True
        # Another address in current_url: a later navigation is still making its tab.
        if infra and infra.is_alive and infra.tab_id is None and (infra.current_url or "").endswith(url):
            raise RuntimeError("the page could not be opened")
        return await self.wait_loaded(url, deadline)

    async def wait_loaded(self, url: str, deadline: float) -> bool:
        """Wait until CDP is connected to the tab of the last navigation and its document is parsed, so
        that the next command works on it. False at `deadline` (time.monotonic()); the browser stays open."""
        while (left := deadline - time.monotonic()) > 0:
            infra = self._manager.get(self.id)
            # A restart (new size) holds the change lock: Chromium is down only for a moment.
            if infra is None or not (infra.is_alive or infra.change_lock.locked()):
                raise RuntimeError("the browser was closed while it was loading")
            cdp = infra.cdp_session
            if cdp is not None and cdp.ws_url and cdp.ws_url.rsplit("/", 1)[-1] == infra.tab_id:
                if url.startswith("about:blank"):
                    return True
                try:
                    resp = await cdp.send_cmd("Runtime.evaluate", {
                        "expression": "[location.href, document.readyState]", "returnByValue": True}, timeout=left)
                    href, state = resp["result"]["value"]
                    if href != "about:blank" and state in ("interactive", "complete"):
                        return True
                except Exception as e:  # noqa: BLE001
                    logger.debug("browser %s: page not ready yet: %s", self.id, e)
            await asyncio.sleep(max(0.0, min(0.1, deadline - time.monotonic())))
        return False

    @ui_exposed
    def resize(self, width: int, height: int) -> None:
        width, height = browser_size(width, height)
        self.width = width
        self.height = height
        self.create_task(self._manager.resize(self.id, width, height))

    @ui_exposed
    def set_quality(self, bitrate: int, framerate: int) -> None:
        self.bitrate = bitrate
        self.framerate = framerate
        self.create_task(self._manager.set_quality(self.id, bitrate, framerate))

    @ui_exposed
    @cli_exposed
    async def set_refresh_rate(self, rate: int) -> int:
        """Run the page at ``rate`` frames per second (60 or 120): the display's refresh rate,
        kept across resizes. A new rate restarts the browser and reloads the page (like a
        resize); the same rate again does nothing. Separate from the stream's framerate."""
        rate = int(rate)
        await self._manager.set_refresh(self.id, rate)
        self.refresh_rate = rate
        return rate

    @ui_exposed
    async def start_streaming(self) -> None:
        if not self.is_streaming:
            await self._do_start_streaming()

    @ui_exposed
    def prolong_stream(self) -> None:
        """Viewer keepalive: call while the stream is watched (more often than BROWSER_STREAM_TIMEOUT).
        A stopped stream is restarted by _sync_loop (one starter, so no second ffmpeg)."""
        self._manager.prolong_stream(self.id)

    @ui_exposed
    def prolong_small_stream(self) -> None:
        """Viewer keepalive of the small video: starts it, and keeps the one ffmpeg of all its viewers
        running; it stops BROWSER_SMALL_STREAM_TIMEOUT after the last call."""
        infra = self._manager.get(self.id)
        if infra is None or infra.x is None:
            return
        infra.x.small_prolonged_at = time.monotonic()
        if self.is_alive and (self._small_task is None or self._small_task.done()):
            self._small_task = self.create_task(self._small_loop())

    @ui_exposed
    async def stop_streaming(self) -> None:
        await self._manager.stop_stream(self.id)
        self.is_streaming = False
        self.whep_url = None

    @ui_exposed
    @cli_exposed
    def mouse_move(self, x: int, y: int) -> None:
        if self._injector is not None:
            self._injector.mouse_move(x, y)
        infra = self._manager.get(self.id)
        if infra is not None and infra.cursor_tracker is not None:
            infra.cursor_tracker.update_position(x, y)

    @ui_exposed
    @cli_exposed
    def mouse_button(self, button: int, pressed: bool, session: Session = None) -> None:
        if self._injector is not None:
            self._track_held(session, ("mouse_button", button), pressed)
            self._injector.mouse_button(button, pressed)

    @ui_exposed
    @cli_exposed
    def scroll(self, dy: float, dx: float = 0) -> None:
        if self._injector is not None:
            self._injector.scroll(dy, dx)

    @ui_exposed
    @cli_exposed
    def key(self, keysym: int, pressed: bool, session: Session = None) -> None:
        if self._injector is not None:
            self._track_held(session, ("key", keysym), pressed)
            self._injector.key(keysym, pressed)

    @ui_exposed
    @cli_exposed
    def key_tap(self, keysym: int) -> None:
        """Type a key once; for keyboards that don't tell when a key is released."""
        if self._injector is not None:
            self._injector.key_tap(keysym)

    @ui_exposed
    @cli_exposed
    async def insert_text(self, text: str) -> None:
        """Type `text` into the focused field in one go (paste from the client's clipboard)."""
        infra = self._manager.get(self.id)
        if infra is None or infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        await infra.cdp_session.send_cmd("Input.insertText", {"text": text})

    @ui_exposed
    @cli_exposed
    async def get_clipboard(self) -> str:
        """Text on the browser's clipboard (send Ctrl+C first to copy the selection).

        Pages without the clipboard API (non-secure pages) get the selected text instead.
        """
        infra = self._manager.get(self.id)
        if infra is None or infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        cdp = infra.cdp_session
        await cdp.send_cmd("Browser.grantPermissions", {"permissions": ["clipboardReadWrite"]})
        resp = await cdp.send_cmd("Runtime.evaluate", {
            "expression": _CLIPBOARD_JS,
            "awaitPromise": True,
            "returnByValue": True,
            "userGesture": True,
        })
        if "exceptionDetails" in resp:
            d = resp["exceptionDetails"]
            raise RuntimeError(d.get("exception", {}).get("description") or d.get("text") or "clipboard read failed")
        return resp.get("result", {}).get("value") or ""

    @ui_exposed
    @cli_exposed
    async def screenshot(self) -> str:
        """PNG of the current page, base64-encoded."""
        infra = self._manager.get(self.id)
        if infra is None or infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        result = await infra.cdp_session.send_cmd("Page.captureScreenshot", {"format": "png"})
        return result.get("data", "")

    @ui_exposed
    @cli_exposed
    async def downloads(self) -> list[dict]:
        """Files this browser downloaded: [{name, size, complete}], newest first."""
        _, files = self._files()
        return await asyncio.to_thread(files.downloads)

    @ui_exposed
    @cli_exposed
    async def download(self, url: str) -> dict:
        """Download `url` in this browser (into its downloads folder): {name, size}."""
        infra, files = self._files()
        if infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        return await files.download(url)

    @ui_exposed
    @cli_exposed
    async def upload_files(self, selector: str, names: list[str]) -> list[str]:
        """Set downloaded files (by name) on the <input type=file> matching `selector`."""
        infra, files = self._files()
        if infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        return await files.upload(selector, list(names or []))

    @ui_exposed
    @cli_exposed
    async def drop_files(self, selector: str, names: list[str]) -> list[str]:
        """Drag-and-drop downloaded files (by name) onto the element matching `selector`."""
        infra, files = self._files()
        if infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        return await files.drop(selector, list(names or []))

    @ui_exposed
    @cli_exposed
    async def wheel(self, x: int, y: int, dx: float, dy: float, steps: int, duration_ms: float) -> int:
        """Scroll like a user: `steps` wheel events at (x, y) sharing dx/dy, spread evenly over
        `duration_ms`. CDP mouseWheel events (the X11 wheel only has fixed-size notches).
        Returns the number of events sent."""
        infra = self._manager.get(self.id)
        if infra is None or infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        steps = max(1, int(steps))
        interval = max(0.0, float(duration_ms)) / 1000 / max(1, steps - 1)
        loop = asyncio.get_running_loop()
        start = loop.time()
        for i in range(steps):
            delay = start + i * interval - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            await infra.cdp_session.send_cmd("Input.dispatchMouseEvent", {
                "type": "mouseWheel", "x": int(x), "y": int(y),
                "deltaX": float(dx) / steps, "deltaY": float(dy) / steps,
            })
        return steps

    @ui_exposed
    @cli_exposed
    async def touchpad(self, x: int, y: int, dx: float, dy: float, speed: int) -> None:
        """Scroll like two fingers on a touchpad: one gesture at (x, y) of `speed` px/s, returns when
        it is over. The browser can't stop a started gesture, so the caller keeps it short."""
        infra = self._manager.get(self.id)
        if infra is None or infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        # The gesture's distances are the fingers' way: the opposite of the page's.
        await infra.cdp_session.send_cmd("Input.synthesizeScrollGesture", {
            "x": int(x), "y": int(y), "xDistance": -float(dx), "yDistance": -float(dy),
            "speed": int(speed), "gestureSourceType": "mouse",
        }, timeout=math.hypot(dx, dy) / speed + 10)

    @ui_exposed
    async def touch_start(self, x: int, y: int, session: Session = None) -> None:
        """Finger down at (x, y), the same coordinates as mouse_move: one finger, a real CDP touch
        (touch emulation stays off). A start while a touch is still held cancels the old one first."""
        if self._touch is not None:
            self._cancel_touch()
        # Noted before the first await: an end or cancel can come while the start is on its way.
        touch = self._touch = object()
        self._track_held(session, ("touch", 1), True)
        try:
            await self._send_touch("touchStart", x, y)
        except Exception:
            if self._touch is touch:  # else already let go, or a newer touch is down
                self._cancel_touch()  # after a timeout the page may have got the start
            raise

    @ui_exposed
    async def touch_move(self, x: int, y: int) -> None:
        """Move the held finger to (x, y); ignored when no touch is down."""
        if self._touch is not None:
            await self._send_touch("touchMove", x, y)

    @ui_exposed
    async def touch_end(self) -> None:
        """Lift the finger (a tap/click when it did not move); ignored when no touch is down."""
        if self._touch is None:
            return
        self._touch = None
        self._track_held(None, ("touch", 1), False)
        await self._send_touch("touchEnd")

    @ui_exposed
    async def touch_cancel(self) -> None:
        """Cancel the held touch: the page gets touchcancel/pointercancel and no click; ignored when
        no touch is down."""
        if self._touch is None:
            return
        self._touch = None
        self._track_held(None, ("touch", 1), False)
        await self._send_touch("touchCancel")

    @ui_exposed
    async def hit_test(self, x: int, y: int) -> dict:
        """Whether (x, y) is on a text field, and whether it is on selected text:
        {"is_text_field": bool, "is_on_selected_text": bool}; never returns page text."""
        infra = self._manager.get(self.id)
        if infra is None or infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        resp = await infra.cdp_session.send_cmd("Runtime.evaluate", {
            "expression": _HIT_TEST_JS % (int(x), int(y)), "returnByValue": True})
        try:
            data = json.loads(resp["result"]["value"])
        except Exception as e:
            raise RuntimeError("hit test failed") from e
        return {"is_text_field": bool(data.get("is_text_field")),
                "is_on_selected_text": bool(data.get("is_on_selected_text"))}

    async def _send_touch(self, type: str, x: int = 0, y: int = 0) -> None:
        point = [] if type in ("touchEnd", "touchCancel") else [{
            "x": int(x), "y": int(y), "id": 1, "radiusX": 5, "radiusY": 5, "force": 1}]
        infra = self._manager.get(self.id)
        if infra is None or infra.cdp_session is None or not infra.cdp_session.connected:
            raise RuntimeError("browser is not connected")
        await infra.cdp_session.send_cmd("Input.dispatchTouchEvent", {"type": type, "touchPoints": point})

    @ui_exposed
    @cli_exposed
    def get_console_log(self) -> list[dict]:
        """Buffered console log, whether or not devtools are open."""
        infra = self._manager.get(self.id)
        if infra is not None:
            self._sync_logs(infra)
        return list(self._console_buffer)

    @ui_exposed
    @cli_exposed
    def get_network_log(self) -> list[dict]:
        """Buffered network log, whether or not devtools are open."""
        infra = self._manager.get(self.id)
        if infra is not None:
            self._sync_logs(infra)
        return list(self._network_buffer)

    @ui_exposed
    def toggle_devtools(self) -> None:
        if self.devtools_open:
            self.devtools_open = False
            self.console_log = []
            self.network_log = []
        else:
            self.devtools_open = True
            self.console_log = list(self._console_buffer)
            self.network_log = list(self._network_buffer)

    @ui_exposed
    @cli_exposed
    async def execute_js(self, expression: str) -> dict:
        infra = self._manager.get(self.id)
        if infra is None or infra.cdp_monitor is None:
            return {"result": None, "error": "no CDP connection"}
        infra.console_log.append({"type": "console_entry", "level": "log",
                                   "text": f"> {expression}", "timestamp": time.time()})
        infra.console_log_total += 1
        if len(infra.console_log) > infra.console_log_limit:
            trim = len(infra.console_log) - infra.console_log_limit
            infra.console_log = infra.console_log[trim:]
        result = await infra.cdp_monitor.execute_js(expression)
        level = "error" if result.get("error") else "log"
        text = result.get("error") or str(result.get("result") or "undefined")
        infra.console_log.append({"type": "console_entry", "level": level,
                                   "text": f"< {text}", "timestamp": time.time()})
        infra.console_log_total += 1
        if len(infra.console_log) > infra.console_log_limit:
            trim = len(infra.console_log) - infra.console_log_limit
            infra.console_log = infra.console_log[trim:]
        return result

    @ui_exposed
    @cli_exposed
    def clear_console(self) -> None:
        self.console_log = []
        self._console_buffer = []
        infra = self._manager.get(self.id)
        if infra is not None:
            infra.console_log = []
            infra.console_log_total = 0
        self._synced_console = 0

    @ui_exposed
    @cli_exposed
    def clear_network_log(self) -> None:
        self.network_log = []
        self._network_buffer = []
        infra = self._manager.get(self.id)
        if infra is not None:
            infra.network_log = []
            infra.network_log_total = 0
        self._synced_network = 0

    # ── localhost attachment ─────────────────────────────────────────────────

    def _localhost_target(self) -> tuple[Optional[str], str]:
        from agent.app.jails import jails
        if self._attached_jail:
            return self._attached_jail, self.attached_label or "the attached jail"
        if self.attached_session_id:
            entry = jails.for_session(self.attached_session_id)
            return (entry.jail_id if entry else None), self.attached_label or "the attached session"
        return None, ""

    async def _after_switch(self) -> None:
        infra = self._manager.get(self.id)
        if infra is None or infra.jail is None:
            return
        infra.jail.close_tunnels()  # e.g. HMR websockets to the old session
        cdp = infra.cdp_session
        if cdp is not None and cdp.connected:
            # Sessions serve the same localhost URLs, so cached responses of the old one would show up
            # (http.server and many dev servers send no Cache-Control). Cookies and storage are kept.
            try:
                await cdp.send_cmd("Network.clearBrowserCache")
            except Exception as e:  # noqa: BLE001
                logger.debug("browser %s: cache clear after switch failed: %s", self.id, e)
        from agent.infra.browser.jail_proxy import is_loopback
        from urllib.parse import urlsplit
        url = infra.current_url or ""
        if not (url and is_loopback(urlsplit(url).hostname or "")):
            return
        # Reload localhost tabs against the new session, in the same tab: navigate() opens a new one,
        # which breaks the CDP connection the caller's next command uses.
        if cdp is not None and cdp.connected:
            try:
                await cdp.send_cmd("Page.reload", {"ignoreCache": True})
                return
            except Exception as e:  # noqa: BLE001
                logger.debug("browser %s: reload after switch failed: %s", self.id, e)
        await self._manager.navigate(self.id, url)

    async def _close(self) -> None:
        # Private: owners keep their session lists in sync, so the client must close through them.
        await self.cancel_tasks()
        await self._manager.destroy(self.id)

    def _track_held(self, session: Session | None, press: tuple[str, int], pressed: bool) -> None:
        """Note what a viewer holds down, to let it go when its session ends. A call without a session
        (`mrgr browser`: a connection per call) is not noted."""
        if not pressed:
            for held in self._held.values():
                held.discard(press)
        elif session is not None:
            viewer = id(session)
            if viewer not in self._held:
                self._held[viewer] = set()
                # Cancelled with the viewer's session; ends by itself with the browser.
                session.create_task(self._ended.wait()).add_done_callback(lambda _: self._release_held(viewer))
            self._held[viewer].add(press)

    def _release_held(self, viewer: int) -> None:
        for method, code in self._held.pop(viewer):
            if not any((method, code) in held for held in self._held.values()):
                if method == "touch":
                    if self._touch is not None:
                        self._cancel_touch()
                else:
                    getattr(self._injector, method)(code, False)

    def _cancel_touch(self) -> None:
        """Let the held touch go without waiting. Started eagerly: the cancel is written before this
        returns, so a touch_start that follows stays behind it."""
        self._touch = None
        self._track_held(None, ("touch", 1), False)
        asyncio.Task(self._release_touch(), loop=asyncio.get_running_loop(), eager_start=True)

    async def _release_touch(self) -> None:
        try:
            await self._send_touch("touchCancel")
        except Exception as e:  # noqa: BLE001 - the browser may already be gone
            logger.debug("browser %s: held touch release failed: %s", self.id, e)

    async def _run(self, url: str) -> None:
        try:
            await self._manager.navigate(self.id, url)
            infra = self._manager.get(self.id)
            if infra:
                self.current_url = infra.current_url
            await self._do_start_streaming()
            await self._sync_loop()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("browser: session %s run task failed", self.id)
        finally:
            self.is_alive = False
            self.is_streaming = False
            self.whep_url = None
            if self._small_task is not None:
                self._small_task.cancel()
            self._ended.set()
            if self._injector is not None:
                self._injector.close()

    async def _do_start_streaming(self) -> None:
        rtsp_url = f"{self._rtsp_base_url}/{self.id}"
        await self._manager.start_stream(self.id, rtsp_url)
        infra = self._manager.get(self.id)
        if infra:
            self._sync_stream(infra)

    def _sync_stream(self, infra) -> None:
        """The stream's state and address follow what really runs: also after a restart (size, quality,
        refresh rate), which stops and starts the stream without this session."""
        self.is_streaming = infra.is_streaming
        self.whep_url = f"{self._whep_base_url}/{self.id}/whep" if infra.is_streaming and self._whep_base_url else None

    async def _sync_loop(self) -> None:
        while True:
            await asyncio.sleep(_SYNC_INTERVAL)
            infra = self._manager.get(self.id)
            if infra is None:
                break
            self.is_alive = infra.is_alive
            if infra.current_url and infra.current_url != self.current_url:
                self.current_url = infra.current_url
            # Restart only a stream that died while watched; one stopped for lack of viewers
            # (watchdog / stop_streaming reset last_prolonged_at) waits for prolong_stream().
            if infra.is_alive and not infra.is_streaming and infra.last_prolonged_at > 0:
                await self._do_start_streaming()
                continue
            self._sync_stream(infra)
            self.css_cursor = infra.css_cursor
            self._sync_logs(infra)

    def _sync_logs(self, infra) -> None:
        """Copy new console and network entries from the browser session into the buffers."""
        # Network: always buffer privately, expose publicly only when devtools open
        total_net = infra.network_log_total
        if total_net > self._synced_network:
            dropped = total_net - len(infra.network_log)
            new_entries = list(infra.network_log[max(0, self._synced_network - dropped):])
            self._synced_network = total_net
            self._network_buffer.extend(new_entries)
            if len(self._network_buffer) > _NETWORK_LOG_LIMIT:
                self._network_buffer = self._network_buffer[-_NETWORK_LOG_LIMIT:]
            if self.devtools_open:
                self.network_log.extend(new_entries)
                if len(self.network_log) > _NETWORK_LOG_LIMIT:
                    self.network_log = self.network_log[-_NETWORK_LOG_LIMIT:]

        # Console: always buffer privately, expose publicly only when devtools open
        total_con = infra.console_log_total
        if total_con > self._synced_console:
            dropped = total_con - len(infra.console_log)
            new_entries = list(infra.console_log[max(0, self._synced_console - dropped):])
            self._synced_console = total_con
            self._console_buffer.extend(new_entries)
            if len(self._console_buffer) > _CONSOLE_LOG_LIMIT:
                self._console_buffer = self._console_buffer[-_CONSOLE_LOG_LIMIT:]
            if self.devtools_open:
                self.console_log.extend(new_entries)
                if len(self.console_log) > _CONSOLE_LOG_LIMIT:
                    self.console_log = self.console_log[-_CONSOLE_LOG_LIMIT:]

    async def _small_loop(self) -> None:
        """The small video while it is watched, apart from the full one: only this loop starts and
        stops it (one starter, so one ffmpeg), and it ends when nobody asked for it any more."""
        infra = self._manager.get(self.id)
        if infra is None or infra.x is None:
            return
        x = infra.x
        next_start = warned_at = 0.0

        def wanted() -> bool:
            # A local ffmpeg outlives its display (a jail's host ends both).
            display = x.xvfb_proc is None or x.xvfb_proc.returncode is None
            return (display and self._manager.get(self.id) is infra
                    and time.monotonic() - x.small_prolonged_at < settings.BROWSER_SMALL_STREAM_TIMEOUT)

        def failed(why: object) -> None:
            nonlocal warned_at
            now = time.monotonic()
            quiet = warned_at and now - warned_at < _SMALL_WARN_INTERVAL
            if not quiet:
                warned_at = now
            logger.log(logging.DEBUG if quiet else logging.WARNING,
                       "browser: small stream of %s failed, trying again: %s", self.id, why)

        try:
            while True:
                if not wanted():
                    await x.stop_small_stream()
                    self._set_small_whep_url(None)
                    if not wanted():  # no call came while it stopped
                        return
                try:
                    now = time.monotonic()
                    # A smaller display ends the old ffmpeg by itself: that is no failure either.
                    resized = x.small_proc is not None and x.small_size != (x.width, x.height)
                    if resized or (not x.is_small_streaming and infra.is_alive and now >= next_start):
                        if x.small_proc is not None and not resized:
                            failed(getattr(x.small_proc, "error", "") or x.small_error
                                   or f"exit code {x.small_proc.returncode}")
                        next_start = now + _SMALL_RETRY
                        await x.start_small_stream(f"{self._rtsp_base_url}/{self.id}/small")
                    # One that can't publish exits soon: the address waits for that.
                    up = x.is_small_streaming and time.monotonic() - x.small_started_at >= _SMALL_SETTLE
                    self._set_small_whep_url(f"{self._whep_base_url}/{self.id}/small/whep"
                                             if up and self._whep_base_url else None)
                except Exception as e:  # noqa: BLE001
                    self._set_small_whep_url(None)
                    failed(repr(e))
                await asyncio.sleep(_SMALL_INTERVAL)
        finally:
            self._set_small_whep_url(None)
            await x.stop_small_stream()

    def _set_small_whep_url(self, url: Optional[str]) -> None:
        if self.small_whep_url != url:
            self.small_whep_url = url

    def _on_focus(self, editable: bool, selection: bool) -> None:
        if self.focus_editable != editable:
            self.focus_editable = editable
        if self.has_selection != selection:
            self.has_selection = selection

    def _files(self):
        infra = self._manager.get(self.id)
        if infra is None or infra.files is None:
            raise RuntimeError("browser is not running")
        return infra, infra.files
