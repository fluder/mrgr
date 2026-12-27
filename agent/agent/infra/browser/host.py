"""
Browser host: the control process inside a browser's jail. One jail per browser session
holds everything the browser needs:

    python3 -I -m agent.infra.browser.host --dir <browser dir> --display N --proxy-port P \
        [--cdp-port C] [--egress-proxy http://host:port]

- **Xvfb** ``:N`` on a unix socket in the jail's private /tmp (no TCP, no abstract socket), so
  only processes in this jail reach the display.
- **Chromium** (started, restarted and stopped on request) with CDP on 127.0.0.1:C (9222) inside
  the jail's network namespace (the pod's, for an open-network Fence jail) (mrgr-agent reaches it with ``connect_port``), and the forward proxy
  of agent.infra.browser.jail_proxy, which runs here, in-process.
- **ffmpeg** (on request): x11grab → RTSP to mediamtx. It publishes to a local forwarder, which
  goes out like the browser: through ``--egress-proxy`` (Fence: Fence's proxy → mrgr-agent's
  egress proxy) or directly (nsjail: the jail's own network).
- a second, **small ffmpeg** (on request) for the small video, with a forwarder of its own.
- **resize** (RandR: size and refresh rate) and **input** (XTEST) over one X connection that
  stays open: a mode created by a client that exits is gone again, so ``xrandr --newmode`` in a
  subprocess never worked.

mrgr-agent talks to it over ``<dir>/control.sock`` (created once everything above is ready), one
JSON object per line:

    → {"id": 1, "op": "chromium_start", "flags": [...]}        ← {"id": 1, "ok": true}
    → {"op": "move", "x": 10, "y": 20}                         (input: no id, no reply)
    ← {"event": "exit", "what": "chromium" | "ffmpeg", "code": 0}
    ← {"event": "exit", "what": "ffmpeg_small", "code": 1, "error": "..."}

mrgr-agent treats everything coming back as untrusted (Chromium shares this jail). Speaks no X
to anyone outside the jail. At module level it imports only the stdlib and the stdlib-only
agent.infra.xsession.x11 (``ffmpeg_argv``, ``cvt_modeline``, shared with unjailed X sessions).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import subprocess
import sys

logger = logging.getLogger("browser_host")

CDP_PORT = 9222
_MAX_LINE = 1 << 20


# ── shared with mrgr-agent (unjailed X sessions) ─────────────────────────────

from agent.infra.xsession.x11 import (  # noqa: E402,F401  (re-exported)
    RandR, cvt_modeline, ffmpeg_argv, relay_stderr, small_ffmpeg_argv, stderr_tail)


def _split_url(url: str, default_port: int) -> tuple[str, str, int, str]:
    """scheme://host[:port]/rest → (scheme, host, port, rest)."""
    scheme, _, rest = url.partition("://")
    hostport, slash, path = rest.partition("/")
    host, sep, port = hostport.rpartition(":")
    if not sep or not port.isdigit():
        host, port = hostport, str(default_port)
    return scheme, host.strip("[]"), int(port), slash + path


# ── inside the jail ──────────────────────────────────────────────────────────

