"""
Generic subprocess worker with TerminalBuffer-backed output processing.
"""

import asyncio
import fcntl
import os
import pty
import select
import struct
import termios

from .terminal_buffer import TerminalBuffer


class Worker:
    """Spawns an external process on a PTY and feeds its raw output into a TerminalBuffer.

    Usage::

        worker = Worker(["some-cli", "--flag"], cwd="/path/to/dir")
        await worker.start()
        # worker.buffer now contains the rendered terminal state
        snapshot = worker.buffer.snapshot_rows()
    """

    def __init__(
        self,
        args: list[str],
        *,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        rows: int = 65,
        cols: int = 220,
        output_fd: int | None = None,
        log_path: str | None = None,
        echo: bool = True,
    ) -> None:
        self.args = args
        self.cwd = cwd
        self.env = env
        self._echo = echo

        # If output_fd is a real TTY, match its dimensions.
        if output_fd is not None and os.isatty(output_fd):
            t = os.get_terminal_size(output_fd)
            rows, cols = t.lines, t.columns

        self.buffer = TerminalBuffer(rows=rows, cols=cols, log_path=log_path)

        self._rows = rows
        self._cols = cols
        self._output_fd = output_fd
        self._proc: asyncio.subprocess.Process | None = None
        self._master_fd: int = -1
        self._reader_task: asyncio.Task | None = None
        self._close_task: asyncio.Task | None = None
        self.last_raw: bytes = b""

    async def start(self) -> None:
        """Spawn the process and begin feeding its output into the buffer."""
        loop = asyncio.get_running_loop()
        await self._spawn()
        self._reader_task = loop.create_task(self._reader())

    def write(self, data: bytes) -> None:
        """Write raw bytes to the process stdin via the PTY master fd."""
        os.write(self._master_fd, data)

    async def wait(self) -> int:
        """Wait for the process to exit and return its exit code."""
        if self._proc is None:
            raise RuntimeError("Worker has not been started")
        rc = await self._proc.wait()
        if self._reader_task is not None:
            await self._reader_task
        return rc

    async def close(self) -> None:
        """Terminate the process and clean up."""
        if self._close_task is None:
            fd, self._master_fd = self._master_fd, -1
            task, self._reader_task = self._reader_task, None
            self._close_task = asyncio.ensure_future(self._close(fd, task))
        await asyncio.shield(self._close_task)

    async def _close(self, fd: int, task: asyncio.Task | None) -> None:
        """End the reader first, then close the PTY and wait for or kill the process."""
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        try:
            os.close(fd)
        except (OSError, ValueError):
            pass
        if self._proc is not None:
            try:
                await asyncio.wait_for(self._proc.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                self._proc.kill()
                await self._proc.wait()

    async def _spawn(self, *, stderr=None) -> None:
        """Set up PTY, configure terminal, and spawn the subprocess.

        If *stderr* is ``None`` the slave PTY fd is used (merges stderr into
        the terminal stream).  Pass ``asyncio.subprocess.PIPE`` to capture
        stderr separately via ``self._proc.stderr``.
        """
        master_fd, slave_fd = pty.openpty()

        try:
            winsize = struct.pack("HHHH", self._rows, self._cols, 0, 0)
            fcntl.ioctl(slave_fd, termios.TIOCSWINSZ, winsize)
        except OSError:
            pass

        if not self._echo:
            try:
                attrs = termios.tcgetattr(slave_fd)
                attrs[3] &= ~termios.ECHO
                termios.tcsetattr(slave_fd, termios.TCSANOW, attrs)
            except termios.error:
                pass

        env = self.env if self.env is not None else {**os.environ, "TERM": "xterm-256color"}

        def _preexec() -> None:
            os.setsid()
            # slave_fd is closed by close_fds=True before preexec runs;
            # use fd 0 (stdin), which dup2 already mapped to slave_fd.
            fcntl.ioctl(0, termios.TIOCSCTTY, 0)

        self._proc = await asyncio.create_subprocess_exec(
            *self.args,
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd if stderr is None else stderr,
            cwd=self.cwd,
            close_fds=True,
            env=env,
            preexec_fn=_preexec,
        )

        os.close(slave_fd)
        self._master_fd = master_fd

    async def _reader(self) -> None:
        """Background task: reads PTY output and feeds it into the TerminalBuffer."""
        loop = asyncio.get_running_loop()

        def _read_chunk() -> bytes | None:
            ready, _, _ = select.select([self._master_fd], [], [], 0.025)
            if not ready:
                return None
            return os.read(self._master_fd, 4096)

        while True:
            try:
                chunk: bytes | None = await loop.run_in_executor(None, _read_chunk)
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

            self.last_raw = chunk
            self.buffer.feed(chunk)
            if self._output_fd is not None:
                os.write(self._output_fd, chunk)
