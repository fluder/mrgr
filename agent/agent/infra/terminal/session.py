"""
Terminal session backed by a PTY process.

Unlike Worker (which feeds output into a TerminalBuffer), TerminalSession
exposes the raw PTY bytes via an async generator so they can be streamed
directly to a connected frontend xterm.js instance.

A single background reader (_bg_reader) continuously drains the PTY master fd,
accumulates output into a scrollback buffer, and forwards chunks to the current
consumer queue (if one is attached).  This means:

- output_stream() can replay prior output on re-attach by first yielding the
  scrollback snapshot, then receiving live chunks via the queue.
- Only one thread ever reads from _master_fd, avoiding race conditions.
"""

import asyncio
import fcntl
import os
import re
import select
import struct
import termios

from agent.infra.terminal.worker import Worker

_SCROLLBACK_LIMIT = 512 * 1024  # 512 KB
_ANSI_ESCAPE = re.compile(r'\x1b(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~]|\].*?(?:\x07|\x1b\\))')


class TerminalSession(Worker):
    """A PTY-backed terminal session that streams raw bytes to a consumer."""

    def __init__(
        self,
        session_id: str,
        *,
        cwd: str | None = None,
        shell: str = "/bin/bash",
        cmd: list[str] | None = None,
        rows: int = 24,
        cols: int = 220,
        env: dict[str, str] | None = None,
        echo: bool = True,
    ) -> None:
        super().__init__(cmd if cmd else [shell], cwd=cwd, rows=rows, cols=cols, env=env, echo=echo)
        self.session_id = session_id
        self.claude_session_id: str | None = None
        self._consumer_queue: asyncio.Queue | None = None
        self._scrollback = bytearray()
        self.scrollback_end = 0  # position in the whole output: counts every byte ever appended

    async def start(self) -> None:
        await self._spawn()
        # Reuse _reader_task so Worker.close() awaits it correctly.
        self._reader_task = asyncio.create_task(self._bg_reader())

    @property
    def scrollback_start(self) -> int:
        """Position of the oldest byte still kept."""
        return self.scrollback_end - len(self._scrollback)

    def append(self, data: bytes) -> None:
        """Add to the scrollback; the oldest bytes over the limit are dropped."""
        self._scrollback.extend(data)
        self.scrollback_end += len(data)
        if len(self._scrollback) > _SCROLLBACK_LIMIT:
            del self._scrollback[: len(self._scrollback) - _SCROLLBACK_LIMIT]

    def read_before(self, before: int, limit: int) -> tuple[int, bytes]:
        """Up to limit bytes that end at position before, with the position of the first one.
        What was dropped is left out."""
        first = self.scrollback_start
        stop = min(max(before, first), self.scrollback_end)
        start = max(stop - max(limit, 0), first)
        return start, bytes(self._scrollback[start - first:stop - first])

    async def output_stream(self):
        """Async generator: replay scrollback then stream live PTY output.

        Only one consumer may be active at a time; calling output_stream() again
        replaces the current consumer.
        """
        queue: asyncio.Queue[bytes | None] = asyncio.Queue()

        # Snapshot scrollback before registering as consumer to avoid duplicates.
        scrollback = bytes(self._scrollback)

        old_queue = self._consumer_queue
        self._consumer_queue = queue
        if old_queue is not None:
            try:
                old_queue.put_nowait(None)
            except Exception:
                pass

        if scrollback:
            yield scrollback

        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            if self._consumer_queue is queue:
                self._consumer_queue = None

    def detach(self) -> None:
        """Disconnect the current consumer without killing the PTY process."""
        if self._consumer_queue is not None:
            try:
                self._consumer_queue.put_nowait(None)
            except Exception:
                pass
            self._consumer_queue = None

    def resize(self, rows: int, cols: int) -> None:
        """Resize the PTY window."""
        self._rows = rows
        self._cols = cols
        try:
            winsize = struct.pack("HHHH", rows, cols, 0, 0)
            fcntl.ioctl(self._master_fd, termios.TIOCSWINSZ, winsize)
        except (OSError, ValueError):
            pass

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    def get_scrollback_text(self, last_n_lines: int = 100) -> str:
        """Return the last N lines of scrollback as plain text, ANSI codes stripped."""
        try:
            text = self._scrollback.decode("utf-8", errors="replace")
        except Exception:
            return ""
        text = _ANSI_ESCAPE.sub("", text)
        lines = text.split("\n")
        lines = [l.rstrip("\r") for l in lines]
        while lines and not lines[-1].strip():
            lines.pop()
        return "\n".join(lines[-last_n_lines:])

    async def _bg_reader(self) -> None:
        """Continuously read PTY output, accumulate scrollback, forward to consumer."""
        loop = asyncio.get_running_loop()

        def _read_chunk() -> bytes | None:
            try:
                ready, _, _ = select.select([self._master_fd], [], [], 0.025)
                if not ready:
                    return None
                return os.read(self._master_fd, 4096)
            except (OSError, ValueError):
                return b""

        while True:
            try:
                chunk = await loop.run_in_executor(None, _read_chunk)
            except (OSError, ValueError):
                break
            if self._master_fd < 0:
                break
            if chunk is None:
                if self._proc is not None and self._proc.returncode is not None:
                    break
                continue
            if not chunk:
                break
            self.append(chunk)
            if self._consumer_queue is not None:
                try:
                    self._consumer_queue.put_nowait(chunk)
                except Exception:
                    pass

        # Signal consumer that the process has ended.
        if self._consumer_queue is not None:
            try:
                self._consumer_queue.put_nowait(None)
            except Exception:
                pass
