"""`mrgr browser ...` — browser sessions of the agent session's project.

Page queries go through `execute_js`; pointer/keyboard input goes through the
session's X11 input methods (`mouse_move`, `mouse_button`, `scroll`, `key`)."""

import base64
import json
import math
import os
import sys
import time

from .client import BROWSERS, DEPLOYMENT, call, rpc
from .output import col, fail


# X11 keysyms for BrowserSession.key()
_KEYSYMS = {
    "Enter": 0xFF0D, "Tab": 0xFF09, "Escape": 0xFF1B, "Backspace": 0xFF08, "Delete": 0xFFFF,
    "Space": 0x20, "ArrowLeft": 0xFF51, "ArrowUp": 0xFF52, "ArrowRight": 0xFF53, "ArrowDown": 0xFF54,
    "Home": 0xFF50, "End": 0xFF57, "PageUp": 0xFF55, "PageDown": 0xFF56,
    **{f"F{n}": 0xFFBD + n for n in range(1, 13)},
}
# --modifiers bit → keysym (Alt=1 Ctrl=2 Meta=4 Shift=8)
_MODIFIER_KEYSYMS = ((1, 0xFFE9), (2, 0xFFE3), (4, 0xFFEB), (8, 0xFFE1))
_MOUSE_BUTTONS = {"left": 0, "middle": 1, "right": 2}
_WHEEL_STEP_PX = 100  # one wheel notch per ~100px of --dx/--dy
_WHEEL_NOTCHES = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}  # direction → dx, dy
_TOUCHPAD_MAX_MS = 10000  # a started gesture can't be stopped


def _js(browser_id: str, expression: str):
    """Evaluate `expression` in the page and return its JSON-decoded value."""
    result = rpc(BROWSERS, browser_id, call("execute_js", f"JSON.stringify(({expression}))"))
    if result.get("error"):
        fail(f"page script failed: {result['error']}")
    value = result.get("result")
    return None if value in (None, "undefined") else json.loads(value)


def _query(selector: str) -> str:
    return f"document.querySelector({json.dumps(selector)})"


def _point(browser_id: str, target: dict, *, scroll_into_view: bool = False) -> tuple[int, int]:
    selector = target.get("selector")
    if not selector:
        if target.get("x") is None or target.get("y") is None:
            fail("either <selector> or both --x and --y are required")
        return int(target["x"]), int(target["y"])
    point = _js(browser_id, (
        f"(function(){{var el={_query(selector)};if(!el)return null;"
        + ("el.scrollIntoView({block:'center',inline:'center',behavior:'instant'});" if scroll_into_view else "")
        + "var r=el.getBoundingClientRect();"
        "return {x:Math.round(r.left+r.width/2),y:Math.round(r.top+r.height/2)};})()"
    ))
    if not point:
        fail(f"element not found for selector: {selector!r}")
    return int(point["x"]), int(point["y"])


def _modifier_keysyms(modifiers: int) -> list[int]:
    return [keysym for bit, keysym in _MODIFIER_KEYSYMS if modifiers & bit]


def _press(browser_id: str, keysyms: list[int], pressed: bool) -> None:
    for keysym in (keysyms if pressed else reversed(keysyms)):
        rpc(BROWSERS, browser_id, call("key", keysym, pressed))


def cmd_browser_list() -> None:
    sessions = rpc(BROWSERS)
    if not sessions:
        print("no browser sessions")
        return
    print(f"browser sessions ({len(sessions)}):")
    print(f"  {'ID':<36}  {'OWNER':<12}  {'URL':<40}  SIZE       ALIVE  STREAM")
    print(f"  {'─'*36}  {'─'*12}  {'─'*40}  ─────────  ─────  ──────")
    for s in sessions.values():
        size = f"{s.get('width', 0)}x{s.get('height', 0)}"
        alive = "yes" if s.get("is_alive") else "no"
        streaming = "yes" if s.get("is_streaming") else "no"
        owner = s.get("owner") or "user"
        print(f"  {col(s['id'], 36)}  {col(owner, 12)}  {col(s.get('current_url') or '(none)', 40)}"
              f"  {size:<9}  {alive:<5}  {streaming}")


