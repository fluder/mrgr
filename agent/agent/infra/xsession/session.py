"""X sessions: one X display (Xvfb ``:N``) with its video stream (ffmpeg x11grab -> RTSP, to
mediamtx), resize (RandR), stream quality and an idle watchdog. App-agnostic: whatever runs on
it (Chromium for a browser session, the Android emulator, ...) is started by its owner with
``env()`` (DISPLAY) and isn't known here.

Two ways to run the display:
- local: Xvfb and ffmpeg are subprocesses of mrgr-agent;
- in a jail: the jail's host process runs them (agent.infra.browser.host); ``jail`` is the
  object that talks to it (``resize``, ``start_stream``, ``start_small_stream``; agent.infra.browser.jailed.BrowserJail).
  The jail itself belongs to the owner, which starts and destroys it.
"""

from __future__ import annotations

import asyncio
import itertools
import os
import time

from agent.infra.xsession.x11 import (
    REFRESH_RATES, RandR, ffmpeg_argv, redact_url, relay_stderr, small_ffmpeg_argv, stderr_tail)
from agent.log import browser as logger

_WATCHDOG_INTERVAL = 10

# Display numbers are unique across all X sessions of this process (browsers and other apps).
_displays = itertools.count(100)


def allocate_display() -> int:
    return next(_displays)


