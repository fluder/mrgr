import logging

from pydantic import PrivateAttr
from common import Observable
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)


class DeploymentProcess(Observable):
    id: str
    name: str
    output_lines: list[str]
    output_base_index: int = 0  # abs index of output_lines[0]; rises as scrollback evicts
    is_finished: bool
    ok: bool | None = None  # True/False once finished (False also when stopped); None while running
    _stream_task: object = PrivateAttr(default=None)
    # Optional async callable(process, ok: bool) invoked when the stream finishes.
    _on_finish: object = PrivateAttr(default=None)

    @ui_exposed
    def stream_from(self, source) -> None:
        async def _stream():
            _ok = False  # stays so when cancelled
            try:
                async for line in source:
                    self.output_lines.append(line)
                    if len(self.output_lines) > 1000:
                        self.output_base_index += len(self.output_lines) - 1000
                        self.output_lines = self.output_lines[-1000:]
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

    @ui_exposed
    def stop(self):
        if self._stream_task is not None and not self._stream_task.done():
            self._stream_task.cancel()

    def _never_started(self, _task) -> None:
        """A stream cancelled before its first step runs none of its code."""
        if not self.is_finished:
            self.ok = False
            self.is_finished = True