def cmd_browser_open(url: str | None) -> None:
    s = rpc(DEPLOYMENT, call("create_browser_session", url or "about:blank"), timeout=90.0)
    print(s["id"])
    print(f"opened browser {s['id']} at {url or 'about:blank'} (owner {s.get('owner')}); "
          f"the user sees it in Deploy > Browser. Close it with `mrgr browser close {s['id']}`.", file=sys.stderr)
    if s.get("opened_while_loading"):
        print("the page is still loading, try again", file=sys.stderr)


def cmd_browser_close(browser_id: str) -> None:
    rpc(DEPLOYMENT, call("destroy_browser_session", browser_id))
    print(f"closed browser {browser_id}")


def cmd_browser_status(browser_id: str) -> None:
    s = rpc(BROWSERS, browser_id)
    print(f"id:        {s['id']}")
    print(f"name:      {s.get('name') or '(none)'}")
    print(f"owner:     {s.get('owner') or 'user'}")
    print(f"url:       {s.get('current_url') or '(none)'}")
    print(f"size:      {s.get('width', 0)}x{s.get('height', 0)}")
    print(f"fps:       {s.get('refresh_rate') or 60}")
    print(f"alive:     {'yes' if s.get('is_alive') else 'no'}")
    print(f"streaming: {'yes' if s.get('is_streaming') else 'no'}")
    print(f"localhost: {s.get('attached_label') or 'not attached (any mrgr browser command attaches it to this session)'}")


def cmd_browser_fps(browser_id: str, fps: str | None) -> None:
    """Show (no fps) or set the page's frame rate: the display's refresh rate, 60 or 120."""
    if fps is not None:
        if fps not in ("60", "120"):
            fail("fps must be 60 or 120")
        rpc(BROWSERS, browser_id, call("set_refresh_rate", int(fps)))
    print(f"fps: {rpc(BROWSERS, browser_id, 'refresh_rate') or 60}")


def cmd_browser_attach(browser_id: str) -> None:
    """Any browser command attaches; this one only does that and reports it."""
    a = rpc(BROWSERS, browser_id, call("attachment"))
    print(f"attached: localhost in browser {browser_id} is now {a.get('label') or 'this session'}")


def cmd_browser_detach(browser_id: str) -> None:
    rpc(BROWSERS, browser_id, call("detach"))
    print(f"detached: browser {browser_id} no longer routes localhost to a session")


def cmd_browser_navigate(browser_id: str, url: str) -> None:
    loaded = rpc(BROWSERS, browser_id, call("navigate", url))
    print(f"navigated to {rpc(BROWSERS, browser_id, 'current_url') or url}")
    if loaded is False:
        print("the page is still loading, try again", file=sys.stderr)


def cmd_browser_content(browser_id: str, selectors: list[str]) -> None:
    if not selectors:
        print(_js(browser_id, "document.documentElement.outerHTML") or "")
        return
    import textwrap
    for sel in selectors:
        items = _js(browser_id, (
            f"Array.from(document.querySelectorAll({json.dumps(sel)})).map(function(e){{return e.outerHTML;}})"
        )) or []
        print(f"── {sel} ({'no match' if not items else f'{len(items)} element(s)'})")
        for html in items:
            print(textwrap.indent(html[:2000] + ("…" if len(html) > 2000 else ""), "  "))


def cmd_browser_screenshot(browser_id: str) -> None:
    data = rpc(BROWSERS, browser_id, call("screenshot"))
    if not data:
        fail("browser returned an empty screenshot")
    import tempfile
    png = base64.b64decode(data)
    fd, path = tempfile.mkstemp(prefix=f"mrgr_screenshot_{browser_id}_{int(time.time())}_", suffix=".png")
    with os.fdopen(fd, "wb") as f:
        f.write(png)
    print(f"{path}  ({len(png):,} bytes)")


