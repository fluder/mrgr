import asyncio
import logging

from pydantic import PrivateAttr

import agent.settings as settings
from common import Observable
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

_OUTPUT_KEEP = 1000  # lines kept after a cut
_OUTPUT_CUT_AT = 1200  # the line that brings the buffer to this many cuts the oldest 200


class DeploymentProcess(Observable):
    id: str
    name: str
    output_lines: list[str]
    output_base_index: int = 0  # abs index of output_lines[0]; rises as scrollback evicts
    is_finished: bool
    # Set on a log an agent reads: its member name or a short session id. None = started by the user.
    owner: str | None = None
    ok: bool | None = None  # True/False once finished (False also when stopped); None while running
    _stream_task: object = PrivateAttr(default=None)
    _watch_limit: asyncio.Timeout | None = PrivateAttr(default=None)  # see follow
    # Optional async callable(process, ok: bool) invoked when the stream finishes.
    _on_finish: object = PrivateAttr(default=None)

    @ui_exposed
    def stream_from(self, source) -> None:
        async def _stream():
            _ok = False  # stays so when cancelled
            try:
                async for line in source:
                    self.output_lines.append(line)
                    if len(self.output_lines) >= _OUTPUT_CUT_AT:
                        self.output_base_index += len(self.output_lines) - _OUTPUT_KEEP
                        self.output_lines = self.output_lines[-_OUTPUT_KEEP:]
                _ok = True
            except Exception as e:
                self.output_lines.append(f"Error: {e}")
            finally:
                self.ok = _ok
                self.is_finished = True
                if self._on_finish is not None:
                    try:
                        await self._on_finish(self, _ok)
                    except Exception:
                        logger.exception("deploy-wakeup: on_finish callback failed for %s", self.name)
        self._stream_task = self.create_task(_stream())
        self._stream_task.add_done_callback(self._never_started)

    def follow(self, source) -> None:
        """stream_from that ends LOG_FOLLOW_TIMEOUT after the last prolong()."""
        async def _watched():
            try:
                async with asyncio.timeout(settings.LOG_FOLLOW_TIMEOUT) as self._watch_limit:
                    async for line in source:
                        yield line
            except TimeoutError:
                if not self._watch_limit.expired():
                    raise
        self.stream_from(_watched())

    @ui_exposed
    def prolong(self) -> bool:
        """Viewer keepalive of a followed log: call while it is watched (more often than
        LOG_FOLLOW_TIMEOUT). False when it has ended or is ending."""
        if self.is_finished or self._stream_task is None or self._stream_task.cancelling():
            return False
        if self._watch_limit is not None:  # None until its first step, which sets the full time
            self._watch_limit.reschedule(asyncio.get_running_loop().time() + settings.LOG_FOLLOW_TIMEOUT)
        return True

    @ui_exposed
    def stop(self):
        if self._stream_task is not None and not self._stream_task.done():
            self._stream_task.cancel()

    def _never_started(self, _task) -> None:
        """A stream cancelled before its first step runs none of its code."""
        if not self.is_finished:
            self.ok = False
            self.is_finished = True
