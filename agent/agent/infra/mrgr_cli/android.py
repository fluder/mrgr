"""`mrgr android …` — this agent session's Android emulator (one per session; the user sees it in
Deploy > Android). Acts through the `android` root, bound on the server to this session."""

import base64
import os
import sys
import tempfile
import time

from .client import call, rpc
from .output import fail

ANDROID = "android"


_STEP = {"display": "starting the display", "download": "downloading", "unpack": "unpacking",
         "launch": "starting the emulator", "boot": "booting Android", "settle": "waiting for the home screen"}


def _progress(info: dict) -> str:
    """'42% (630/1480 MB)' during a download with a known size, '630 MB' without one, else ''."""
    done, total = info.get("download_done"), info.get("download_total")
    if done is None:
        return ""
    if total:
        return f"{min(done * 100 // total, 100)}% ({done >> 20}/{total >> 20} MB)"
    return f"{done >> 20} MB"


def _step(info: dict) -> str:
    """'download system-image 42% (630/1480 MB)', 'boot', ... or '' (no step: ready/stopped)."""
    step = info.get("step")
    if not step:
        return ""
    return " ".join(p for p in (step, info.get("step_target") or "", _progress(info)) if p)


def _line(info: dict) -> str:
    step = _step(info)
    msg = info.get("status_message") or ""
    if info.get("download_done") is not None and info["state"] != "failed":
        msg = ""  # the message repeats the numbers (a failure's message is the error)
    return info["state"] + (f" [{step}]" if step else "") + (f" - {msg}" if msg else "")


def cmd_android_start(wait: float) -> None:
    info = rpc(ANDROID, call("start"))
    print(f"emulator {info['id']}: {_line(info)}", file=sys.stderr)
    deadline = time.monotonic() + wait
    last = _key(info)
    while info["state"] in ("starting", "booting") and time.monotonic() < deadline:
        time.sleep(3)
        info = rpc(ANDROID, call("status")) or info
        if _key(info) != last:
            last = _key(info)
            print(f"  {_line(info)}", file=sys.stderr)
    if info["state"] == "ready":
        print(f"ready: {info['width']}x{info['height']} (coordinates for tap/swipe are in this size)")
    elif info["state"] in ("starting", "booting"):
        print(f"still {_line(info)} after {wait:.0f}s; check with `mrgr android status`")
    else:
        fail(f"emulator {_line(info)}")


def _key(info: dict) -> tuple:
    """What makes a new progress line: a new state/step/message, or the download's next 10%
    (or next 100 MB with no known size)."""
    done, total = info.get("download_done"), info.get("download_total")
    tick = None if done is None else (done * 10 // total if total else done // (100 << 20))
    msg = None if done is not None and info["state"] != "failed" else info.get("status_message")
    return info["state"], info.get("step"), info.get("step_target"), msg, tick


def cmd_android_status() -> None:
    info = rpc(ANDROID, call("status"))
    if info is None:
        print("no emulator for this session (`mrgr android start`)")
        return
    print(f"emulator {info['id']}: {_line(info)}  {info['width']}x{info['height']}")


def cmd_android_stop() -> None:
    print("stopped" if rpc(ANDROID, call("stop"), timeout=60) else "no emulator for this session")


def cmd_android_screenshot() -> None:
    png = base64.b64decode(rpc(ANDROID, call("screenshot"), timeout=60))
    fd, path = tempfile.mkstemp(prefix=f"mrgr_android_{int(time.time())}_", suffix=".png")
    with os.fdopen(fd, "wb") as f:
        f.write(png)
    print(f"{path}  ({len(png):,} bytes)")


def cmd_android_tap(x: int, y: int) -> None:
    rpc(ANDROID, call("tap", x, y))


def cmd_android_swipe(x1: int, y1: int, x2: int, y2: int, ms: int) -> None:
    rpc(ANDROID, call("swipe", x1, y1, x2, y2, ms), timeout=30 + ms / 1000)


def cmd_android_type(text: str) -> None:
    rpc(ANDROID, call("type_text", text), timeout=120)


def cmd_android_key(key: str) -> None:
    rpc(ANDROID, call("key", key))


def cmd_android_shell(command: str) -> None:
    res = rpc(ANDROID, call("shell", command), timeout=150)
    sys.stdout.write(res["output"])
    if res["exit_code"]:
        sys.exit(res["exit_code"] if 0 < res["exit_code"] < 256 else 1)


_PIECE = 256 * 1024  # raw bytes per upload call (one websocket frame, base64-encoded)


def cmd_android_install(apk: str) -> None:
    """Read the APK here (inside the member's jail) and send it in pieces; the server installs it."""
    if not os.path.isfile(apk):
        fail(f"no such file: {apk}")
    size = os.path.getsize(apk)
    rpc(ANDROID, call("install_begin", size))
    with open(apk, "rb") as f:
        while piece := f.read(_PIECE):
            rpc(ANDROID, call("install_append", base64.b64encode(piece).decode("ascii")))
    print(rpc(ANDROID, call("install_finish"), timeout=330))