def cmd_browser_click(browser_id: str, target: dict, button: str, double: bool, modifiers: int) -> None:
    if button not in _MOUSE_BUTTONS:
        fail("--button must be left, middle, or right")
    x, y = _point(browser_id, target, scroll_into_view=True)
    selector = target.get("selector")
    if selector:
        covered = _js(browser_id, (
            f"(function(){{var el={_query(selector)};if(!el)return null;"
            f"var top=document.elementFromPoint({x},{y});"
            "if(!top)return 'nothing (point outside viewport)';"
            "if(top===el||el.contains(top))return null;"
            "var d=top.tagName.toLowerCase();if(top.id)d+='#'+top.id;"
            "var c=typeof top.className==='string'?top.className.trim().split(' ')[0]:'';if(c)d+='.'+c;"
            "return d;})()"
        ))
        if covered:
            fail(f"element {selector!r} is covered by <{covered}> at ({x},{y}) — "
                  f"click blocked; use explicit --x/--y coordinates to override")
    held = _modifier_keysyms(modifiers)
    rpc(BROWSERS, browser_id, call("mouse_move", x, y))
    _press(browser_id, held, True)
    for _ in range(2 if double else 1):
        rpc(BROWSERS, browser_id, call("mouse_button", _MOUSE_BUTTONS[button], True))
        rpc(BROWSERS, browser_id, call("mouse_button", _MOUSE_BUTTONS[button], False))
    _press(browser_id, held, False)
    label = selector or f"({x}, {y})"
    print(f"{'double-click' if double else 'click'} [{button}] on {label!r}  at ({x}, {y})")


def cmd_browser_move(browser_id: str, target: dict) -> None:
    x, y = _point(browser_id, target)
    rpc(BROWSERS, browser_id, call("mouse_move", x, y))
    print(f"moved cursor to {target.get('selector') or f'({x}, {y})'!r}  at ({x}, {y})")


def cmd_browser_scroll(browser_id: str, target: dict, dx: float, dy: float, to: bool,
                       steps: int = 0, duration_ms: float = 1000) -> None:
    selector = target.get("selector")
    if to:
        if not selector:
            fail("--to requires <selector>")
        found = _js(browser_id, (
            f"(function(){{var el={_query(selector)};if(!el)return false;"
            "el.scrollIntoView({block:'center',inline:'center',behavior:'instant'});return true;})()"
        ))
        if not found:
            fail(f"element not found for selector: {selector!r}")
        print(f"scrolled to {selector!r}")
        return
    x, y = _point(browser_id, target)
    rpc(BROWSERS, browser_id, call("mouse_move", x, y))
    if steps:
        # Like a user scrolling: many small wheel events over time, dx/dy in total.
        sent = rpc(BROWSERS, browser_id, call("wheel", x, y, dx, dy, steps, duration_ms),
                   timeout=duration_ms / 1000 + 30)
        print(f"scrolled at {selector or f'({x}, {y})'!r}  ({x}, {y})  dx={dx} dy={dy}"
              f"  in {sent} wheel events over {duration_ms:g} ms")
        return
    if dy:
        for _ in range(max(1, round(abs(dy) / _WHEEL_STEP_PX))):
            rpc(BROWSERS, browser_id, call("scroll", dy))
    if dx:
        # The X11 injector only has a vertical wheel; scroll horizontally in-page.
        _js(browser_id, f"window.scrollBy({float(dx)},0)")
    print(f"scrolled at {selector or f'({x}, {y})'!r}  ({x}, {y})  dx={dx} dy={dy}")


def cmd_browser_wheel(browser_id: str, target: dict, notches: dict[str, str], duration_ms: float) -> None:
    if len(notches) != 1:
        fail("give exactly one of --up, --down, --left, --right")
    (direction, value), = notches.items()
    count = int(value) if value.isdecimal() else 0
    if count < 1:
        fail(f"--{direction} is a whole number of notches, at least 1")
    if duration_ms < 0:
        fail("--duration can't be negative")
    x, y = _point(browser_id, target)
    rpc(BROWSERS, browser_id, call("mouse_move", x, y))
    dx, dy = _WHEEL_NOTCHES[direction]
    interval = duration_ms / 1000 / max(1, count - 1)
    start = time.monotonic()
    for i in range(count):
        time.sleep(max(0.0, start + i * interval - time.monotonic()))
        rpc(BROWSERS, browser_id, call("scroll", dy, dx))
    print(f"wheel at {target.get('selector') or f'({x}, {y})'!r}  ({x}, {y})  {count} notch{'es' if count > 1 else ''} {direction}"
          + (f" over {duration_ms:g} ms" if count > 1 else ""))


