"""
In-jail port helper. Stdlib only; started *by file path*
inside the jail before the jailed command, so it imports nothing from the agent package:

    python3 -I .../port_helper.py <socket path> -- <command...>

It listens on a Unix socket in the jail's own runtime dir (the only path shared with mrgr-agent).
Protocol per connection: the client sends ``<port>\\n``; the helper connects to
``127.0.0.1:<port>`` (then ``[::1]``) *inside the jail's network namespace*, answers ``OK\\n`` or
``ERR <reason>\\n``, then splices bytes both ways. This is how mrgr-agent, previews and browsers
reach an agent's dev servers: no port is opened anywhere, and two jails using the same port
don't conflict.

After the listener is up it forks: the child keeps serving, the parent execs the command, so the
command keeps the jail's PID and stdio, and the helper dies with the jail (PID namespace).
"""

import asyncio
import os
import sys


async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        while True:
            data = await r.read(65536)
            if not data:
                break
            w.write(data)
            await w.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        try:
            w.write_eof()
        except (OSError, RuntimeError):
            w.close()


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        line = await asyncio.wait_for(reader.readline(), 10)
        port = int(line.strip())
        if not 0 < port < 65536:
            raise ValueError
    except (ValueError, asyncio.TimeoutError):
        writer.write(b"ERR bad request\n")
        writer.close()
        return
    up = None
    err = ""
    for host in ("127.0.0.1", "::1"):
        try:
            up = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
            break
        except (OSError, asyncio.TimeoutError) as e:
            err = str(e) or type(e).__name__
    if up is None:
        writer.write(f"ERR nothing listening on localhost:{port} ({err})\n".encode())
        writer.close()
        return
    ur, uw = up
    writer.write(b"OK\n")
    await writer.drain()
    await asyncio.gather(_pipe(reader, uw), _pipe(ur, writer))
    uw.close()
    writer.close()


def _serve(sock) -> None:
    async def main() -> None:
        server = await asyncio.start_unix_server(_handle, sock=sock)
        async with server:
            await server.serve_forever()
    asyncio.run(main())


def main() -> None:
    import socket
    args = sys.argv[1:]
    if len(args) < 3 or args[1] != "--":
        print("usage: port_helper.py <socket> -- <command...>", file=sys.stderr)
        sys.exit(2)
    path, cmd = args[0], args[2:]
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(path)
    os.chmod(path, 0o600)
    sock.listen(64)
    if os.fork() == 0:
        # Child: serve until the jail dies. Detach from the command's stdio.
        devnull = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1):
            os.dup2(devnull, fd)
        os.setsid()
        _serve(sock)
        os._exit(0)
    sock.close()
    os.execvp(cmd[0], cmd)


if __name__ == "__main__":
    main()
