"""Android emulators: one per agent session, streamed like a browser.

AndroidSession is what the Deploy > Android tab and `mrgr android ...` see: the browser's stream +
input surface (same X display + ffmpeg -> mediamtx pipeline, agent.infra.xsession) plus the boot
state and the Android buttons. The emulator itself (SDK install, AVD, process, adb) is
agent.infra.android.emulator.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import uuid
from typing import Optional

from common import Observable
from pydantic import PrivateAttr

import agent.settings as settings
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

_SYNC_INTERVAL = 1.0

# state: starting (display up, SDK check/install) -> booting (emulator runs, Android boots)
#        -> ready; stopped (closed / exited) or failed (status_message says why).
STATES = ("starting", "booting", "ready", "stopped", "failed")
# step (while starting/booting; kept on failed = where it failed; None when ready/stopped):
#   display -> download -> unpack (first use, per package: step_target emulator | platform-tools |
#   system-image) -> launch -> boot -> settle. During download: download_done bytes so far and
#   download_total (None while unknown); both None outside a download.


class AndroidSession(Observable):
    id: str
    name: Optional[str] = None
    agent_session_id: Optional[str] = None  # who started it (None: the user, from the UI)
    attached_label: Optional[str] = None
    state: str = "starting"
    status_message: Optional[str] = None
    step: Optional[str] = None
    step_target: Optional[str] = None
    download_done: Optional[int] = None
    download_total: Optional[int] = None
    width: int = 720
    height: int = 1280
    bitrate: int = 2000
    framerate: int = 30
    is_alive: bool = True
    is_streaming: bool = False
    whep_url: Optional[str] = None

    _emu: object = PrivateAttr(default=None)  # agent.infra.android.emulator.Emulator
    _rtsp_base_url: str = PrivateAttr(default="")
    _whep_base_url: str = PrivateAttr(default="")

    def __init__(self, id: str, emulator, rtsp_base_url: str, whep_base_url: str,
                 agent_session_id: Optional[str] = None, name: Optional[str] = None,
                 attached_label: Optional[str] = None):
        super().__init__(id=id, name=name, agent_session_id=agent_session_id, attached_label=attached_label,
                         width=emulator.width, height=emulator.height)
        self._emu = emulator
        self._rtsp_base_url = rtsp_base_url
        self._whep_base_url = whep_base_url
        self.create_task(self._run())

    @classmethod
    def open(cls, session_id: Optional[str] = None, agent_session_id: Optional[str] = None,
             name: Optional[str] = None, attached_label: Optional[str] = None) -> "AndroidSession":
        """Start an emulator (boots in the background: watch `state`); the owner must `_close()` it."""
        from agent.infra.android.emulator import emulator_manager
        session_id = session_id or str(uuid.uuid4())
        emu = emulator_manager().new(session_id)
        return cls(id=session_id, emulator=emu, rtsp_base_url=settings.MEDIAMTX_RTSP_URL,
                   whep_base_url=settings.MEDIAMTX_WHEP_URL, agent_session_id=agent_session_id,
                   name=name, attached_label=attached_label)

    # ── stream (same as BrowserSession) ──────────────────────────────────────

    @ui_exposed
    def set_quality(self, bitrate: int, framerate: int) -> None:
        self.bitrate = bitrate
        self.framerate = framerate
        self.create_task(self._emu.x.set_quality(bitrate, framerate))

    @ui_exposed
    async def start_streaming(self) -> None:
        if not self.is_streaming and self._emu.state == "ready":
            await self._do_start_streaming()

    @ui_exposed
    def prolong_stream(self) -> None:
        """Viewer keepalive: call while the stream is watched (more often than the stream timeout).
        A stopped stream is restarted by _sync_loop (one starter, so no second ffmpeg)."""
        self._emu.prolong_stream()

    @ui_exposed
    async def stop_streaming(self) -> None:
        await self._emu.x.stop_stream()
        self.is_streaming = False
        self.whep_url = None

    # ── input (X events into the emulator window, like the browser's) ────────

    @ui_exposed
    def mouse_move(self, x: int, y: int) -> None:
        self._emu.injector().mouse_move(x, y)

    @ui_exposed
    def mouse_button(self, button: int, pressed: bool) -> None:
        self._emu.injector().mouse_button(button, pressed)

    @ui_exposed
    def scroll(self, dy: float) -> None:
        self._emu.injector().scroll(dy)

    @ui_exposed
    def key(self, keysym: int, pressed: bool) -> None:
        self._emu.injector().key(keysym, pressed)

    @ui_exposed
    async def insert_text(self, text: str) -> None:
        """Type `text` into the focused field (adb `input text`)."""
        await self._emu.type_text(text)

    @ui_exposed
    async def screenshot(self) -> str:
        """PNG of the screen, base64-encoded."""
        return base64.b64encode(await self._emu.screenshot()).decode()

    # ── Android buttons ──────────────────────────────────────────────────────

    @ui_exposed
    async def back(self) -> None:
        await self._emu.keyevent("KEYCODE_BACK")

    @ui_exposed
    async def home(self) -> None:
        await self._emu.keyevent("KEYCODE_HOME")

    @ui_exposed
    async def recents(self) -> None:
        await self._emu.keyevent("KEYCODE_APP_SWITCH")

    @ui_exposed
    async def rotate(self) -> None:
        await self._emu.rotate()
        self.width, self.height = self._emu.width, self._emu.height

    # ── lifecycle ────────────────────────────────────────────────────────────

    async def _run(self) -> None:
        emu = self._emu
        try:
            await emu.start(self._on_status)
            if emu.state == "ready":
                await self._do_start_streaming()
            await self._sync_loop()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            logger.exception("android: session %s failed", self.id)
            self.state, self.status_message = "failed", str(e)[:500]
        finally:
            self.is_alive = False
            self.is_streaming = False
            self.whep_url = None
            if self.state not in ("failed",):
                self.state = "stopped"
                self._clear_step()

    def _on_status(self, state: str, message: Optional[str], step: Optional[str] = None,
                   target: Optional[str] = None, done: Optional[int] = None, total: Optional[int] = None) -> None:
        if state == "failed":  # keep the step it failed in
            pass
        elif state == "ready":
            self._clear_step()
        else:
            self.step, self.step_target = step, target
            self.download_done, self.download_total = done, total
        self.state = state
        self.status_message = message

    def _clear_step(self) -> None:
        self.step = self.step_target = self.download_done = self.download_total = None

    async def _do_start_streaming(self) -> None:
        x = self._emu.x
        await x.start_stream(f"{self._rtsp_base_url}/{self.id}")
        if x.is_streaming:
            self.is_streaming = True
            if self._whep_base_url:
                self.whep_url = f"{self._whep_base_url}/{self.id}/whep"

    async def _sync_loop(self) -> None:
        emu = self._emu
        while emu.is_alive:
            await asyncio.sleep(_SYNC_INTERVAL)
            x = emu.x
            # Restart only a stream that died while watched; one stopped for lack of viewers
            # (watchdog / stop_streaming reset last_prolonged_at) waits for prolong_stream().
            if emu.state == "ready" and not x.is_streaming and x.last_prolonged_at > 0:
                await self._do_start_streaming()
                continue
            if self.is_streaming and not x.is_streaming:
                self.whep_url = None
            self.is_streaming = x.is_streaming
            self.width, self.height = emu.width, emu.height
        self.state, self.status_message = ("failed" if emu.state == "failed" else "stopped"), emu.status_message

    async def _close(self) -> None:
        # Private: owners keep their session lists in sync, so the client must close through them.
        await self.cancel_tasks()
        await self._emu.stop()
        self.state, self.is_alive = "stopped", False
        self._clear_step()