def cmd_browser_touchpad(browser_id: str, target: dict, dx: float, dy: float, duration_ms: float) -> None:
    distance = math.hypot(dx, dy)
    if not distance:
        fail("give a distance: --dx, --dy or both")
    if not 0 < duration_ms <= _TOUCHPAD_MAX_MS:
        fail(f"--duration of touchpad must be above 0 and at most {_TOUCHPAD_MAX_MS} ms")
    speed = round(distance * 1000 / duration_ms, 6)
    if speed < 1:
        fail(f"{distance:g} px is too short for {duration_ms:g} ms: the browser scrolls at least 1 px/s")
    speed = math.ceil(speed)  # whole px/s only; up, so that it never takes longer than asked
    x, y = _point(browser_id, target)
    rpc(BROWSERS, browser_id, call("mouse_move", x, y))
    took_ms = distance * 1000 / speed
    rpc(BROWSERS, browser_id, call("touchpad", x, y, dx, dy, speed), timeout=took_ms / 1000 + 30)
    print(f"touchpad at {target.get('selector') or f'({x}, {y})'!r}  ({x}, {y})  sent dx={dx:g} dy={dy:g}"
          f"  at {speed} px/s = {took_ms:.0f} ms (asked: {duration_ms:g} ms)")


def cmd_browser_type(browser_id: str, text: str) -> None:
    rpc(BROWSERS, browser_id, call("insert_text", text))
    display = repr(text) if len(text) < 60 else repr(text[:57]) + "…"
    print(f"typed {display}")


def cmd_browser_key(browser_id: str, key: str, modifiers: int) -> None:
    keysym = _KEYSYMS.get(key) or (ord(key) if len(key) == 1 else None)
    if keysym is None:
        fail(f"unknown key {key!r}")
    held = _modifier_keysyms(modifiers)
    _press(browser_id, held, True)
    _press(browser_id, [keysym], True)
    _press(browser_id, [keysym], False)
    _press(browser_id, held, False)
    print(f"sent key {key!r}" + (f"  modifiers={modifiers}" if modifiers else ""))


def cmd_browser_downloads(browser_id: str) -> None:
    files = rpc(BROWSERS, browser_id, call("downloads")) or []
    if not files:
        print("no downloads (open a file's URL with `mrgr browser navigate`)")
        return
    for f in files:
        state = "" if f.get("complete") else "  (downloading)"
        print(f"  {f['name']}  {_size(f.get('size') or 0)}{state}")


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / (1024 * 1024):.1f} MB"


def cmd_browser_upload(browser_id: str, selector: str, names: list[str]) -> None:
    done = rpc(BROWSERS, browser_id, call("upload_files", selector, names))
    print(f"set on {selector}: {', '.join(done or [])}")


def cmd_browser_drop(browser_id: str, selector: str, names: list[str]) -> None:
    done = rpc(BROWSERS, browser_id, call("drop_files", selector, names))
    print(f"dropped on {selector}: {', '.join(done or [])}")


def cmd_browser_download(browser_id: str, url: str) -> None:
    f = rpc(BROWSERS, browser_id, call("download", url), timeout=180.0)
    print(f"downloaded {f.get('name')}" + (f" ({_size(f['size'])})" if f.get("size") is not None else ""))


def cmd_browser_eval(browser_id: str, script: str) -> None:
    """Run `script` in the page (promises are awaited); print the result, objects as JSON."""
    if not script.strip():
        fail("give the script as arguments or with --file=<path>")
    result = rpc(BROWSERS, browser_id, call("execute_js", script), timeout=60.0)
    if result.get("error"):
        fail(f"page script failed: {result['error']}")
    print(result.get("result"))


def cmd_browser_console(browser_id: str, limit: int, filter_text: str, clear: bool) -> None:
    entries = rpc(BROWSERS, browser_id, call("get_console_log")) or []
    total = len(entries)
    needle = filter_text.lower()
    if needle:
        entries = [e for e in entries if needle in str(e.get("text", "")).lower()]
    entries = entries[-max(1, limit):]
    for e in entries:
        ts = float(e.get("timestamp") or 0)
        if ts > 1e11:  # CDP console timestamps are in ms, eval echoes in s
            ts /= 1000
        when = time.strftime("%H:%M:%S", time.gmtime(ts)) + f".{int(ts * 1000) % 1000:03d}" if ts else "--:--:--"
        text = str(e.get("text", "")).replace("\n", "\n" + " " * 23)
        print(f"{when}  {str(e.get('level', 'log')):<9}  {text}")
    print(f"showing {len(entries)} entr{'y' if len(entries) == 1 else 'ies'}  (total in log: {total}, times UTC)",
          file=sys.stderr)
    if clear:
        rpc(BROWSERS, browser_id, call("clear_console"))
        print("log cleared", file=sys.stderr)
