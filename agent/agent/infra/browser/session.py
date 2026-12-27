import asyncio
import json
import os
import re
import shutil
import subprocess
import urllib.parse
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager

import httpx
import websockets

from agent.infra.xsession.session import XSession, XSessionManager, allocate_display
from agent.infra.xsession.x11 import REFRESH_RATES
from agent.log import browser as logger

CHROMIUM_FLAGS = [
    "--no-sandbox", "--disable-gpu", "--no-first-run", "--mute-audio",
    "--kiosk", "--window-position=0,0",
    # No --remote-allow-origins: Chromium then refuses DevTools WebSockets that carry an Origin
    # header (every web page's do); the CDP clients here send none.
    "--disable-extensions",
    "--disable-plugins",
]

_MOBILE_UA = (
    "Mozilla/5.0 (Linux; Android 10; K) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Mobile Safari/537.36"
)

MOBILE_FLAGS = [
    f"--user-agent={_MOBILE_UA}",
    "--touch-events=enabled",
    "--enable-viewport",
]

_CDP_BASE_PORT = 9200


def _user_data_dir(session_id: str) -> str:
    return f"/tmp/chrome-{session_id}"


# Written by the entrypoint only when MRGR_EXTRA_CA is set and readable.
_EXTRA_CA_CRT = "/usr/local/share/ca-certificates/mrgr-extra-ca.crt"
_PEM_CERT = re.compile(rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", re.S)


def _trust_extra_ca(home: str) -> None:
    """Chromium on Linux ignores the system CA bundle; it trusts its built-in roots plus the NSS
    database in ``$HOME/.pki/nssdb``. Adds MRGR_EXTRA_CA's certificates there (no-op when unset).
    Failures are logged once; the browser starts anyway."""
    if not os.environ.get("MRGR_EXTRA_CA") or not os.path.isfile(_EXTRA_CA_CRT):
        return
    nssdb = os.path.join(home, ".pki", "nssdb")
    db = f"sql:{nssdb}"
    try:
        with open(_EXTRA_CA_CRT, "rb") as f:
            certs = _PEM_CERT.findall(f.read())
        if not certs:
            raise ValueError("no PEM certificate in it")
        os.makedirs(nssdb, mode=0o700, exist_ok=True)
        if not os.path.exists(os.path.join(nssdb, "cert9.db")):
            subprocess.run(["certutil", "-N", "-d", db, "--empty-password"], stdin=subprocess.DEVNULL,
                           check=True, capture_output=True, timeout=30)
        for i, pem in enumerate(certs):  # certutil -A imports one certificate per call
            name = "mrgr-extra-ca" if i == 0 else f"mrgr-extra-ca-{i + 1}"
            subprocess.run(["certutil", "-A", "-d", db, "-t", "C,,", "-n", name, "-a"],
                           input=pem + b"\n", check=True, capture_output=True, timeout=30)
    except subprocess.CalledProcessError as e:
        err = (e.stderr or b"").decode(errors="replace").strip().splitlines()
        logger.warning("browser: can't add the extra CA to Chromium's NSS db in %s: %s",
                       nssdb, err[-1] if err else f"certutil exit {e.returncode}")
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        logger.warning("browser: can't add the extra CA to Chromium's NSS db in %s: %s", nssdb, e)


def _downloads_dir(session: "BrowserSession") -> str:
    """Where its downloads go: inside the jail's shared directory, else next to the profile."""
    if session.jail is not None and session.jail.dir:
        return os.path.join(session.jail.dir, "downloads")
    return f"/tmp/chrome-{session.session_id}-downloads"


class BrowserSession:
    """Chromium (+ CDP) on an X session (agent.infra.xsession: display, stream, resize)."""

    def __init__(self, session_id: str, display_num: int):
        self.session_id = session_id
        self.display = f":{display_num}"
        self.debug_port = _CDP_BASE_PORT + display_num
        self.x: XSession | None = None  # set once the display runs
        self.chromium_proc: asyncio.subprocess.Process | None = None
        self.current_url: str | None = None
        self.tab_id: str | None = None  # the tab of the last navigate(); None until it is made
        self.is_mobile: bool = False
        self.cwd: str | None = None
        self.cdp_session = None
        self.cdp_monitor = None
        self.cursor_tracker = None
        self.focus_tracker = None
        # Set by the owner: called with (editable, selection) when the page's focus or selection changes.
        self.on_focus = None
        self.files = None  # BrowserFiles (agent.infra.browser.files): downloads, upload, drop
        self.jail = None  # BrowserJail when browsers run in jails (agent.infra.browser.jailed)
        self.cdp = None   # LocalCdp | JailCdp
        self.network_log: list[dict] = []
        self.network_log_limit: int = 500
        self.network_log_total: int = 0
        self.console_log: list[dict] = []
        self.console_log_limit: int = 200
        self.console_log_total: int = 0
        self.css_cursor: str = "default"
        # Held while the stream or Chromium is started, restarted or destroyed: one at a time, in order.
        self.change_lock = asyncio.Lock()

    @property
    def is_alive(self) -> bool:
        return self.chromium_proc is not None and self.chromium_proc.returncode is None

    @property
    def is_streaming(self) -> bool:
        return self.x is not None and self.x.is_streaming

    @property
    def last_prolonged_at(self) -> float:
        return self.x.last_prolonged_at if self.x is not None else 0.0

    @property
    def width(self) -> int:
        return self.x.width if self.x is not None else 1280

    @property
    def height(self) -> int:
        return self.x.height if self.x is not None else 720


class BrowserSessionManager:
    def __init__(self, stream_timeout: float = 60.0):
        self._sessions: dict[str, BrowserSession] = {}
        self._x = XSessionManager(stream_timeout=stream_timeout)  # displays, streams, idle watchdog

    def start(self) -> None:
        self._x.start()

    async def start_stream(self, session_id: str, rtsp_url: str) -> None:
        async with self._changing(session_id) as session:
            if session is not None:
                await session.x.start_stream(rtsp_url)

    async def stop(self) -> None:
        await self._x.stop()

    async def stop_stream(self, session_id: str) -> None:
        session = self._sessions.get(session_id)
        if session is None or session.x is None:
            logger.debug("browser: stop_stream skipped (session=%s unknown)", session_id)
            return
        await session.x.stop_stream()

    def prolong_stream(self, session_id: str) -> bool:
        if session_id not in self._sessions:
            return False
        return self._x.prolong_stream(session_id)

    def get(self, session_id: str) -> BrowserSession | None:
        return self._sessions.get(session_id)

    def for_cwd(self, cwd: str | None) -> Iterator[tuple[str, BrowserSession]]:
        for sid, s in self._sessions.items():
            if s.cwd == cwd:
                yield sid, s

    async def create(self, session_id: str) -> BrowserSession:
        if session_id in self._sessions:
            logger.debug("browser: reusing existing session (session=%s)", session_id)
            return self._sessions[session_id]

        display_num = allocate_display()
        session = BrowserSession(session_id, display_num)
        self._sessions[session_id] = session
        logger.debug("browser: allocated display %s for session %s", session.display, session_id)

        from agent.infra.browser import jailed
        if jailed.enabled():
            # One jail with Xvfb, Chromium, ffmpeg and the host process (agent.infra.browser.host).
            session.jail = jailed.BrowserJail(session_id, display_num)
            try:
                await session.jail.start()
            except BaseException:
                self._sessions.pop(session_id, None)
                await session.jail.destroy()
                raise
        else:
            session.cdp = jailed.LocalCdp(session.debug_port)
        # The display (local Xvfb, or the jail's) at 1280x720.
        session.x = await self._x.create(session_id, display_num, jail=session.jail)

        await self._launch_chromium(session)
        logger.debug("browser: session ready (session=%s is_alive=%s)", session_id, session.is_alive)
        return session

    async def destroy(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session is None:
            logger.debug("browser: destroy called for unknown session %s", session_id)
            return
        async with session.change_lock:  # a restart in progress would start Chromium again
            await self._destroy(session)

    async def set_quality(self, session_id: str, bitrate: int, framerate: int) -> None:
        async with self._changing(session_id) as session:
            if session is None:
                logger.warning("browser: set_quality called for unknown session %s", session_id)
                return
            await session.x.set_quality(bitrate, framerate)
        logger.info("browser: session %s quality set to %dk @ %dfps", session_id, bitrate, framerate)

    async def set_refresh(self, session_id: str, refresh: int) -> None:
        """Run the session's display at ``refresh`` Hz (60 or 120); Chromium paces
        requestAnimationFrame by it. Restarts Chromium (reloads the page) like a resize; kept
        across resizes. The same rate again does nothing."""
        async with self._changing(session_id) as session:
            if session is None or session.x is None:
                raise ValueError(f"no browser session {session_id}")
            if refresh not in REFRESH_RATES:
                raise ValueError(f"refresh rate must be one of {', '.join(map(str, REFRESH_RATES))}")
            if refresh == session.x.refresh:
                return
            # Chromium reads the display's refresh rate only when it starts: restart it on the new mode.
            await self._restart(session, lambda: session.x.set_refresh(refresh))
        logger.info("browser: session %s display refresh set to %d Hz", session_id, refresh)

    async def resize(self, session_id: str, width: int, height: int, mobile: bool = False) -> None:
        async with self._changing(session_id) as session:
            if session is None:
                logger.warning("browser: resize called for unknown session %s", session_id)
                return

            async def change() -> None:
                await session.x.resize(width, height)
                session.is_mobile = mobile

            # Kiosk mode fills whatever size Chrome starts at, so resize requires
            # a full restart with the updated --window-size flag.
            await self._restart(session, change)
        logger.info("browser: session %s resized to %dx%d", session_id, width, height)

    async def navigate(self, session_id: str, url: str) -> None:
        session = self._sessions[session_id]
        cdp = session.cdp
        if "://" not in url:
            url = "http://" + url
        session.current_url = url
        session.tab_id = None
        logger.debug("browser: navigate (session=%s url=%s)", session_id, url)
        try:
            # Collect existing page tabs to close after opening the new one.
            # Page.navigate via WebSocket is blocked by DeveloperToolsAvailability policy
            # on chrome:// pages, so we use PUT /json/new which always works.
            old_ids = [
                t["id"] for t in (await cdp.http_json("GET", "/json/list") or [])
                if t.get("type") == "page"
                and not t.get("url", "").startswith("chrome-extension://")
            ]
            # Encoded: the raw URL's own `&` would end the query and cut it off (losing e.g. an OAuth redirect_uri).
            new_tab = await cdp.http_json("PUT", f"/json/new?{urllib.parse.quote(url, safe='')}") or {}
            session.tab_id = new_tab.get("id") if isinstance(new_tab, dict) else None
            for tab_id in old_ids:
                await cdp.http_json("GET", f"/json/close/{tab_id}")
            if session.is_mobile:
                ws_url = new_tab.get("webSocketDebuggerUrl")
                if ws_url:
                    await self._cdp_set_device_metrics(session, ws_url)
            logger.info("browser: navigated (session=%s url=%s closed=%s)", session_id, url, old_ids)
        except BaseException as exc:
            logger.exception(
                "browser: navigate failed (session=%s url=%s exc_type=%s)",
                session_id, url, type(exc).__name__,
            )
            if not isinstance(exc, Exception):
                raise

    async def _destroy(self, session: BrowserSession) -> None:
        session_id = session.session_id
        if session.cdp_session is not None:
            await session.cdp_session.stop()
        if session.cursor_tracker is not None:
            await session.cursor_tracker.stop()
        if session.x is not None:
            await session.x.stop_stream()
        procs = [] if session.jail is not None else [("chromium", session.chromium_proc)]
        for name, proc in procs:
            if proc is not None and proc.returncode is None:
                logger.debug("browser: terminating %s (session=%s pid=%s)", name, session_id, proc.pid)
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3)
                except asyncio.TimeoutError:
                    logger.warning("browser: %s did not exit in 3s, killing (session=%s pid=%s)", name, session_id, proc.pid)
                    proc.kill()
            elif proc is not None:
                logger.debug("browser: %s already exited (session=%s rc=%s)", name, session_id, proc.returncode)
        await self._x.destroy(session_id)  # the local Xvfb
        if session.jail is not None:
            await session.jail.destroy()  # both jails, the X socket link, the profile
        # Profiles hold cookies (e.g. a login's); each session gets a fresh one anyway.
        await asyncio.to_thread(shutil.rmtree, _user_data_dir(session_id), True)
        await asyncio.to_thread(shutil.rmtree, f"/tmp/chrome-{session_id}-downloads", True)
        logger.info("browser: destroyed session %s", session_id)

    async def _setup_cdp(self, session: "BrowserSession") -> None:
        from agent.infra.browser.cdp_session import CDPSession
        from agent.infra.browser.cdp_monitor import CDPMonitor
        from agent.infra.browser.cursor import CursorTracker
        from agent.infra.browser.focus import FocusTracker

        # Stop previous CDP if restarting after resize
        if session.cdp_session is not None:
            await session.cdp_session.stop()
            if session.cursor_tracker is not None:
                await session.cursor_tracker.stop()
            if session.focus_tracker is not None:
                await session.focus_tracker.stop()

        cdp_session = CDPSession(session.cdp)

        async def on_event(event_type: str, data: dict) -> None:
            if event_type == "url_changed":
                session.current_url = data.get("url")
                return
            entry = {"type": event_type, **data}
            if event_type == "console_entry":
                session.console_log.append(entry)
                session.console_log_total += 1
                if len(session.console_log) > session.console_log_limit:
                    trim = len(session.console_log) - session.console_log_limit
                    session.console_log = session.console_log[trim:]
            else:
                session.network_log.append(entry)
                session.network_log_total += 1
                if len(session.network_log) > session.network_log_limit:
                    trim = len(session.network_log) - session.network_log_limit
                    session.network_log = session.network_log[trim:]

        async def on_cursor_change(css: str) -> None:
            session.css_cursor = css

        cdp_monitor = CDPMonitor(cdp_session, on_event)
        cdp_monitor.start()  # subscribe before starting CDPSession so __connected__ triggers domain enable

        cursor_tracker = CursorTracker(cdp_session, on_cursor_change)
        cursor_tracker.start()

        async def on_focus_change(editable: bool, selection: bool) -> None:
            if session.on_focus is not None:
                session.on_focus(editable, selection)

        focus_tracker = FocusTracker(cdp_session, on_focus_change)
        focus_tracker.start()  # subscribed before the connection: __connected__ installs the page script

        from agent.infra.browser.files import BrowserFiles
        files = BrowserFiles(cdp_session, _downloads_dir(session))
        files.start()  # subscribed before the connection: __connected__ sets the download folder

        cdp_session.start()
        session.files = files

        session.cdp_session = cdp_session
        session.cdp_monitor = cdp_monitor
        session.cursor_tracker = cursor_tracker
        session.focus_tracker = focus_tracker

    async def _launch_chromium(self, session: BrowserSession) -> None:
        extra_flags = MOBILE_FLAGS if session.is_mobile else []
        if session.jail is not None:
            # The jail's Chromium: HOME=<jail dir>/home (agent.infra.browser.host), fresh per jail.
            await asyncio.to_thread(_trust_extra_ca, os.path.join(session.jail.dir, "home"))
            session.chromium_proc = await session.jail.start_chromium(
                [*CHROMIUM_FLAGS, *extra_flags, f"--window-size={session.width},{session.height}"])
            session.cdp = session.jail.cdp
            for _ in range(40):  # CDP comes up a moment after launch
                try:
                    await session.cdp.http_json("GET", "/json/version", timeout=1.0)
                    break
                except Exception:
                    if session.chromium_proc.returncode is not None:
                        break
                    await asyncio.sleep(0.25)
            if session.chromium_proc.returncode is not None:
                logger.error("browser: chromium exited early (session=%s rc=%s)",
                             session.session_id, session.chromium_proc.returncode)
            await self._setup_cdp(session)
            return
        user_data_dir = _user_data_dir(session.session_id)
        env = {**os.environ, "DISPLAY": session.display, "HOME": "/home/mrgr"}
        await asyncio.to_thread(_trust_extra_ca, env["HOME"])
        session.chromium_proc = await asyncio.create_subprocess_exec(
            "chromium", *CHROMIUM_FLAGS, *extra_flags,
            f"--window-size={session.width},{session.height}",
            f"--user-data-dir={user_data_dir}",
            f"--remote-debugging-port={session.debug_port}",
            env=env,
        )
        logger.info("browser: chromium started (session=%s display=%s pid=%s size=%dx%d)",
                    session.session_id, session.display, session.chromium_proc.pid,
                    session.width, session.height)
        await asyncio.sleep(1.5)
        if session.chromium_proc.returncode is not None:
            logger.error("browser: chromium exited early (session=%s rc=%s)",
                         session.session_id, session.chromium_proc.returncode)
        await self._setup_cdp(session)

    @asynccontextmanager
    async def _changing(self, session_id: str) -> AsyncIterator[BrowserSession | None]:
        """The session with its change lock held; None if it is unknown or was destroyed meanwhile."""
        session = self._sessions.get(session_id)
        if session is None:
            yield None
            return
        async with session.change_lock:
            yield self._sessions.get(session_id)

    async def _restart(self, session: BrowserSession, change) -> None:
        """Stop the stream, ``await change()`` (a new display mode), restart Chromium on it at
        the current URL and the stream. The caller holds the change lock."""
        session_id = session.session_id
        was_streaming = session.is_streaming
        rtsp_url = session.x.rtsp_url
        if was_streaming:
            await self.stop_stream(session_id)

        await change()

        if session.jail is None and session.chromium_proc and session.chromium_proc.returncode is None:
            session.chromium_proc.terminate()
            try:
                await asyncio.wait_for(session.chromium_proc.wait(), timeout=3)
            except asyncio.TimeoutError:
                session.chromium_proc.kill()
        await self._launch_chromium(session)

        if session.current_url:
            await self.navigate(session_id, session.current_url)
        if was_streaming and rtsp_url:
            await session.x.start_stream(rtsp_url)

    async def _cdp_set_device_metrics(self, session: BrowserSession, ws_url: str) -> None:
        """Use CDP to apply a mobile viewport override and reload so the page sees it."""
        try:
            async with session.cdp.ws_connect(ws_url) as ws:
                await ws.send(json.dumps({
                    "id": 1,
                    "method": "Emulation.setDeviceMetricsOverride",
                    "params": {
                        "width": session.width,
                        "height": session.height,
                        "deviceScaleFactor": 1,
                        "mobile": True,
                    },
                }))
                await asyncio.wait_for(ws.recv(), timeout=2.0)
                await ws.send(json.dumps({"id": 2, "method": "Page.reload", "params": {"ignoreCache": True}}))
                await asyncio.wait_for(ws.recv(), timeout=2.0)
        except Exception as exc:
            logger.warning("browser: CDP setDeviceMetricsOverride failed (url=%s): %s", ws_url, exc)
