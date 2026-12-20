"""
Egress proxy for jails.

Fence's own proxy only filters by domain and dials allowed hosts directly, with no check of the
resolved address. So Fence jails run with an empty allowlist and ``defaultAction: "proxy"``: every
request goes to this upstream HTTP proxy, which allows any domain but refuses any destination
that isn't a public (global) address *after resolving*: private ranges, loopback, link-local
and cloud metadata, the pod network, cluster services, CGNAT. It connects to the vetted IP
itself, so DNS rebinding between check and connect can't redirect it.

One per process, on an ephemeral 127.0.0.1 port; started lazily by the Fence engine.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import socket

logger = logging.getLogger(__name__)

_MAX_HEAD = 64 * 1024
_server: asyncio.AbstractServer | None = None
_port: int | None = None
_lock = asyncio.Lock()


def allowed_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


async def _resolve(host: str, port: int) -> list[tuple]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [i for i in infos if allowed_ip(i[4][0])]


def _split(hostport: str, default: int) -> tuple[str, int]:
    if hostport.startswith("["):
        host, _, rest = hostport[1:].partition("]")
        return host, int(rest[1:]) if rest.startswith(":") else default
    host, sep, port = hostport.rpartition(":")
    if sep and port.isdigit():
        return host, int(port)
    return hostport, default


async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        try:
            w.write_eof()
        except (OSError, RuntimeError):
            w.close()


def _close_headers(rest: bytes) -> bytes:
    """The header block (after the request line) with hop-by-hop headers → ``Connection: close``."""
    keep = [line for line in rest.decode("latin-1").split("\r\n") if line and line.split(":", 1)[0].strip().lower()
            not in ("connection", "proxy-connection", "keep-alive", "proxy-authorization")]
    return ("\r\n".join([*keep, "Connection: close"]) + "\r\n\r\n").encode("latin-1")


def _reply(writer: asyncio.StreamWriter, code: int, reason: str) -> None:
    body = (reason + "\n").encode()
    writer.write(f"HTTP/1.1 {code} {reason}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
                 f"Connection: close\r\n\r\n".encode() + body)
    writer.close()


async def _open(host: str, port: int):
    infos = await _resolve(host, port)
    if not infos:
        raise PermissionError(f"{host} doesn't resolve to a public address")
    last: Exception | None = None
    for family, _t, _p, _c, addr in infos:
        try:
            return await asyncio.wait_for(asyncio.open_connection(addr[0], addr[1], family=family), 10)
        except (OSError, asyncio.TimeoutError) as e:
            last = e
    raise ConnectionError(str(last) if last else "connect failed")


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, OSError):
        writer.close()
        return
    if len(head) > _MAX_HEAD:
        return _reply(writer, 431, "Request Header Fields Too Large")
    first, _, rest = head.partition(b"\r\n")
    try:
        method, target, version = first.decode("latin-1").split(" ", 2)
    except ValueError:
        return _reply(writer, 400, "Bad Request")
    try:
        if method.upper() == "CONNECT":
            host, port = _split(target, 443)
            ur, uw = await _open(host, port)
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
        else:
            if not target.lower().startswith("http://"):
                return _reply(writer, 400, "Bad Request")
            hostport, _, path = target[7:].partition("/")
            host, port = _split(hostport, 80)
            ur, uw = await _open(host, port)
            # One request per connection: a client reusing this connection for another host
            # (Fence's proxy pools upstream connections) must not land on this origin.
            uw.write(f"{method} /{path} {version}\r\n".encode("latin-1") + _close_headers(rest))
            await uw.drain()
    except PermissionError as e:
        logger.info("jail egress: refused %s %s: %s", method, target, e)
        return _reply(writer, 403, "Forbidden: destination is not a public address")
    except (OSError, ConnectionError, asyncio.TimeoutError) as e:
        return _reply(writer, 502, f"Bad Gateway: {e}")
    await asyncio.gather(_pipe(reader, uw), _pipe(ur, writer))
    uw.close()
    writer.close()


async def ensure() -> int:
    """Start the proxy in this process if needed; returns its port on 127.0.0.1."""
    global _server, _port
    async with _lock:
        if _server is None:
            _server = await asyncio.start_server(_handle, "127.0.0.1", 0, limit=_MAX_HEAD)
            _port = _server.sockets[0].getsockname()[1]
            logger.info("jail egress proxy on 127.0.0.1:%d", _port)
        assert _port is not None
        return _port
