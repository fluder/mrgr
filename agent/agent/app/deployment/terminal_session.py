from __future__ import annotations

import asyncio
import base64
import logging
from typing import Optional

from common import Observable
from pydantic import Field, PrivateAttr
from agent.infra.terminal.session import TerminalSession as InfraTerminalSession
from agent.infra.logging import status_log
from agent.shared.exposure import ui_exposed, cli_exposed

logger = logging.getLogger(__name__)

_OUTPUT_LIMIT = 10_240  # base64 chars kept in output_chunks


class TerminalSession(Observable):
    id: str
    shell: str
    rows: int
    cols: int
    is_alive: bool
    claude_session_id: Optional[str]
    name: Optional[str] = None
    # Trimmed tail of the output; output_seq counts every chunk ever appended so clients can tell
    # how many are new after old ones were dropped (the list length stops growing once trimming starts).
    output_chunks: list[str] = Field(default_factory=list)
    output_seq: int = 0

    _infra_session: object = PrivateAttr(default=None)

    _stream_task: asyncio.Task | None = PrivateAttr(default=None)
    _output_size: int = PrivateAttr(default=0)

    def __init__(self, id: str, shell: str, rows: int, cols: int, name: Optional[str], cwd: str | None = None,
                 cmd: list[str] | None = None, env: dict[str, str] | None = None, type_stty: bool = True):
        super().__init__(id=id, shell=shell, rows=rows, cols=cols, is_alive=True, claude_session_id=None, name=name)
        status_log.track(self, "terminal")
        self._stream_task = self.create_task(self._setup_and_stream(cwd=cwd, cmd=cmd, env=env, type_stty=type_stty))

    @ui_exposed
    @cli_exposed
    def send_keys(self, keys: str) -> None:
        if self._infra_session is not None:
            self._infra_session.write(keys.encode("utf-8"))

    @ui_exposed
    @cli_exposed
    def get_scrollback_text(self) -> str:
        if self._infra_session is None:
            return ""
        return self._infra_session.get_scrollback_text(last_n_lines=10000)

    @ui_exposed
    def resize(self, cols: str, rows: str) -> None:
        if self._infra_session is not None:
            self._infra_session.resize(rows=int(rows), cols=int(cols))
            self.rows = int(rows)
            self.cols = int(cols)

    async def _wait_closed(self) -> None:
        """Resolves once the process has exited (or the session was cancelled)."""
        if self._stream_task is not None:
            await asyncio.gather(asyncio.shield(self._stream_task), return_exceptions=True)

    def _append_output(self, chunk: bytes) -> None:
        encoded = base64.b64encode(chunk).decode("ascii")
        self.output_chunks.append(encoded)
        self.output_seq += 1
        self._output_size += len(encoded)
        # Per-item deletes patch as small `remove` ops; a slice delete would resend the whole list.
        while len(self.output_chunks) > 1 and self._output_size > _OUTPUT_LIMIT:
            self._output_size -= len(self.output_chunks[0])
            del self.output_chunks[0]

    async def _setup_and_stream(self, cwd: str | None, cmd: list[str] | None, env: dict[str, str] | None = None, type_stty: bool = True) -> None:
        started = False
        try:
            self._infra_session = InfraTerminalSession(self.id, cwd=cwd, shell=self.shell, cmd=cmd, rows=self.rows, cols=self.cols, env=env, type_stty=type_stty)
            await self._infra_session.start()
            started = True
            async for chunk in self._infra_session.output_stream():
                self.is_alive = self._infra_session.is_alive()
                self._append_output(chunk)
        except Exception as e:
            if started:
                logger.debug("terminal session ended for %s", self.id)
            else:
                # Otherwise the client just sees an empty terminal (e.g. a login command that isn't installed).
                logger.warning("terminal session %s failed to start %r", self.id, cmd or self.shell, exc_info=True)
                command = " ".join(cmd) if cmd else self.shell
                self._append_output(f"\x1b[31mFailed to start `{command}`: {e}\x1b[0m\r\n".encode())
        finally:
            self.is_alive = False
            if self._infra_session is not None:
                try:
                    await self._infra_session.close()
                except Exception:
                    pass
