"""
ClaudeTUI — run the `claude` CLI in interactive TUI mode as a PTY subprocess.
MCP server — exposes the running instance over the Model Context Protocol.

MCP tools
---------
tail_output(n)   — return the last *n* lines of Claude TUI output
send_keys(keys)  — send arbitrary keystrokes to the Claude TUI

Run the MCP server::

    python -m agent.utils.claude          # stdio transport (default)
    python -m agent.utils.claude --sse    # SSE transport

Environment variables
---------------------
CLAUDE_TUI_CWD    working directory for the claude subprocess (default: current dir)
CLAUDE_TUI_ARGS   space-separated extra CLI args passed to claude (default: none)


Provides:
  - subprocess lifecycle (start / stop / async context manager)
  - non-blocking output streaming via an asyncio.Queue
  - arbitrary keystroke injection via send_keys()

Usage::

    async with ClaudeTUI(cwd="/path/to/repo") as tui:
        # consume output lines
        async for chunk in tui.output():
            print(chunk, end="", flush=True)
            if some_condition:
                await tui.send_keys(b"y\n")
                break
"""

import asyncio
import fcntl
import os
import pty
import re
import select
import struct
import termios
from typing import AsyncIterator

from agent.log import claude as logger

CLAUDE_BIN = "claude"

_ANSI_RE = re.compile(
    rb"\x1b(?:"
    rb"[@-Z\\-_]"
    rb"|\[[0-?]*[ -/]*[@-~]"
    rb"|\][^\x07\x1b]*(?:\x07|\x1b\\)"
    rb")"
)

# How long (seconds) to block on a single PTY read before yielding control.
_READ_TIMEOUT = 0.1


def _strip_ansi(data: bytes) -> bytes:
    return _ANSI_RE.sub(b"", data)


