"""
mrgr-agent's side of the jail launcher (agent.infra.jail.daemon).

``spawn()`` starts a command in a jail and returns asyncio streams plus a process-like
``JailProcess`` (``wait``, ``returncode``, ``stderr``, ``terminate``, ``kill``), so callers treat it
like an ``asyncio.subprocess.Process``. The process's lifetime is tied to the launcher connection:
closing it kills the jail.

``connect_port()`` returns a socket connected to 127.0.0.1:<port> inside a running jail.
``available()`` says whether the launcher answers. Engine selection lives in
agent.infra.engines.jail (``MRGR_JAIL_ENGINE``); this module is the nsjail engine's transport.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import socket
import uuid

logger = logging.getLogger(__name__)

SOCKET_PATH = os.getenv("MRGR_JAILD_SOCKET", "/run/mrgr/jaild.sock")
_CONNECT_TIMEOUT = 20.0  # the launcher may still be starting when mrgr-agent comes up


def available() -> bool:
    """Whether the root launcher is up (the nsjail engine's probe)."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(1.0)
        try:
            s.connect(SOCKET_PATH)
        except OSError:
            return False
    return True


class JailError(RuntimeError):
    pass


async def _open() -> socket.socket:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _CONNECT_TIMEOUT
    while True:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.setblocking(False)
        try:
            await loop.sock_connect(s, SOCKET_PATH)
            return s
        except (FileNotFoundError, ConnectionRefusedError):
            s.close()
            if loop.time() > deadline:
                raise JailError(f"jail launcher not reachable at {SOCKET_PATH}")
            await asyncio.sleep(0.5)


async def _send(sock: socket.socket, obj: dict, fds: list[int] | None = None) -> None:
    data = (json.dumps(obj) + "\n").encode()
    loop = asyncio.get_running_loop()
    if fds:
        # One small message: SCM_RIGHTS goes with the first byte; blocking briefly is fine.
        sock.setblocking(True)
        try:
            socket.send_fds(sock, [data], fds)
        finally:
            sock.setblocking(False)
    else:
        await loop.sock_sendall(sock, data)


class _LineReader:
    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._buf = b""

    async def read(self, *, with_fds: bool = False) -> tuple[dict | None, list[int]]:
        loop = asyncio.get_running_loop()
        fds: list[int] = []
        while b"\n" not in self._buf:
            if with_fds:
                fut = loop.create_future()

                def ready() -> None:
                    try:
                        data, got, _f, _a = socket.recv_fds(self._sock, 65536, 4)
                    except BlockingIOError:
                        return
                    except Exception as e:  # noqa: BLE001
                        loop.remove_reader(self._sock.fileno())
                        fut.set_exception(e)
                        return
                    loop.remove_reader(self._sock.fileno())
                    fut.set_result((data, got))

                loop.add_reader(self._sock.fileno(), ready)
                try:
                    data, got = await fut
                finally:
                    loop.remove_reader(self._sock.fileno())
                fds.extend(got)
            else:
                data = await loop.sock_recv(self._sock, 65536)
            if not data:
                return None, fds
            self._buf += data
        line, self._buf = self._buf.split(b"\n", 1)
        return json.loads(line), fds


class JailProcess:
    """Looks enough like asyncio.subprocess.Process for the ACP engine."""

    def __init__(self, sock: socket.socket, reader: _LineReader, info: dict, stderr: asyncio.StreamReader | None) -> None:
        self._sock = sock
        self._reader = reader
        self.jail_id: str = info["jail_id"]
        self.cgroup: str | None = info.get("cgroup")
        self.pid: int = info.get("pid") or 0
        self.returncode: int | None = None
        self.stderr = stderr
        self._done = asyncio.get_running_loop().create_future()
        self._task = asyncio.create_task(self._watch())

    async def wait(self) -> int:
        return await asyncio.shield(self._done)

    def send_signal(self, sig: int) -> None:
        if self.returncode is None:
            asyncio.ensure_future(self._signal(sig))

    def terminate(self) -> None:
        self.send_signal(signal.SIGTERM)

    def kill(self) -> None:
        # The launcher kills the whole jail when the connection closes.
        self.close()

    def close(self) -> None:
        # Closing the launcher connection kills the jail; resolve wait() ourselves, because the
        # watcher's pending recv on a closed socket may never return.
        try:
            self._sock.close()
        except OSError:
            pass
        if not self._done.done():
            self._task.cancel()
            if self.returncode is None:
                self.returncode = -9
            self._done.set_result(self.returncode)

    async def _watch(self) -> None:
        code = -1
        try:
            while True:
                msg, _ = await self._reader.read()
                if msg is None:
                    break
                if "exit" in msg:
                    code = int(msg["exit"])
                    break
        except (OSError, ValueError):
            pass
        self.returncode = code
        if not self._done.done():
            self._done.set_result(code)

    async def _signal(self, sig: int) -> None:
        try:
            await _send(self._sock, {"signal": int(sig)})
        except OSError:
            pass


def _pipe_stream_reader(fd: int, limit: int) -> tuple[asyncio.StreamReader, object]:
    reader = asyncio.StreamReader(limit=limit)
    return reader, asyncio.StreamReaderProtocol(reader)


async def spawn(
    argv: list[str], *, cwd: str, env: dict[str, str], home: str | None = None,
    rpc_socket: str | None = None, name: str = "agent", limit: int = 2 ** 16, browser_dir: str | None = None,
    opener_dir: str | None = None, jail_id: str | None = None, hidden: list[str] | None = None,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, JailProcess]:
    """Start ``argv`` in a new jail; returns (stdout reader, stdin writer, process)."""
    loop = asyncio.get_running_loop()
    in_r, in_w = os.pipe()
    out_r, out_w = os.pipe()
    err_r, err_w = os.pipe()
    child_ends = [in_r, out_w, err_w]
    sock = await _open()
    jail_id = jail_id or f"{''.join(c if c.isalnum() or c in '-_.' else '_' for c in name)[:60]}-{uuid.uuid4().hex[:8]}"
    try:
        await _send(sock, {
            "op": "run", "jail_id": jail_id, "cwd": cwd, "home": home, "argv": argv, "env": env,
            "rpc_socket": rpc_socket, "browser_dir": browser_dir, "opener_dir": opener_dir,
            "hidden": list(hidden or []),
        }, child_ends)
    finally:
        for fd in child_ends:
            os.close(fd)
    reader = _LineReader(sock)
    try:
        info, _ = await reader.read()
    except BaseException:
        for fd in (in_w, out_r, err_r):
            os.close(fd)
        sock.close()
        raise
    if not info or not info.get("ok"):
        for fd in (in_w, out_r, err_r):
            os.close(fd)
        sock.close()
        raise JailError((info or {}).get("error") or "jail launcher closed the connection")

    stdout = asyncio.StreamReader(limit=limit)
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(stdout), os.fdopen(out_r, "rb", 0))
    stderr = asyncio.StreamReader(limit=limit)
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(stderr), os.fdopen(err_r, "rb", 0))
    w_transport, w_protocol = await loop.connect_write_pipe(asyncio.streams.FlowControlMixin, os.fdopen(in_w, "wb", 0))
    stdin = asyncio.StreamWriter(w_transport, w_protocol, None, loop)
    proc = JailProcess(sock, reader, info, stderr)
    return stdout, stdin, proc


