import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Union

from Xlib import X, display as xdisplay
from Xlib.ext import xtest

from agent.log import browser as logger


@dataclass
class _MouseMove:
    x: int
    y: int

@dataclass
class _MouseButton:
    js_button: int
    pressed: bool

@dataclass
class _Scroll:
    dy: float
    dx: float = 0

@dataclass
class _Key:
    keysym: int
    pressed: bool

_Event = Union[_MouseMove, _MouseButton, _Scroll, _Key]


class InputInjector:
    def __init__(self, display_name: str):
        self._d = xdisplay.Display(display_name)
        self._loop = asyncio.get_running_loop()
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._queue: asyncio.Queue[_Event] = asyncio.Queue()
        self._task = self._loop.create_task(self._worker())

    def close(self) -> None:
        self._task.cancel()
        self._executor.shutdown(wait=False)
        try:
            self._d.close()
        except Exception:  # noqa: BLE001
            pass

    def mouse_move(self, x: int, y: int) -> None:
        self._queue.put_nowait(_MouseMove(x, y))

    def mouse_button(self, js_button: int, pressed: bool) -> None:
        self._queue.put_nowait(_MouseButton(js_button, pressed))

    def scroll(self, dy: float, dx: float = 0) -> None:
        """One wheel notch: sideways with `dx`, else up / down."""
        self._queue.put_nowait(_Scroll(dy, dx))

    def key(self, keysym: int, pressed: bool) -> None:
        self._queue.put_nowait(_Key(keysym, pressed))

    async def _worker(self) -> None:
        pending: _Event | None = None
        while True:
            event = pending if pending is not None else await self._queue.get()
            pending = None

            if isinstance(event, _MouseMove):
                while True:
                    try:
                        next_event = self._queue.get_nowait()
                        if isinstance(next_event, _MouseMove):
                            event = next_event
                        else:
                            pending = next_event
                            break
                    except asyncio.QueueEmpty:
                        break

            await self._loop.run_in_executor(self._executor, self._dispatch, event)

    def _dispatch(self, event: _Event) -> None:
        t0 = time.monotonic()
        if isinstance(event, _MouseMove):
            xtest.fake_input(self._d, X.MotionNotify, x=event.x, y=event.y)
        elif isinstance(event, _MouseButton):
            x11_button = event.js_button + 1
            xtest.fake_input(self._d, X.ButtonPress if event.pressed else X.ButtonRelease, x11_button)
        elif isinstance(event, _Scroll):
            if event.dx:
                btn = 6 if event.dx < 0 else 7
            else:
                btn = 4 if event.dy < 0 else 5
            xtest.fake_input(self._d, X.ButtonPress, btn)
            xtest.fake_input(self._d, X.ButtonRelease, btn)
        elif isinstance(event, _Key):
            keycode = self._d.keysym_to_keycode(event.keysym)
            xtest.fake_input(self._d, X.KeyPress if event.pressed else X.KeyRelease, keycode)
        self._d.sync()
        logger.debug("input: %s took %.1fms", event.__class__.__name__, (time.monotonic() - t0) * 1000)
