# TODO: Is it proper place for this file?

"""Catch URLs that subprocesses try to open in a browser and hand them to a handler in mrgr-agent.

CLIs open login pages via `xdg-open`, `$BROWSER` and friends; `env_for()` puts shims for those first
on PATH. A shim sends {token, url} over a Unix socket; the token picks the handler that registered it.
"""
import asyncio
import json
import logging
import os
import secrets
import sys
import tempfile
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)

Handler = Callable[[str], Awaitable[None]]

# Names CLIs look up to open a URL (xdg-open: Node `open`, Go/Rust crates; the rest: Debian alternatives).
_SHIM_NAMES = ("xdg-open", "x-www-browser", "www-browser", "sensible-browser")
_SOCKET_ENV = "MRGR_URL_OPENER_SOCKET"
_TOKEN_ENV = "MRGR_URL_OPENER_TOKEN"
_MAX_REQUEST = 64 * 1024

# -I: never import from the caller's cwd. Exit 0 only once mrgr took the URL, so callers can fall back.
_SHIM = f"""#!{sys.executable} -I
import json, os, socket, sys
args = [a for a in sys.argv[1:] if not a.startswith("-")]
path, token = os.environ.get("{_SOCKET_ENV}"), os.environ.get("{_TOKEN_ENV}")
if not args or not path or not token:
    sys.exit(3)
try:
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(30)
        s.connect(path)
        s.sendall(json.dumps({{"token": token, "url": args[-1]}}).encode() + b"\\n")
        ok = s.recv(16).startswith(b"ok")
except OSError as e:
    print(f"mrgr: can't open {{args[-1]}}: {{e}}", file=sys.stderr)
    sys.exit(4)
sys.exit(0 if ok else 4)
"""

_handlers: dict[str, Handler] = {}
_dir: str | None = None
_server: asyncio.AbstractServer | None = None
_lock = asyncio.Lock()


def opener_dir() -> str | None:
    """The directory with the socket and shims (bind-mounted into jailed login terminals)."""
    return _dir


def dir_for_env(env: dict[str, str]) -> str | None:
    """The opener dir if ``env`` routes URL opening through it (so a jail needs it mounted)."""
    sock = env.get(_SOCKET_ENV)
    return _dir if _dir and sock and sock.startswith(_dir + "/") else None


async def _ensure_server() -> str:
    global _dir, _server
    async with _lock:
        if _server is None:
            # mkdtemp is 0700 and short enough for the 108-byte socket path limit.
            _dir = tempfile.mkdtemp(prefix="mrgr-open-")
            bin_dir = os.path.join(_dir, "bin")
            os.mkdir(bin_dir)
            for name in _SHIM_NAMES:
                path = os.path.join(bin_dir, name)
                with open(path, "w") as f:
                    f.write(_SHIM)
                os.chmod(path, 0o700)
            _server = await asyncio.start_unix_server(_handle, path=os.path.join(_dir, "socket"), limit=_MAX_REQUEST)
            logger.info("url opener: listening in %s", _dir)
    return _dir


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    reply = b"err\n"
    try:
        req = json.loads(await asyncio.wait_for(reader.readuntil(b"\n"), 10))
        handler = _handlers.get(str(req.get("token")))
        url = str(req.get("url") or "")
        if handler is None:
            logger.warning("url opener: no handler for the token (flow already ended?)")
        elif url:
            await handler(url)
            reply = b"ok\n"
    except Exception:
        logger.warning("url opener: request failed", exc_info=True)
    try:
        writer.write(reply)
        await writer.drain()
    finally:
        writer.close()


async def register(handler: Handler) -> str:
    """Route URLs opened by processes started with `env_for(token)` to `handler`; returns the token."""
    await _ensure_server()
    token = secrets.token_urlsafe(16)
    _handlers[token] = handler
    return token


def unregister(token: str | None) -> None:
    if token:
        _handlers.pop(token, None)


def env_for(token: str, path: str | None) -> dict[str, str]:
    """Env overrides for a subprocess; `path` is the PATH it would otherwise get."""
    assert _dir is not None, "register() first"
    bin_dir = os.path.join(_dir, "bin")
    return {
        "PATH": os.pathsep.join(p for p in (bin_dir, path or os.defpath) if p),
        "BROWSER": os.path.join(bin_dir, "xdg-open"),
        # Some CLIs (Gemini) skip the browser on Linux without a display and fall back to a code flow
        # that ACP can't run. The shims never touch X, so any value works.
        "DISPLAY": ":0",
        _SOCKET_ENV: os.path.join(_dir, "socket"),
        _TOKEN_ENV: token,
    }
