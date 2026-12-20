"""`mrgr browser cdp <id>` - a tunnel from this session to the DevTools port of one of its browsers,
for Playwright's `connect_over_cdp`, open while the command runs.

Both listeners are on 127.0.0.1 of this session's own sandbox: P for the client, Q as the way back.
For each connection on P the command asks mrgr-agent (`cdp_connect`) to connect to Q inside this
sandbox, write a one-time token (so the command can pair it) and splice it with the browser's DevTools
port. When the command ends, every listener and connection ends with it."""

import asyncio
import json
import secrets
import signal
import sys

from agent.infra.browser.jail_proxy import splice

from .client import BROWSERS, CallError, call, run_async
from .output import fail


async def _version(port: int) -> dict:
    """GET /json/version through the tunnel (Chromium builds the URLs in it from the Host header)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        writer.write(f"GET /json/version HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode())
        await writer.drain()
        head = await reader.readuntil(b"\r\n\r\n")
        length = 0
        for line in head.decode("latin-1").split("\r\n")[1:]:
            name, _, value = line.partition(":")
            if name.strip().lower() == "content-length":
                length = int(value.strip() or 0)
        return json.loads(await reader.readexactly(length))
    finally:
        writer.close()


async def _serve(browser_id: str, rpc_async, closed: asyncio.Future) -> None:
    loop = asyncio.get_running_loop()
    pending: dict[str, asyncio.Future] = {}
    conns: set[asyncio.Task] = set()

    def track() -> None:
        task = asyncio.current_task()
        if task is not None:
            conns.add(task)
            task.add_done_callback(conns.discard)

    async def on_back(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        track()
        token = (await reader.readline()).decode(errors="replace").strip()
        fut = pending.pop(token, None)
        if fut is None or fut.done():
            writer.close()
            return
        fut.set_result((reader, writer))

    async def on_front(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        track()
        token = secrets.token_hex(16)
        fut = pending[token] = loop.create_future()
        try:
            await rpc_async(BROWSERS, browser_id, call("cdp_connect", back_port, token))
            br, bw = await fut
        except (CallError, asyncio.CancelledError) as e:
            pending.pop(token, None)
            if fut.done() and not fut.cancelled():
                fut.result()[1].close()
            writer.close()
            if isinstance(e, CallError):
                print(f"error: {e}", file=sys.stderr, flush=True)
            return
        await splice(reader, writer, br, bw)

    back = await asyncio.start_server(on_back, "127.0.0.1", 0)
    front = await asyncio.start_server(on_front, "127.0.0.1", 0)
    back_port = back.sockets[0].getsockname()[1]
    port = front.sockets[0].getsockname()[1]
    stop = loop.create_future()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, lambda: stop.done() or stop.set_result(None))
    try:
        try:
            info = await _version(port)
        except (OSError, ValueError, asyncio.IncompleteReadError):
            fail(f"can't reach the DevTools port of browser {browser_id} (see the error above)")
        print(info.get("webSocketDebuggerUrl") or f"ws://127.0.0.1:{port}", flush=True)
        print(f"CDP tunnel to browser {browser_id} ({info.get('Browser', 'Chromium')}) is open while this "
              "command runs; Ctrl-C or kill closes it. Playwright: "
              "chromium.connect_over_cdp(<url above>), then use browser.contexts[0].", file=sys.stderr, flush=True)
        await asyncio.wait([stop, closed], return_when=asyncio.FIRST_COMPLETED)
        if not stop.done():
            print("mrgr-agent closed the connection; tunnel closed", file=sys.stderr)
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)
        front.close()
        back.close()
        for task in list(conns):
            task.cancel()
        await asyncio.gather(*conns, return_exceptions=True)
        for fut in pending.values():
            fut.cancel()


def cmd_browser_cdp(browser_id: str) -> None:
    run_async(lambda rpc_async, closed: _serve(browser_id, rpc_async, closed))
    print("CDP tunnel closed", file=sys.stderr)
