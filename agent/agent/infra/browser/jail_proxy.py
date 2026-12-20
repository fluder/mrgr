"""
Forward proxy inside a browser jail (``python3 -I -m agent.infra.browser.jail_proxy``).

Chromium is started with ``--proxy-server=http://127.0.0.1:<port>`` and
``--proxy-bypass-list=<-loopback>``, so every request, localhost included, comes here:

- **loopback targets** (localhost, 127.0.0.0/8, ::1) go over the Unix socket ``--upstream`` to
  mrgr-agent, which routes them to the localhost of the agent session the browser is attached to;
- **everything else** goes out directly from the browser jail (nsjail: NAT to the internet), or,
  with ``--egress-proxy http://host:port`` (Fence: the jail has no network of its own), through
  that HTTP proxy: Fence's, which chains to mrgr-agent's egress proxy (public addresses only).

HTTP is forwarded one request per connection (``Connection: close``), and CONNECT (HTTPS,
WebSockets) is a plain tunnel. Stdlib only: it runs from the read-only /opt inside the jail.
"""

import argparse
import asyncio
import ipaddress
import logging

logger = logging.getLogger("jail_proxy")

_MAX_HEAD = 64 * 1024


def is_loopback(host: str) -> bool:
    host = host.strip("[]").lower()
    if host in ("localhost", "localhost.", "ip6-localhost") or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def split_host_port(hostport: str, default: int) -> tuple[str, int]:
    if hostport.startswith("["):
        host, _, rest = hostport[1:].partition("]")
        return host, int(rest[1:]) if rest.startswith(":") else default
    host, sep, port = hostport.rpartition(":")
    if sep and port.isdigit() and host:
        return host, int(port)
    return hostport, default


async def read_head(reader: asyncio.StreamReader) -> bytes:
    head = await reader.readuntil(b"\r\n\r\n")
    if len(head) > _MAX_HEAD:
        raise ValueError("request head too large")
    return head


def parse_target(head: bytes) -> tuple[str, str, str, int, str]:
    """→ (method, version, host, port, origin-form path) for CONNECT or absolute-form requests."""
    first = head.split(b"\r\n", 1)[0].decode("latin-1")
    method, target, version = first.split(" ", 2)
    if method.upper() == "CONNECT":
        host, port = split_host_port(target, 443)
        return method, version, host, port, ""
    if "://" not in target:
        raise ValueError("expected an absolute URL")
    scheme, rest = target.split("://", 1)
    hostport, slash, path = rest.partition("/")
    host, port = split_host_port(hostport, 443 if scheme.lower() == "https" else 80)
    return method, version, host, port, "/" + path if slash else "/"


def origin_form(head: bytes, path: str | None) -> bytes:
    """Absolute-form request → origin-form (``path`` None: keep the target, for an upstream
    proxy), one request per connection."""
    lines = head.decode("latin-1").split("\r\n")
    method, target, version = lines[0].split(" ", 2)
    out = [f"{method} {target if path is None else path} {version}"]
    for line in lines[1:]:
        if not line:
            continue
        name = line.split(":", 1)[0].strip().lower()
        if name in ("proxy-connection", "connection", "keep-alive", "proxy-authorization"):
            continue
        out.append(line)
    out.append("Connection: close")
    return ("\r\n".join(out) + "\r\n\r\n").encode("latin-1")


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            writer.close()
        except Exception:
            pass


async def splice(r1, w1, r2, w2) -> None:
    await asyncio.gather(pipe(r1, w2), pipe(r2, w1), return_exceptions=True)


class Proxy:
    def __init__(self, upstream: str, egress_proxy: str | None = None) -> None:
        self.upstream = upstream
        self.egress: tuple[str, int] | None = None
        if egress_proxy:
            hostport = egress_proxy.split("://", 1)[-1].split("/", 1)[0]
            self.egress = split_host_port(hostport, 80)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await read_head(reader)
            method, _version, host, port, path = parse_target(head)
        except Exception:
            writer.write(b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            writer.close()
            return
        try:
            if is_loopback(host):
                # mrgr-agent picks the attached session; it gets the original head and answers itself.
                ur, uw = await asyncio.open_unix_connection(self.upstream)
                uw.write(head)
                await uw.drain()
                await splice(reader, writer, ur, uw)
                return
            if self.egress is not None:
                ur, uw = await asyncio.wait_for(asyncio.open_connection(*self.egress), 15)
                # The proxy answers CONNECT itself; plain HTTP stays absolute-form, one per connection.
                uw.write(head if method.upper() == "CONNECT" else origin_form(head, None))
                await uw.drain()
                await splice(reader, writer, ur, uw)
                return
            ur, uw = await asyncio.wait_for(asyncio.open_connection(host, port), 15)
        except Exception as e:
            body = f"mrgr browser proxy: can't reach {host}:{port}: {e}".encode()
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Type: text/plain\r\n"
                         + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            writer.close()
            return
        if method.upper() == "CONNECT":
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
        else:
            uw.write(origin_form(head, path))
            await uw.drain()
        await splice(reader, writer, ur, uw)


async def _main(port: int, upstream: str, egress_proxy: str | None) -> None:
    server = await asyncio.start_server(Proxy(upstream, egress_proxy).handle, "127.0.0.1", port, limit=_MAX_HEAD)
    async with server:
        await server.serve_forever()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--upstream", required=True)
    p.add_argument("--egress-proxy", default="")
    ns = p.parse_args()
    if ns.egress_proxy == "required":
        raise SystemExit("jail_proxy: --egress-proxy is required here but empty (no HTTP_PROXY in the jail)")
    asyncio.run(_main(ns.port, ns.upstream, ns.egress_proxy or None))


if __name__ == "__main__":
    main()
