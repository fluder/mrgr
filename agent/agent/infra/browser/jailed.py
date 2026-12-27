"""
Browsers in jails.

One jail per browser session, of the jail engine (``get_engine()``, the same one agents use), holding
everything the browser needs: Xvfb, Chromium, ffmpeg and the control process
agent.infra.browser.host (see there). Its directory ``<engine.browser_root()>/<id>/`` (profile/,
home/, proxy.sock, control.sock) is the only path it shares with mrgr-agent.

- The display lives in the jail's private /tmp: nothing outside the jail speaks X. Resize, input
  and the stream are requests on ``control.sock``; the replies are untrusted (Chromium shares the
  jail with the host process).
- CDP listens on 127.0.0.1:9222 *inside* the jail's network namespace; mrgr-agent reaches it only
  with ``connect_port``.
- Egress (MRGR_BROWSER_NET, agent.infra.jail.policy.browser_net_open): ``open`` (default) - any
  traffic, directly: under Fence the jail then has the pod's network, so its CDP and proxy ports
  are picked per jail (free ports on the shared loopback); under nsjail the jail's own network,
  without the private-range drop. ``strict`` - Chromium → the in-jail forward proxy → Fence's
  proxy → mrgr-agent's egress proxy (public addresses only) under Fence; the jail's own network
  under nsjail. ffmpeg's RTSP goes the same way (a forwarder in the host process).
- localhost: the browser belongs to the project and is *attached* to one agent session at a time
  (``attach``). Loopback requests come in over ``proxy.sock`` and are spliced into that session's
  jail with ``connect_port``. Switching closes the open tunnels.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from contextlib import asynccontextmanager
from typing import Callable

import websockets

from agent.infra.browser.jail_proxy import origin_form, parse_target, read_head, splice
from agent.infra.engines import jail as jail_engines
from agent.infra.jail import policy
from agent.log import browser as logger
from agent.shared.interfaces.jail_engine import IJailEngine, JailHandle, JailSpec
from common.tracing import traced

CDP_PORT = 9222
PROXY_PORT = 8899
_PATH = "/opt/venv/bin:/usr/local/bin:/usr/bin:/bin"
_PYTHON = "/opt/venv/bin/python3"


def _free_ports(n: int) -> list[int]:
    """``n`` distinct free TCP ports on 127.0.0.1 (held together while picking, so distinct)."""
    import socket
    socks = [socket.socket() for _ in range(n)]
    try:
        for s in socks:
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in socks]
    finally:
        for s in socks:
            s.close()


def enabled() -> bool:
    return jail_engines.browser_jails()


class LocalCdp:
    """CDP on a local port (unjailed browsers): the same interface as JailCdp."""

    def __init__(self, port: int) -> None:
        self.port = port

    async def connect(self):
        """A raw stream socket to the CDP port (`mrgr browser cdp` tunnels)."""
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setblocking(False)
        try:
            await asyncio.get_running_loop().sock_connect(s, ("127.0.0.1", self.port))
        except BaseException:
            s.close()
            raise
        return s

    async def http_json(self, method: str, path: str, timeout: float = 5.0):
        import httpx
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.request(method, f"http://127.0.0.1:{self.port}{path}")
            if not r.content.strip():
                return None
            try:
                return r.json()
            except ValueError:
                return r.text

    @asynccontextmanager
    async def ws_connect(self, url: str, **kw):
        async with websockets.connect(url, **kw) as ws:
            yield ws


class JailCdp:
    """CDP over the launcher: HTTP (/json/*) and WebSocket connections into the Chromium jail."""

    def __init__(self, jail_id: str, port: int = CDP_PORT) -> None:
        self.jail_id = jail_id
        self.port = port

    async def connect(self):
        """A raw stream socket to the CDP port inside the jail (`mrgr browser cdp` tunnels)."""
        return await jail_engines.connect_port(self.jail_id, self.port)

    async def http_json(self, method: str, path: str, timeout: float = 5.0):
        sock = await jail_engines.connect_port(self.jail_id, self.port)
        reader, writer = await asyncio.open_connection(sock=sock)
        try:
            writer.write(f"{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
            # Chrome's DevTools server keeps the connection open: read by Content-Length, not to EOF.
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout)
            length = 0
            for line in head.decode("latin-1").split("\r\n")[1:]:
                name, _, value = line.partition(":")
                if name.strip().lower() == "content-length":
                    length = int(value.strip() or 0)
            body = await asyncio.wait_for(reader.readexactly(length), timeout) if length else b""
        finally:
            writer.close()
        if not body.strip():
            return None
        try:
            return json.loads(body)
        except ValueError:
            return body.decode(errors="replace")  # e.g. /json/close answers "Target is closing"

    @asynccontextmanager
    async def ws_connect(self, url: str, **kw):
        sock = await jail_engines.connect_port(self.jail_id, self.port)
        async with websockets.connect(url, sock=sock, **kw) as ws:
            yield ws


class RemoteProc:
    """Chromium or ffmpeg inside the jail, as the process-like object BrowserSessionManager uses."""

    def __init__(self, jail: "BrowserJail", what: str, pid: int | None) -> None:
        self._jail = jail
        self.what = what
        self.pid = pid  # inside the jail's PID namespace (logging only)
        self.returncode: int | None = None
        self.error = ""  # the small ffmpeg's last output when it exited by itself
        self._done: asyncio.Future = asyncio.get_running_loop().create_future()

    async def wait(self) -> int:
        return await asyncio.shield(self._done)

    def terminate(self) -> None:
        if self.returncode is None:
            self._jail._spawn_task(self._jail._stop_proc(self))

    def _exited(self, code: int | None) -> None:
        if self.returncode is None:
            self.returncode = code if isinstance(code, int) else -1
        if not self._done.done():
            self._done.set_result(self.returncode)

    kill = terminate


class BrowserJail:
    """The jail + directory of one browser session, driven over the host's control socket."""

    def __init__(self, session_id: str, display_num: int) -> None:
        self.session_id = session_id
        self.safe_id = "".join(c if c.isalnum() or c in "-_." else "_" for c in session_id)[:80]
        self.display_num = display_num
        self.engine: IJailEngine | None = None
        self.dir: str | None = None
        self.proc: JailHandle | None = None
        self.cdp: JailCdp | None = None
        self.chromium: RemoteProc | None = None
        self.ffmpeg: RemoteProc | None = None
        self.small: RemoteProc | None = None  # the small video's ffmpeg
        # Which jail `localhost` means for this browser (set by the app layer: attached session).
        self.resolve_target: Callable[[], tuple[str | None, str]] = lambda: (None, "")
        self._router: asyncio.AbstractServer | None = None
        self._tunnels: set[asyncio.Task] = set()
        self._drains: list[asyncio.Task] = []
        self._tasks: set[asyncio.Task] = set()
        self._writer: asyncio.StreamWriter | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next_id = 0
        self._ready: asyncio.Future | None = None

    @property
    def jail_id(self) -> str | None:
        return self.proc.jail_id if self.proc is not None else None

    # ── lifecycle ────────────────────────────────────────────────────────────

    async def start(self) -> None:
        self.engine = await jail_engines.get_engine()
        root = self.engine.browser_root()
        os.makedirs(root, mode=0o700, exist_ok=True)
        self.dir = os.path.join(root, self.safe_id)
        shutil.rmtree(self.dir, ignore_errors=True)
        for sub in ("", "profile", "home"):
            os.makedirs(os.path.join(self.dir, sub), mode=0o700, exist_ok=True)
        self._router = await asyncio.start_unix_server(self._route, path=os.path.join(self.dir, "proxy.sock"))
        os.chmod(os.path.join(self.dir, "proxy.sock"), 0o600)

        open_net = policy.browser_net_open()
        # Fence + open: no network namespace, the jail shares the pod's loopback with other jails.
        pod_net = open_net and self.engine.name != "nsjail"
        cdp_port, proxy_port = _free_ports(2) if pod_net else (CDP_PORT, PROXY_PORT)
        host = (f'exec {_PYTHON} -I -m agent.infra.browser.host --dir "$0" --display {self.display_num} '
                f'--proxy-port {proxy_port} --cdp-port {cdp_port}')
        if self.engine.name != "nsjail" and not open_net:
            # Fence: the jail's only way out is Fence's proxy (HTTP_PROXY, set by Fence); "required"
            # makes the host refuse to start without it rather than connect directly.
            host += ' --egress-proxy "${HTTP_PROXY:-required}"'
        spec = JailSpec(jail_id=jail_engines.new_jail_id(f"browser-{self.safe_id}"), role="browser",
                        cwd=self.dir, argv=["/bin/sh", "-c", host, self.dir], env=self._env(),
                        browser_dir=self.dir, label=f"browser-{self.session_id}")
        try:
            out, stdin, self.proc = await self.engine.spawn(spec)
        except Exception as e:
            reason = await jail_engines.recheck(self.engine.name)
            if reason:
                raise RuntimeError(reason) from e
            if not isinstance(e, jail_engines.JailError):
                raise
            raise RuntimeError(f"can't start the browser jail ({self.engine.name}): {e}") from None
        stdin.close()
        self._drain(out, "host"), self._drain(self.proc.stderr, "host")
        self._spawn_task(self._watch_jail())

        ctl = os.path.join(self.dir, "control.sock")
        for _ in range(300):  # Xvfb + the X connection + the proxy come up first
            if os.path.exists(ctl):
                break
            if self.proc.returncode is not None:
                raise RuntimeError(await jail_engines.recheck(self.engine.name)
                                   or f"the browser jail exited early (code {self.proc.returncode})")
            await asyncio.sleep(0.05)
        else:
            raise RuntimeError("the browser jail didn't become ready in 15s")
        self._ready = asyncio.get_running_loop().create_future()
        reader, self._writer = await asyncio.open_unix_connection(ctl, limit=1 << 20)
        self._spawn_task(self._read(reader))
        await asyncio.wait_for(asyncio.shield(self._ready), 10)
        self.cdp = JailCdp(self.proc.jail_id, cdp_port)
        logger.info("browser: jail ready (session=%s engine=%s jail=%s display=:%d net=%s cdp=%d)",
                    self.session_id, self.engine.name, self.proc.jail_id, self.display_num,
                    "open" if open_net else "strict", cdp_port)

    # ── what BrowserSessionManager uses ──────────────────────────────────────

    async def start_chromium(self, flags: list[str]) -> RemoteProc:
        if self.chromium is not None:
            self.chromium._exited(-15)  # replaced; the host stops the old one first
        if self.engine is not None and self.engine.name != "nsjail":
            flags = [*flags, "--disable-dev-shm-usage"]  # Fence's /dev is minimal
        reply = await self._call("chromium_start", flags=list(flags))
        self.chromium = RemoteProc(self, "chromium", reply.get("pid"))
        logger.info("browser: chromium started in the jail (session=%s)", self.session_id)
        return self.chromium

    @traced(args=False)  # the URL may carry a signed query / credentials
    async def start_stream(self, url: str, width: int, height: int, framerate: int, bitrate: int) -> RemoteProc:
        if self.ffmpeg is not None:
            self.ffmpeg._exited(-15)
        reply = await self._call("stream_start", url=url, width=int(width), height=int(height),
                                 framerate=int(framerate), bitrate=int(bitrate))
        self.ffmpeg = RemoteProc(self, "ffmpeg", reply.get("pid"))
        return self.ffmpeg

    @traced(args=False)  # like start_stream
    async def start_small_stream(self, url: str, width: int, height: int) -> RemoteProc:
        # Known before the call: its exit event may come right behind the reply, and
        # stop_small_stream() ends it also when this call is cancelled or times out.
        proc = self.small = RemoteProc(self, "ffmpeg_small", None)
        reply = await self._call("small_start", timeout=5.0, url=url, width=int(width), height=int(height))
        proc.pid = reply.get("pid")
        return proc

    async def stop_small_stream(self) -> None:
        # Always sent: an ffmpeg that ended by itself leaves its forwarder. No reply is awaited.
        proc, self.small = self.small, None
        try:
            self._send({"op": "small_stop"})
        except RuntimeError as e:
            logger.debug("browser: stopping the small stream: %s", e)
        if proc is not None:
            proc._exited(-9)

    async def destroy(self) -> None:
        self.close_tunnels()
        if self._router is not None:
            self._router.close()
            self._router = None
        if self._writer is not None:
            self._writer.close()
            self._writer = None
        if self.proc is not None:
            if self.proc.returncode is None:
                self.proc.terminate()  # the host stops ffmpeg, Chromium, Xvfb
                try:
                    await asyncio.wait_for(self.proc.wait(), 5)
                except asyncio.TimeoutError:
                    pass
            self.proc.close()
        for p in (self.chromium, self.ffmpeg, self.small):
            if p is not None:
                p._exited(-15)
        for t in [*self._drains, *self._tasks]:
            t.cancel()
        self._fail_pending("the browser was closed")
        if self.dir is not None:
            await asyncio.to_thread(shutil.rmtree, self.dir, True)

    async def resize(self, width: int, height: int, refresh: int = 60) -> None:
        await self._call("resize", width=int(width), height=int(height), refresh=int(refresh))

    def mouse_move(self, x: int, y: int) -> None:
        self._input({"op": "move", "x": int(x), "y": int(y)})

    def mouse_button(self, js_button: int, pressed: bool) -> None:
        self._input({"op": "button", "button": int(js_button), "pressed": bool(pressed)})

    def scroll(self, dy: float, dx: float = 0) -> None:
        self._input({"op": "scroll", "dy": float(dy), "dx": float(dx)})

    def key(self, keysym: int, pressed: bool) -> None:
        self._input({"op": "key", "keysym": int(keysym), "pressed": bool(pressed)})

    def key_tap(self, keysym: int) -> None:
        self._input({"op": "key_tap", "keysym": int(keysym)})

    def close(self) -> None:
        """The injector interface; the jail itself is closed by destroy()."""

    # ── localhost routing ────────────────────────────────────────────────────

    def close_tunnels(self) -> None:
        for t in list(self._tunnels):
            t.cancel()
        self._tunnels.clear()

    async def _watch_jail(self) -> None:
        assert self.proc is not None
        code = await self.proc.wait()
        logger.info("browser: jail exited (session=%s code=%s)", self.session_id, code)
        for p in (self.chromium, self.ffmpeg, self.small):
            if p is not None:
                p._exited(code)
        self._fail_pending(f"the browser jail exited (code {code})")

    # ── control channel ──────────────────────────────────────────────────────

    def _spawn_task(self, coro) -> None:
        t = asyncio.ensure_future(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    def _fail_pending(self, why: str) -> None:
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(RuntimeError(why))
        self._pending.clear()
        if self._ready is not None and not self._ready.done():
            self._ready.set_exception(RuntimeError(why))

    async def _read(self, reader: asyncio.StreamReader) -> None:
        try:
            while line := await reader.readline():
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if msg.get("event") == "ready":
                    if self._ready is not None and not self._ready.done():
                        self._ready.set_result(True)
                elif msg.get("event") == "exit":
                    what = msg.get("what")
                    proc = self.chromium if what == "chromium" else self.ffmpeg if what == "ffmpeg" else None
                    if what == "ffmpeg_small" and self.small is not None:
                        self.small.error = str(msg.get("error") or "")[:300]
                        self.small._exited(msg.get("code"))  # reported by who started it
                    if proc is not None:
                        logger.info("browser: %s exited in the jail (session=%s code=%s)",
                                    what, self.session_id, msg.get("code"))
                        proc._exited(msg.get("code"))
                elif isinstance(msg.get("id"), int):
                    fut = self._pending.pop(msg["id"], None)
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
        except (ConnectionError, ValueError, asyncio.IncompleteReadError):
            pass
        self._fail_pending("the browser jail's control channel closed")

    def _send(self, obj: dict) -> None:
        if self._writer is None or self._writer.is_closing():
            raise RuntimeError("the browser jail isn't running")
        self._writer.write((json.dumps(obj) + "\n").encode())

    async def _call(self, op: str, timeout: float = 20.0, **args) -> dict:
        self._next_id += 1
        rid = self._next_id
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self._send({"id": rid, "op": op, **args})
        try:
            reply = await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(rid, None)
        if not reply.get("ok"):
            raise RuntimeError(f"browser jail: {op} failed: {str(reply.get('error'))[:300]}")
        return reply

    async def _stop_proc(self, proc: RemoteProc) -> None:
        try:
            await self._call({"chromium": "chromium_stop", "ffmpeg_small": "small_stop"}.get(proc.what, "stream_stop"))
        except RuntimeError as e:
            logger.debug("browser: stopping %s: %s", proc.what, e)
        proc._exited(-15)

    # Input (the app layer's injector): fire-and-forget, the host coalesces mouse moves.
    def _input(self, obj: dict) -> None:
        try:
            self._send(obj)
        except RuntimeError:
            pass

    async def _route(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        if task:
            self._tunnels.add(task)
        try:
            head = await read_head(reader)
            method, _v, host, port, path = parse_target(head)
            jail_id, label = self.resolve_target()
            if not jail_id:
                return self._error(writer, 502, "This browser isn't attached to an agent session.",
                                   f"localhost:{port} means the localhost of an agent session. Run any "
                                   "`mrgr browser …` command from the session (it attaches automatically) "
                                   "or attach it in the browser panel.")
            try:
                # The attached session's jail, whichever engine runs it (nsjail or fence).
                sock = await jail_engines.connect_port(jail_id, port)
            except (jail_engines.JailError, OSError) as e:
                return self._error(writer, 502, f"Nothing reachable on localhost:{port} in {label}.", str(e))
            ur, uw = await asyncio.open_connection(sock=sock)
            if method.upper() == "CONNECT":
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
            else:
                uw.write(origin_form(head, path))
                await uw.drain()
            await splice(reader, writer, ur, uw)
        except asyncio.CancelledError:
            writer.close()
        except Exception as e:  # noqa: BLE001
            logger.debug("browser: localhost route failed: %s", e)
            writer.close()
        finally:
            if task:
                self._tunnels.discard(task)

    @staticmethod
    def _error(writer: asyncio.StreamWriter, code: int, title: str, detail: str) -> None:
        import html
        body = (f"<!doctype html><title>{html.escape(title)}</title><body style='font-family:sans-serif;padding:2em'>"
                f"<h2>{html.escape(title)}</h2><p>{html.escape(detail)}</p></body>").encode()
        writer.write(f"HTTP/1.1 {code} Bad Gateway\r\nContent-Type: text/html; charset=utf-8\r\n"
                     f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
        writer.close()

    # ── helpers ──────────────────────────────────────────────────────────────

    def _env(self) -> dict[str, str]:
        assert self.dir is not None
        return {"PATH": _PATH, "HOME": os.path.join(self.dir, "home"), "LANG": "C.UTF-8"}

    def _drain(self, stream: asyncio.StreamReader | None, what: str) -> None:
        if stream is None:
            return

        async def run() -> None:
            try:
                async for raw in stream:
                    line = raw.decode(errors="replace").rstrip()
                    if line:
                        logger.debug("browser[%s %s]: %s", what, self.session_id, line[:500])
            except Exception:
                pass

        self._drains.append(asyncio.create_task(run()))
