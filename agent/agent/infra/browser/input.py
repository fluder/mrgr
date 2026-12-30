import asyncio
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Union

from Xlib import X, XK, display as xdisplay
from Xlib.error import ConnectionClosedError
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

@dataclass
class _KeyTap:
    keysym: int

_Event = Union[_MouseMove, _MouseButton, _Scroll, _Key, _KeyTap]


class InputInjector:
    def __init__(self, display_name: str):
        self._d = xdisplay.Display(display_name)
        self._tapped: set[int] = set()  # keysyms already released in their down call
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

    def key_tap(self, keysym: int) -> None:
        """Press and release in one go: X can't repeat the key while a release is on its way."""
        self._queue.put_nowait(_KeyTap(keysym))

    async def _worker(self) -> None:
        pending: _Event | None = None
        failed = False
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

            try:
                await self._loop.run_in_executor(self._executor, self._dispatch, event)
            except ConnectionClosedError as e:
                logger.warning("input: the display is gone: %s", e)
                return
            except Exception as e:  # noqa: BLE001 - one bad event must not end all input
                logger.log(logging.DEBUG if failed else logging.WARNING, "input: %s failed: %r", event, e)
                failed = True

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
        elif isinstance(event, (_Key, _KeyTap)):
            keycode = self._d.keysym_to_keycode(event.keysym)
            if not keycode:  # on no key of the layout; X refuses it and the worker would end
                return
            if isinstance(event, _KeyTap):
                self._tap(keycode, self._needs_shift(event.keysym, keycode))
            elif event.pressed and self._needs_shift(event.keysym, keycode):
                # Released at once: held on, X would repeat it without Shift (@ as 2).
                self._tap(keycode, True)
                self._tapped.add(event.keysym)
            elif event.pressed:
                self._tapped.discard(event.keysym)
                xtest.fake_input(self._d, X.KeyPress, keycode)
            elif event.keysym in self._tapped:  # its key may be down for another character
                self._tapped.remove(event.keysym)
            else:
                xtest.fake_input(self._d, X.KeyRelease, keycode)
        self._d.sync()
        logger.debug("input: %s took %.1fms", event.__class__.__name__, (time.monotonic() - t0) * 1000)

    def _tap(self, keycode: int, shift: bool) -> None:
        shift_keycode = self._d.keysym_to_keycode(XK.XK_Shift_L)
        # The key may still be down for its plain character: X would drop the press.
        xtest.fake_input(self._d, X.KeyRelease, keycode)
        if shift:
            xtest.fake_input(self._d, X.KeyPress, shift_keycode)
        xtest.fake_input(self._d, X.KeyPress, keycode)
        xtest.fake_input(self._d, X.KeyRelease, keycode)
        if shift:
            xtest.fake_input(self._d, X.KeyRelease, shift_keycode)

    def _needs_shift(self, keysym: int, keycode: int) -> bool:
        """The character is on the Shift level of its key and nothing held down selects it.

        On-screen keyboards send only the character. A real keyboard sends Shift itself, and
        shortcuts (Ctrl, Alt, Super held) stay as they are sent.
        """
        plain = self._d.keycode_to_keysym(keycode, 0)
        if keysym == plain or keysym != self._d.keycode_to_keysym(keycode, 1):
            return False
        held = self._d.screen().root.query_pointer().mask
        if held & (X.ShiftMask | X.ControlMask | X.Mod1Mask | X.Mod4Mask):
            return False
        # Caps Lock already gives the capital of a letter.
        return not (held & X.LockMask and chr(plain).isalpha())