async def run_with_fds(
    argv: list[str], fds: tuple[int, int, int], *, cwd: str, env: dict[str, str], home: str | None = None,
    opener_dir: str | None = None, tty: bool = False, name: str = "term", jail_id: str | None = None,
) -> JailProcess:
    """Start ``argv`` in a new jail on the given stdio fds (e.g. a terminal's pty)."""
    sock = await _open()
    jail_id = jail_id or f"{''.join(c if c.isalnum() or c in '-_.' else '_' for c in name)[:60]}-{uuid.uuid4().hex[:8]}"
    await _send(sock, {
        "op": "run", "jail_id": jail_id, "cwd": cwd, "home": home, "argv": argv, "env": env,
        "opener_dir": opener_dir, "tty": tty,
    }, list(fds))
    reader = _LineReader(sock)
    info, _ = await reader.read()
    if not info or not info.get("ok"):
        sock.close()
        raise JailError((info or {}).get("error") or "jail launcher closed the connection")
    return JailProcess(sock, reader, info, None)


async def enter_with_fds(jail_id: str, fds: tuple[int, int, int], *, label: str | None = None) -> JailProcess:
    """Interactive shell inside the running jail ``jail_id`` on the given pty (user inspection)."""
    sock = await _open()
    await _send(sock, {"op": "enter", "jail_id": jail_id, "label": label}, list(fds))
    reader = _LineReader(sock)
    info, _ = await reader.read()
    if not info or not info.get("ok"):
        sock.close()
        raise JailError((info or {}).get("error") or "jail launcher closed the connection")
    return JailProcess(sock, reader, info, None)


async def connect_port(jail_id: str, port: int) -> socket.socket:
    """A connected socket to 127.0.0.1:<port> inside the jail (non-blocking)."""
    sock = await _open()
    try:
        await _send(sock, {"op": "connect", "jail_id": jail_id, "port": int(port)})
        msg, fds = await _LineReader(sock).read(with_fds=True)
    finally:
        sock.close()
    if not msg or not msg.get("ok") or not fds:
        for fd in fds:
            os.close(fd)
        raise JailError((msg or {}).get("error") or "connect failed")
    s = socket.socket(fileno=fds[0])
    for fd in fds[1:]:
        os.close(fd)
    s.setblocking(False)
    return s