class ClaudeTUI:
    """
    Runs the ``claude`` CLI in interactive TUI mode inside a pseudo-terminal.

    Parameters
    ----------
    args:
        Extra CLI arguments appended after ``claude``.
        Defaults to ``[]`` (bare interactive session).
    cwd:
        Working directory for the subprocess.
    cols / rows:
        PTY window size reported to the subprocess.
    strip_ansi:
        If ``True`` (default), ANSI/VT100 escape sequences are stripped from
        each chunk before it is placed on the output queue.
    """

    def __init__(
        self,
        args: list[str] | None = None,
        *,
        cwd: str | None = None,
        cols: int = 220,
        rows: int = 50,
        strip_ansi: bool = True,
    ) -> None:
        self._args: list[str] = args or []
        self._cwd = cwd
        self._cols = cols
        self._rows = rows
        self._strip_ansi = strip_ansi

        self._master_fd: int | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task | None = None
        self._output_queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Spawn the ``claude`` TUI subprocess and begin reading its output."""
        if self._proc is not None:
            raise RuntimeError("ClaudeTUI.start() called more than once")

        master_fd, slave_fd = pty.openpty()

        # Set PTY window size.
        try:
            winsize = struct.pack("HHHH", self._rows, self._cols, 0, 0)
            fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)
        except OSError:
            pass

        # Disable terminal echo so our keystrokes don't echo back in output.
        try:
            attrs = termios.tcgetattr(slave_fd)
            attrs[3] &= ~termios.ECHO
            termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)
        except termios.error:
            pass

        cmd = [CLAUDE_BIN, *self._args]
        logger.info("ClaudeTUI: spawning %s (cwd=%s)", cmd, self._cwd)

        self._proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            cwd=self._cwd,
            close_fds=True,
            env={**os.environ, "TERM": "xterm-256color"},
        )

        # Close slave in the parent — the child process owns it now.
        os.close(slave_fd)
        self._master_fd = master_fd

        logger.debug("ClaudeTUI: pid=%d master_fd=%d", self._proc.pid, master_fd)

        loop = asyncio.get_running_loop()
        self._reader_task = loop.create_task(self._reader())

    async def stop(self) -> int | None:
        """
        Terminate the subprocess and wait for it to exit.

        Returns the process exit code, or ``None`` if it was already gone.
        """
        if self._proc is None:
            return None

        # Try a graceful Ctrl-C first.
        try:
            if self._master_fd is not None:
                os.write(self._master_fd, b"\x03")
        except OSError:
            pass

        try:
            await asyncio.wait_for(self._proc.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            logger.warning("ClaudeTUI: process did not exit after Ctrl-C, killing")
            try:
                self._proc.kill()
            except ProcessLookupError:
                pass
            await self._proc.wait()

        if self._reader_task is not None:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except (asyncio.CancelledError, Exception):
                pass

        self._close_master()
        rc = self._proc.returncode
        logger.info("ClaudeTUI: exited rc=%s", rc)
        return rc

    # ------------------------------------------------------------------
    # Async context manager
    # ------------------------------------------------------------------

    async def __aenter__(self) -> "ClaudeTUI":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.stop()

    # ------------------------------------------------------------------
    # I/O
    # ------------------------------------------------------------------

    async def send_keys(self, data: bytes) -> None:
        """
        Write *data* directly to the PTY master (stdin of the subprocess).

        Examples::

            await tui.send_keys(b"y\\n")        # confirm a prompt
            await tui.send_keys(b"\\x03")        # Ctrl-C
            await tui.send_keys(b"hello\\r")     # type a line + Enter
        """
        if self._master_fd is None:
            raise RuntimeError("ClaudeTUI is not started")
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, os.write, self._master_fd, data)
        logger.debug("ClaudeTUI: sent %r (%d bytes)", data[:40], len(data))

    async def output(self) -> AsyncIterator[bytes]:
        """
        Async generator that yields PTY output chunks as they arrive.

        Each yielded value is a ``bytes`` object (ANSI-stripped if
        ``strip_ansi=True``).  The generator stops when the subprocess exits.

        Example::

            async for chunk in tui.output():
                sys.stdout.buffer.write(chunk)
        """
        while True:
            chunk = await self._output_queue.get()
            if chunk is None:
                return
            yield chunk

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def pid(self) -> int | None:
        """PID of the ``claude`` subprocess, or ``None`` if not started."""
        return self._proc.pid if self._proc else None

    @property
    def returncode(self) -> int | None:
        """Exit code, or ``None`` if the process is still running."""
        return self._proc.returncode if self._proc else None

    @property
    def is_running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    async def _reader(self) -> None:
        """Background task: read PTY output and push it to the output queue."""
        loop = asyncio.get_running_loop()
        master_fd = self._master_fd

        def _read_once() -> bytes | None:
            """
            Block for up to _READ_TIMEOUT seconds waiting for PTY data.
            Returns ``None`` on timeout, ``b""`` on EOF/error.
            """
            try:
                ready, _, _ = select.select([master_fd], [], [], _READ_TIMEOUT)
            except (ValueError, OSError):
                return b""
            if not ready:
                return None
            try:
                return os.read(master_fd, 4096)
            except OSError:
                return b""

        try:
            while True:
                chunk: bytes | None = await loop.run_in_executor(None, _read_once)

                if chunk is None:
                    # Timeout — no data yet, keep looping.
                    continue

                if not chunk:
                    # EOF — process closed the PTY.
                    logger.debug("ClaudeTUI: PTY EOF")
                    break

                if self._strip_ansi:
                    chunk = _strip_ansi(chunk)

                logger.debug("ClaudeTUI: read %d bytes", len(chunk))
                await self._output_queue.put(chunk)
        finally:
            await self._output_queue.put(None)

    def _close_master(self) -> None:
        if self._master_fd is not None:
            try:
                os.close(self._master_fd)
            except OSError:
                pass
            self._master_fd = None


# =============================================================================
# MCP Server
# =============================================================================

import collections
import shlex
from contextlib import asynccontextmanager
from mcp.server.fastmcp import FastMCP  # type: ignore[import-untyped]

# Rolling line buffer — keeps the last N lines of PTY output in memory.
_OUTPUT_MAXLINES = 10_000

_tui: ClaudeTUI | None = None
_output_lines: collections.deque[str] = collections.deque(maxlen=_OUTPUT_MAXLINES)
_drain_task: asyncio.Task | None = None


async def _drain_output() -> None:
    """Continuously read ClaudeTUI chunks and split them into lines."""
    assert _tui is not None
    partial = ""
    async for chunk in _tui.output():
        partial += chunk.decode("utf-8", errors="replace")
        # Split on newlines; keep the incomplete trailing fragment.
        *complete, partial = partial.split("\n")
        for line in complete:
            _output_lines.append(line)
    # Flush whatever is left when the process exits.
    if partial:
        _output_lines.append(partial)


@asynccontextmanager
async def _lifespan(_: FastMCP):
    global _tui, _drain_task

    cwd = os.environ.get("CLAUDE_TUI_CWD") or None
    extra = shlex.split(os.environ.get("CLAUDE_TUI_ARGS", ""))

    _tui = ClaudeTUI(args=extra or None, cwd=cwd)
    await _tui.start()
    logger.info("MCP: ClaudeTUI started (pid=%d)", _tui.pid)

    loop = asyncio.get_running_loop()
    _drain_task = loop.create_task(_drain_output())

    try:
        yield
    finally:
        if _drain_task is not None:
            _drain_task.cancel()
            try:
                await _drain_task
            except (asyncio.CancelledError, Exception):
                pass
        if _tui is not None:
            await _tui.stop()
        logger.info("MCP: ClaudeTUI stopped")


mcp = FastMCP("claude-tui", lifespan=_lifespan)


@mcp.tool()
async def tail_output(n: int = 50) -> str:
    """
    Return the last *n* lines of the Claude TUI output buffer.

    Args:
        n: Number of lines to return (default 50).
    """
    lines = list(_output_lines)[-n:]
    return "\n".join(lines) if lines else "(no output yet)"


@mcp.tool()
async def send_keys(keys: str) -> str:
    """
    Send arbitrary keystrokes to the running Claude TUI process.

    The string is UTF-8 encoded and written directly to the PTY.  Include
    literal control characters for special keys, e.g.:
      - newline / Enter : "\\n" or "\\r"
      - Ctrl-C          : "\\x03"
      - Ctrl-D          : "\\x04"
      - Escape          : "\\x1b"

    Args:
        keys: Characters/keystrokes to send.
    """
    if _tui is None or not _tui.is_running:
        return "error: Claude TUI is not running"
    data = keys.encode("utf-8")
    await _tui.send_keys(data)
    return f"ok: sent {len(data)} byte(s)"


if __name__ == "__main__":
    import sys
    transport = "sse" if "--sse" in sys.argv else "stdio"
    mcp.run(transport=transport)
