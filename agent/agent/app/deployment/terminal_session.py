from __future__ import annotations

import asyncio
import base64
import logging
import time
from typing import Optional

from common import Observable
from pydantic import Field, PrivateAttr
from agent.infra.terminal.session import TerminalSession as InfraTerminalSession
from agent.infra.logging import status_log
from agent.shared.exposure import ui_exposed, cli_exposed
from .deploy_caller import _caller_session_id
from . import deployment_process

logger = logging.getLogger(__name__)

_OUTPUT_LIMIT = 10_240  # base64 chars kept in output_chunks
_OLDER_OUTPUT_LIMIT = 128 * 1024  # bytes per get_output_before


class TerminalSession(Observable):
    id: str
    shell: str
    rows: int
    cols: int
    is_alive: bool
    claude_session_id: Optional[str]
    name: Optional[str] = None
    # Set when an agent opened it (`mrgr deployment <env> ssh`): its member name or a short session id, as
    # it was then. None = opened by the user.
    owner: Optional[str] = None
    # Full id of the agent session that opened it (as BrowserSession.owner_session_id); None = the user.
    owner_session_id: Optional[str] = None
    # UTC epoch seconds when its card appeared for that agent (set once), None without an agent owner.
    card_shown_at: Optional[float] = None
    # UTC epoch seconds when it ended (set once), None while running.
    ended_at: Optional[float] = None
    # False 60 s after an agent-opened terminal ended; reload reads it.
    card_visible: bool = True
    # Trimmed tail of the output; output_seq counts every chunk ever appended so clients can tell
    # how many are new after old ones were dropped (the list length stops growing once trimming starts).
    output_chunks: list[str] = Field(default_factory=list)
    output_seq: int = 0
    # Position in the whole output, in bytes, where output_chunks ends.
    output_end: int = 0

    # Of an SSH terminal: its environment, and the team member whose agent opened it.
    _env_id: str | None = PrivateAttr(default=None)
    _owner_member: str | None = PrivateAttr(default=None)

    _infra_session: object = PrivateAttr(default=None)

    _stream_task: asyncio.Task | None = PrivateAttr(default=None)
    _output_size: int = PrivateAttr(default=0)
    # Called by the card timer when the 60 s are over (a closed terminal's card leaves its list).
    _on_card_hidden: object = PrivateAttr(default=None)

    def __init__(self, id: str, shell: str, rows: int, cols: int, name: Optional[str], cwd: str | None = None,
                 cmd: list[str] | None = None, env: dict[str, str] | None = None, echo: bool = True,
                 owner: str | None = None, owner_member: str | None = None, env_id: str | None = None,
                 owner_session_id: str | None = None):
        super().__init__(id=id, shell=shell, rows=rows, cols=cols, is_alive=True, claude_session_id=None, name=name,
                         owner=owner, owner_session_id=owner_session_id,
                         card_shown_at=time.time() if owner_session_id else None)
        self._owner_member = owner_member
        self._env_id = env_id
        status_log.track(self, "terminal")
        self._stream_task = self.create_task(self._setup_and_stream(cwd=cwd, cmd=cmd, env=env, echo=echo))

    @ui_exposed
    @cli_exposed
    def send_keys(self, keys: str) -> None:
        """Type into it. Nothing reaches an ended one: agents get an error, the page just no effect."""
        if not self.is_alive and _caller_session_id.get():
            raise ValueError(f"terminal {self.id} has ended and takes no input: open a new one "
                             "(`mrgr terminal content` still shows its text)")
        # Not after its end: the closed descriptor's number may belong to another terminal by then.
        if self._infra_session is not None and self.is_alive:
            self._infra_session.write(keys.encode("utf-8"))

    @ui_exposed
    @cli_exposed
    def get_scrollback_text(self) -> str:
        if self._infra_session is None:
            return ""
        return self._infra_session.get_scrollback_text(last_n_lines=10000)

    @ui_exposed
    def get_output_before(self, before: int) -> dict:
        """The output that ends at position before (see output_end), as far as it is still kept: its text
        (base64), the position where it starts (the next before) and whether there is more."""
        if type(before) is not int or not 0 <= before <= self.output_end:
            raise ValueError(f"before must be a whole number from 0 to {self.output_end}")
        if self._infra_session is None:
            return {"text": "", "start": before, "more": False}
        start, data = self._infra_session.read_before(before, _OLDER_OUTPUT_LIMIT)
        more = start > self._infra_session.scrollback_start
        if start > 0:
            # Begin with a whole line; without one at least not inside a UTF-8 character.
            cut = data.find(b"\n") + 1
            if cut in (0, len(data)):
                cut = 0
                while cut < min(3, len(data)) and data[cut] & 0xC0 == 0x80:
                    cut += 1
            start, data = start + cut, data[cut:]
        return {"text": base64.b64encode(data).decode("ascii"), "start": start, "more": more}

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

    def _end(self, why: str) -> None:
        """Close it now and say why; what it showed stays readable."""
        if self.is_alive:
            self.is_alive = False
            infra = self._infra_session
            if infra is not None:
                # Output still on its way from the infra session: the cancelled stream would lose it.
                _, missing = infra.read_before(infra.scrollback_end, infra.scrollback_end - self.output_end)
                if missing:
                    self._append_output(missing)
            self._say(why)
            self._stream_task.cancel()
            self._mark_ended()

    def _mark_ended(self) -> None:
        """Record the end once, and hide an agent-opened card 60 s later."""
        if self.ended_at is not None:
            return
        self.ended_at = time.time()
        self.is_alive = False
        if not (self.owner or self.owner_session_id):
            return

        async def _hide():
            await asyncio.sleep(deployment_process.CARD_LINGER_SECONDS)
            self.card_visible = False
            callback = self._on_card_hidden
            if callback is not None:
                try:
                    callback()
                except Exception:
                    logger.exception("terminal card hide callback failed for %s", self.id)

        try:
            asyncio.create_task(_hide())
        except RuntimeError:  # no running loop: nothing can show it
            pass

    def _say(self, text: str) -> None:
        line = f"\r\n{text}\r\n".encode()
        self._append_output(line)
        if self._infra_session is not None:
            self._infra_session.append(line)

    def _append_output(self, chunk: bytes) -> None:
        encoded = base64.b64encode(chunk).decode("ascii")
        self.output_chunks.append(encoded)
        self.output_end += len(chunk)
        self.output_seq += 1
        self._output_size += len(encoded)
        # Per-item deletes patch as small `remove` ops; a slice delete would resend the whole list.
        while len(self.output_chunks) > 1 and self._output_size > _OUTPUT_LIMIT:
            self._output_size -= len(self.output_chunks[0])
            del self.output_chunks[0]

    async def _setup_and_stream(self, cwd: str | None, cmd: list[str] | None, env: dict[str, str] | None = None, echo: bool = True) -> None:
        started = False
        try:
            self._infra_session = InfraTerminalSession(self.id, cwd=cwd, shell=self.shell, cmd=cmd, rows=self.rows, cols=self.cols, env=env, echo=echo)
            await self._infra_session.start()
            started = True
            async for chunk in self._infra_session.output_stream():
                self.is_alive = self._infra_session.is_alive()
                self._append_output(chunk)
            if self._env_id is not None:
                self._say("SSH ended: the connection was closed")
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
            self._mark_ended()
            if self._infra_session is not None:
                try:
                    await self._infra_session.close()
                except Exception:
                    pass