class XSession:
    def __init__(self, session_id: str, display_num: int, jail=None, screen: str = "1920x1080") -> None:
        self.session_id = session_id
        self.display_num = display_num
        self.display = f":{display_num}"
        self.jail = jail  # runs Xvfb/ffmpeg in its jail; None = local subprocesses
        self.xvfb_proc: asyncio.subprocess.Process | None = None
        self.stream_proc = None  # ffmpeg: a subprocess, or the jail's RemoteProc
        self.width: int = 1280
        self.height: int = 720
        self.rtsp_url: str | None = None
        self.bitrate: int = 2000
        self.framerate: int = 30
        self.refresh: int = 60  # display refresh rate (Hz), applied with every resize
        self.last_prolonged_at: float = 0.0
        # The small video: an ffmpeg of its own, independent of the stream above. Its owner starts
        # and stops it (the watchdog doesn't know it).
        self.small_proc = None
        self.small_error = ""  # local ffmpeg: its last output (a jail's RemoteProc has its own)
        self.small_size: tuple[int, int] = (0, 0)  # the display size it was started for
        self.small_started_at: float = 0.0
        self.small_prolonged_at: float = 0.0
        self._destroyed = False
        self.screen = screen  # Xvfb's initial (= largest) size, local display only
        self._randr: RandR | None = None  # local display only
        self._resize_lock = asyncio.Lock()  # one RandR call at a time (one X connection)

    @property
    def is_streaming(self) -> bool:
        return self.stream_proc is not None and self.stream_proc.returncode is None

    @property
    def is_small_streaming(self) -> bool:
        return self.small_proc is not None and self.small_proc.returncode is None

    def env(self) -> dict[str, str]:
        """Environment for a process that should draw on this display."""
        return {**os.environ, "DISPLAY": self.display}

    async def start(self) -> None:
        """Start the display (local) and set it to width x height (1920x1080 if that fails)."""
        if self.jail is None:
            self.xvfb_proc = await asyncio.create_subprocess_exec(
                "Xvfb", self.display,
                "-screen", "0", f"{self.screen}x24",
                "-ac", "-nolisten", "tcp",
            )
            logger.info("xsession: xvfb started on %s (session=%s pid=%s)", self.display, self.session_id, self.xvfb_proc.pid)
            await asyncio.sleep(0.3)
            if self.xvfb_proc.returncode is not None:
                logger.error("xsession: xvfb exited early (session=%s rc=%s)", self.session_id, self.xvfb_proc.returncode)
        try:
            await self.resize(self.width, self.height)
        except Exception as exc:
            logger.warning("xsession: initial xrandr resize failed, continuing at %s: %s", self.screen, exc)

    async def start_stream(self, rtsp_url: str) -> None:
        self.rtsp_url = rtsp_url
        logger.debug("xsession: start_stream (session=%s is_streaming=%s rtsp=%s)", self.session_id, self.is_streaming, redact_url(rtsp_url))
        if self.is_streaming:
            logger.debug("xsession: stream already running, prolonging (session=%s)", self.session_id)
            self.last_prolonged_at = time.monotonic()
            return
        if self.jail is not None:
            self.stream_proc = await self.jail.start_stream(
                rtsp_url, self.width, self.height, self.framerate, self.bitrate)
        else:
            cmd = ffmpeg_argv(self.display, self.width, self.height, self.framerate, self.bitrate, rtsp_url)
            logger.debug("xsession: ffmpeg cmd: %s", " ".join(cmd[:-1] + [redact_url(rtsp_url)]))
            self.stream_proc = await asyncio.create_subprocess_exec(*cmd, stderr=asyncio.subprocess.PIPE)
            asyncio.get_running_loop().create_task(
                relay_stderr(self.stream_proc.stderr, rtsp_url, lambda line: logger.warning("xsession: ffmpeg: %s", line)))
        self.last_prolonged_at = time.monotonic()
        logger.info("xsession: stream started (session=%s rtsp=%s pid=%s)", self.session_id, redact_url(rtsp_url), self.stream_proc.pid)
        # Brief pause to detect immediate ffmpeg exit
        await asyncio.sleep(0.1)
        if self.stream_proc.returncode is not None:
            logger.error("xsession: ffmpeg exited immediately (session=%s rc=%s rtsp=%s)", self.session_id, self.stream_proc.returncode, redact_url(rtsp_url))

    async def resize(self, width: int, height: int) -> None:
        """Resize the display at its refresh rate (the stream keeps its old size: restart it
        around this)."""
        async with self._resize_lock:
            await self._set_mode(width, height, self.refresh)
        self.width = width
        self.height = height

    async def set_refresh(self, refresh: int) -> None:
        """Run the display at ``refresh`` Hz (one of REFRESH_RATES): its mode is switched in
        place, at the current size. An app reading the rate at start (Chromium) must restart."""
        if refresh not in REFRESH_RATES:
            raise ValueError(f"refresh rate must be one of {', '.join(map(str, REFRESH_RATES))}")
        async with self._resize_lock:
            await self._set_mode(self.width, self.height, refresh)
            self.refresh = refresh

    async def set_quality(self, bitrate: int, framerate: int) -> None:
        """New bitrate/framerate; a running stream restarts with them."""
        was_streaming = self.is_streaming
        rtsp_url = self.rtsp_url
        if was_streaming:
            await self.stop_stream()
        self.bitrate = bitrate
        self.framerate = framerate
        if was_streaming and rtsp_url:
            await self.start_stream(rtsp_url)

    def capture(self, width: int, height: int) -> None:
        """Capture (stream) only the display's top-left width x height; the screen keeps its size
        (an app that fits its window to the screen, like the Android emulator, isn't disturbed).
        The stream keeps its old size: restart it around this."""
        self.width = width
        self.height = height

    async def stop_stream(self) -> None:
        if not self.is_streaming:
            logger.debug("xsession: stop_stream skipped (session=%s not streaming)", self.session_id)
            return
        logger.debug("xsession: stopping ffmpeg (session=%s pid=%s)", self.session_id, self.stream_proc.pid)
        await _terminate(self.stream_proc, "ffmpeg", self.session_id)
        self.stream_proc = None
        self.last_prolonged_at = 0.0
        logger.info("xsession: stream stopped (session=%s)", self.session_id)

    async def start_small_stream(self, rtsp_url: str) -> None:
        """(Re)start the small video at the display's present size. One caller at a time."""
        await self.stop_small_stream()
        self.small_size = (self.width, self.height)
        self.small_started_at = time.monotonic()
        if self.jail is not None:
            self.small_proc = await self.jail.start_small_stream(rtsp_url, *self.small_size)
        else:
            self.small_error = ""
            self.small_proc = await asyncio.create_subprocess_exec(
                *small_ffmpeg_argv(self.display, *self.small_size, rtsp_url),
                stdin=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            asyncio.get_running_loop().create_task(self._read_small_error(self.small_proc, rtsp_url))
        logger.debug("xsession: small stream started (session=%s pid=%s)", self.session_id, self.small_proc.pid)
        if self._destroyed:  # closed meanwhile
            await self.stop_small_stream()

    async def stop_small_stream(self) -> None:
        """End the small video at once (nothing to save, so it is killed)."""
        proc, self.small_proc = self.small_proc, None
        if self.jail is not None:
            await self.jail.stop_small_stream()
        elif proc is not None and proc.returncode is None:
            proc.kill()
            await proc.wait()

    async def destroy(self) -> None:
        """Stop the streams and (local) the display; a jail is destroyed by its owner."""
        self._destroyed = True
        if self.small_proc is not None:
            await self.stop_small_stream()
        await self.stop_stream()
        if self._randr is not None:
            self._randr.close()
            self._randr = None
        if self.xvfb_proc is not None:
            await _terminate(self.xvfb_proc, "xvfb", self.session_id)

    async def _read_small_error(self, proc, rtsp_url: str) -> None:
        error = await stderr_tail(proc.stderr, rtsp_url)
        if self.small_proc is proc:
            self.small_error = error

    async def _set_mode(self, width: int, height: int, refresh: int) -> None:
        if self.jail is not None:
            await self.jail.resize(width, height, refresh)
        else:
            if self._randr is None:
                self._randr = RandR(self.display, self.env())
            await asyncio.to_thread(self._randr.resize, width, height, refresh)
            logger.info("xsession: display %s set to %dx%d @ %d Hz", self.display, width, height, refresh)


async def _terminate(proc, name: str, session_id: str) -> None:
    if proc.returncode is not None:
        logger.debug("xsession: %s already exited (session=%s rc=%s)", name, session_id, proc.returncode)
        return
    logger.debug("xsession: terminating %s (session=%s pid=%s)", name, session_id, proc.pid)
    proc.terminate()
    try:
        await asyncio.wait_for(proc.wait(), timeout=3)
    except asyncio.TimeoutError:
        logger.warning("xsession: %s did not exit in 3s, killing (session=%s pid=%s)", name, session_id, proc.pid)
        proc.kill()


class XSessionManager:
    """X sessions by id, and the watchdog that stops a stream nobody prolonged for stream_timeout
    seconds (the viewer keeps it alive)."""

    def __init__(self, stream_timeout: float = 60.0) -> None:
        self._sessions: dict[str, XSession] = {}
        self._stream_timeout = stream_timeout
        self._watchdog_task: asyncio.Task | None = None

    def start(self) -> None:
        if self._watchdog_task is not None and not self._watchdog_task.done():
            return
        self._watchdog_task = asyncio.create_task(self._inactivity_watchdog())

    async def stop(self) -> None:
        if self._watchdog_task is not None:
            self._watchdog_task.cancel()
            try:
                await self._watchdog_task
            except asyncio.CancelledError:
                pass

    def prolong_stream(self, session_id: str) -> bool:
        x = self._sessions.get(session_id)
        if x is None:
            return False
        x.last_prolonged_at = time.monotonic()
        return True

    def get(self, session_id: str) -> XSession | None:
        return self._sessions.get(session_id)

    async def create(self, session_id: str, display_num: int | None = None, jail=None,
                     width: int = 1280, height: int = 720, screen: str = "1920x1080") -> XSession:
        """A new X session (display started, sized). ``display_num``: one already allocated
        (a jail needs it before the session exists). ``screen``: the largest size it can be
        resized to (a local display; a jail's host has its own)."""
        x = XSession(session_id, allocate_display() if display_num is None else display_num, jail, screen)
        x.width, x.height = width, height
        self._sessions[session_id] = x
        try:
            await x.start()
        except BaseException:
            self._sessions.pop(session_id, None)
            await x.destroy()
            raise
        return x

    async def destroy(self, session_id: str) -> None:
        x = self._sessions.pop(session_id, None)
        if x is not None:
            await x.destroy()

    async def _inactivity_watchdog(self) -> None:
        while True:
            await asyncio.sleep(_WATCHDOG_INTERVAL)
            now = time.monotonic()
            for sid, x in list(self._sessions.items()):
                if x.is_streaming and x.last_prolonged_at > 0:
                    elapsed = now - x.last_prolonged_at
                    if elapsed > self._stream_timeout:
                        logger.info("xsession: stream timed out (session=%s elapsed=%.0fs)", sid, elapsed)
                        await x.stop_stream()