class Host:
    def __init__(self, ns: argparse.Namespace) -> None:
        self.dir = ns.dir
        self.n = ns.display
        self.display = f":{ns.display}"
        self.proxy_port = ns.proxy_port
        self.cdp_port = ns.cdp_port
        self.egress = ns.egress_proxy or None
        self.xvfb: asyncio.subprocess.Process | None = None
        self.chromium: asyncio.subprocess.Process | None = None
        self.ffmpeg: asyncio.subprocess.Process | None = None
        self.forwarder: asyncio.AbstractServer | None = None
        self.small: asyncio.subprocess.Process | None = None  # the small video's ffmpeg
        self.small_forwarder: asyncio.AbstractServer | None = None
        self.injector = None
        self.randr: RandR | None = None  # keeps its X connection open; used from one thread
        self._writer: asyncio.StreamWriter | None = None
        self._env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": os.path.join(self.dir, "home"),
                     "LANG": "C.UTF-8", "DISPLAY": self.display}

    # ── startup ──────────────────────────────────────────────────────────────

    async def start(self) -> None:
        os.makedirs("/tmp/.X11-unix", exist_ok=True)
        try:
            os.chmod("/tmp/.X11-unix", 0o1777)
        except OSError:
            pass
        self.xvfb = await asyncio.create_subprocess_exec(
            "/usr/bin/Xvfb", self.display, "-screen", "0", "1920x1080x24", "-ac",
            "-nolisten", "tcp", "-nolisten", "local", env=self._env, stdin=subprocess.DEVNULL)
        sock = f"/tmp/.X11-unix/X{self.n}"
        for _ in range(200):
            if os.path.exists(sock):
                break
            if self.xvfb.returncode is not None:
                raise SystemExit(f"browser host: Xvfb exited early (code {self.xvfb.returncode})")
            await asyncio.sleep(0.05)
        else:
            raise SystemExit("browser host: Xvfb didn't create its socket in 10s")
        self.randr = RandR(self.display, self._env)
        self.randr.connect()
        from agent.infra.browser.input import InputInjector
        self.injector = InputInjector(self.display)

        from agent.infra.browser.jail_proxy import Proxy
        await asyncio.start_server(Proxy(os.path.join(self.dir, "proxy.sock"), self.egress).handle,
                                   "127.0.0.1", self.proxy_port, limit=64 * 1024)
        ctl = os.path.join(self.dir, "control.sock")
        try:
            os.unlink(ctl)
        except FileNotFoundError:
            pass
        await asyncio.start_unix_server(self._control, path=ctl, limit=_MAX_LINE)
        os.chmod(ctl, 0o600)
        asyncio.get_running_loop().create_task(self._watch(self.xvfb, "xvfb"))
        logger.info("browser host ready: display %s, proxy 127.0.0.1:%d, egress %s",
                    self.display, self.proxy_port, self.egress or "direct")

    async def _watch(self, proc: asyncio.subprocess.Process, what: str) -> None:
        code = await proc.wait()
        if what == "xvfb":
            logger.error("browser host: Xvfb exited (code %s); stopping", code)
            os.kill(os.getpid(), signal.SIGTERM)
            return
        current = self.chromium if what == "chromium" else self.ffmpeg
        if current is proc:  # not a process we already replaced
            self._event({"event": "exit", "what": what, "code": code})

    async def _watch_small(self, proc: asyncio.subprocess.Process, url: str) -> None:
        error = await stderr_tail(proc.stderr, url)
        code = await proc.wait()
        if self.small is proc:  # not stopped or replaced
            self._event({"event": "exit", "what": "ffmpeg_small", "code": code, "error": error})

    # ── control channel ──────────────────────────────────────────────────────

    def _event(self, obj: dict) -> None:
        if self._writer is not None and not self._writer.is_closing():
            self._writer.write((json.dumps(obj) + "\n").encode())

    async def _control(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._writer is not None:
            self._writer.close()  # one controller at a time: the newest wins
        self._writer = writer
        self._event({"event": "ready"})
        try:
            while line := await reader.readline():
                try:
                    msg = json.loads(line)
                    op = msg.get("op")
                except ValueError:
                    continue
                rid = msg.get("id")
                if op in ("move", "button", "scroll", "key", "key_tap"):
                    self._input(op, msg)
                    continue
                try:
                    result = await self._op(op, msg)
                    reply = {"id": rid, "ok": True, **(result or {})}
                except Exception as e:  # noqa: BLE001
                    logger.warning("browser host: %s failed: %s", op, e)
                    reply = {"id": rid, "ok": False, "error": str(e)[:500]}
                if rid is not None:
                    self._event(reply)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if self._writer is writer:
                self._writer = None

    def _input(self, op: str, m: dict) -> None:
        inj = self.injector
        try:
            if op == "move":
                inj.mouse_move(int(m["x"]), int(m["y"]))
            elif op == "button":
                inj.mouse_button(int(m["button"]), bool(m["pressed"]))
            elif op == "scroll":
                inj.scroll(float(m["dy"]), float(m.get("dx", 0)))
            elif op == "key":
                inj.key(int(m["keysym"]), bool(m["pressed"]))
            elif op == "key_tap":
                inj.key_tap(int(m["keysym"]))
        except (KeyError, TypeError, ValueError):
            pass

    async def _op(self, op: str, m: dict) -> dict | None:
        if op == "chromium_start":
            flags = [str(f) for f in m.get("flags") or []]
            await self._stop(self.chromium)
            argv = [
                "/usr/bin/chromium", *flags,
                f"--user-data-dir={os.path.join(self.dir, 'profile')}",
                f"--remote-debugging-port={self.cdp_port}", "--remote-debugging-address=127.0.0.1",
                f"--proxy-server=http://127.0.0.1:{self.proxy_port}", "--proxy-bypass-list=<-loopback>",
            ]
            self.chromium = await asyncio.create_subprocess_exec(*argv, env=self._env, stdin=subprocess.DEVNULL)
            asyncio.get_running_loop().create_task(self._watch(self.chromium, "chromium"))
            return {"pid": self.chromium.pid}
        if op == "chromium_stop":
            proc, self.chromium = self.chromium, None
            await self._stop(proc)
            return None
        if op == "resize":
            await asyncio.get_running_loop().run_in_executor(
                None, self._resize, int(m["width"]), int(m["height"]), int(m.get("refresh") or 60))
            return None
        if op == "stream_start":
            await self._stop(self.ffmpeg)
            url = await self._rtsp_via_forwarder(str(m["url"]))
            argv = ffmpeg_argv(self.display, int(m["width"]), int(m["height"]), int(m["framerate"]),
                               int(m["bitrate"]), url)
            self.ffmpeg = await asyncio.create_subprocess_exec(*argv, env=self._env, stdin=subprocess.DEVNULL,
                                                               stderr=subprocess.PIPE)
            asyncio.get_running_loop().create_task(self._watch(self.ffmpeg, "ffmpeg"))
            asyncio.get_running_loop().create_task(
                relay_stderr(self.ffmpeg.stderr, url, lambda line: logger.warning("ffmpeg: %s", line)))
            return {"pid": self.ffmpeg.pid}
        if op == "stream_stop":
            proc, self.ffmpeg = self.ffmpeg, None
            await self._stop(proc)
            return None
        if op == "small_start":
            self._kill_small()
            url = await self._rtsp_via_forwarder(str(m["url"]), "small_forwarder")
            argv = small_ffmpeg_argv(self.display, int(m["width"]), int(m["height"]), url)
            self.small = await asyncio.create_subprocess_exec(*argv, env=self._env, stdin=subprocess.DEVNULL,
                                                              stderr=subprocess.PIPE)
            asyncio.get_running_loop().create_task(self._watch_small(self.small, url))
            return {"pid": self.small.pid}
        if op == "small_stop":
            self._kill_small()
            return None
        raise ValueError(f"unknown op {op!r}")

    def _kill_small(self) -> None:
        """End the small ffmpeg without waiting: ops run one after the other, the input too.
        _watch_small reaps it."""
        proc, self.small = self.small, None
        if proc is not None and proc.returncode is None:
            proc.kill()
        if self.small_forwarder is not None:
            self.small_forwarder.close()
            self.small_forwarder = None

    @staticmethod
    async def _stop(proc: asyncio.subprocess.Process | None) -> None:
        if proc is None or proc.returncode is not None:
            return
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 3)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()

    # ── resize ───────────────────────────────────────────────────────────────

    def _resize(self, width: int, height: int, refresh: int) -> None:
        self.randr.resize(width, height, refresh)
        logger.info("browser host: display set to %dx%d @ %d Hz", width, height, refresh)

    # ── RTSP out ─────────────────────────────────────────────────────────────

    async def _rtsp_via_forwarder(self, url: str, name: str = "forwarder") -> str:
        """A local TCP forwarder to the RTSP server (through the egress proxy if there is one), kept
        as ``self.<name>``; returns ``url`` pointing at it."""
        userinfo, at, _ = url.partition("://")[2].partition("/")[0].rpartition("@")
        scheme, host, port, rest = _split_url(url.replace(userinfo + at, "", 1), 554)
        if scheme.lower() != "rtsp":
            raise ValueError("stream url must be rtsp://")
        old = getattr(self, name)
        if old is not None:
            old.close()
        egress = self.egress

        async def forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            from agent.infra.browser.jail_proxy import splice, split_host_port
            try:
                if egress:
                    ph, pp = split_host_port(egress.split("://", 1)[-1].split("/", 1)[0], 80)
                    ur, uw = await asyncio.wait_for(asyncio.open_connection(ph, pp), 15)
                    uw.write(f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode())
                    await uw.drain()
                    head = await asyncio.wait_for(ur.readuntil(b"\r\n\r\n"), 15)
                    if b" 200" not in head.split(b"\r\n", 1)[0]:
                        raise ConnectionError(head.split(b"\r\n", 1)[0].decode(errors="replace"))
                else:
                    ur, uw = await asyncio.wait_for(asyncio.open_connection(host, port), 15)
            except Exception as e:  # noqa: BLE001
                logger.warning("browser host: rtsp forward to %s:%d failed: %s", host, port, e)
                writer.close()
                return
            await splice(reader, writer, ur, uw)

        server = await asyncio.start_server(forward, "127.0.0.1", 0)
        setattr(self, name, server)
        fport = server.sockets[0].getsockname()[1]
        return f"rtsp://{userinfo}{at}127.0.0.1:{fport}{rest}"


async def _main(ns: argparse.Namespace) -> None:
    host = Host(ns)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await host.start()
    await stop.wait()
    host._kill_small()
    for proc in (host.ffmpeg, host.chromium, host.xvfb):
        await Host._stop(proc)


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser(prog="agent.infra.browser.host")
    p.add_argument("--dir", required=True)
    p.add_argument("--display", type=int, required=True)
    p.add_argument("--proxy-port", type=int, default=8899)
    p.add_argument("--cdp-port", type=int, default=CDP_PORT)
    p.add_argument("--egress-proxy", default="")
    ns = p.parse_args()
    if ns.egress_proxy == "required":
        raise SystemExit("browser host: --egress-proxy is required here but empty (no HTTP_PROXY in the jail)")
    asyncio.run(_main(ns))


if __name__ == "__main__":
    main()
