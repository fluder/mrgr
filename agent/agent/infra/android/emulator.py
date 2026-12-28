"""Android emulators on X sessions.

Each emulator runs on its own X session (agent.infra.xsession: Xvfb + the stream pipeline the
browser uses), in the agent pod itself (no jail; needs /dev/kvm for usable speed, else it falls
back to software emulation).

The SDK is installed on first use into a persistent folder (``MRGR_ANDROID_SDK``, default
``<data root>/android-sdk``): emulator, platform-tools (adb) and one x86_64 Google APIs system
image (it brings Chrome), as
zips straight from Google's SDK repository (no Java/sdkmanager needed), checked against their
SHA-1. One read-only AVD is shared by all emulators (``-read-only``: each run starts clean).

A read-only run keeps its writable copies (qcow2 overlays, hundreds of MB) in the emulator's
temp folder. Each emulator gets its own (``ANDROID_TMP`` = ``RUN_ROOT/<session id>``), removed
when it stops; folders left by an earlier agent process are removed before its first emulator.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shlex
import shutil
import signal
import tempfile
import time
import xml.etree.ElementTree as ET
from typing import Callable, Optional

import agent.settings as settings
from agent.infra.cpu import is_arm64
from agent.infra.xsession.session import XSession, XSessionManager
from agent.log import browser as logger

SDK_ROOT = os.getenv("MRGR_ANDROID_SDK") or os.path.join(settings.DATA_ROOT, "android-sdk")
API = 34
# Google APIs image: AOSP plus Google apps, incl. Chrome; still a debuggable build (adb root).
TAG = "google_apis"
SYSTEM_IMAGE = f"system-images;android-{API};{TAG};x86_64"
AVD_NAME = f"mrgr_api{API}"
REPO = "https://dl.google.com/android/repository/"
SYSIMG_REPO = REPO + f"sys-img/{TAG}/"

WIDTH, HEIGHT, DENSITY = 720, 1280, 320
BOOT_TIMEOUT = float(os.getenv("MRGR_ANDROID_BOOT_TIMEOUT") or 600)
IDLE_TIMEOUT = float(os.getenv("MRGR_ANDROID_IDLE_MINUTES") or 30) * 60
_IDLE_CHECK = 30
# Per-emulator temp folders (the emulator honours ANDROID_TMP; without it, it uses
# /tmp/android-<user>, shared by all emulators: the place older versions of this code left).
RUN_ROOT = os.path.join(tempfile.gettempdir(), "mrgr-android")
_SHARED_TMP = "/tmp/android-" + (os.getenv("USER") or "unknown")  # the emulator's fixed default

# Where each package goes in the SDK folder and how its zip's top folder is named.
_PACKAGES = {
    "platform-tools": (REPO + "repository2-3.xml", "platform-tools", "platform-tools"),
    "emulator": (REPO + "repository2-3.xml", "emulator", "emulator"),
    SYSTEM_IMAGE: (SYSIMG_REPO + "sys-img2-3.xml", f"system-images/android-{API}/{TAG}/x86_64", "x86_64"),
}

# status(state, message, step=..., target=..., done=..., total=...): see Progress below.
Status = Callable[..., None]

# Start steps (`step`), in order. download/unpack name their package in `target`
# (emulator | platform-tools | system-image); download also reports bytes (`done`, `total`).
# The archive's SHA-1 is computed while it downloads, so there is no separate verify wait.
STEPS = ("display", "download", "unpack", "launch", "boot", "settle")

_PUSH_PERCENT = 1          # progress pushes: on each whole percent ...
_PUSH_BYTES = 16 << 20     # ... or, with no known total, every 16 MB


def _target(path: str) -> str:
    return path if path in ("emulator", "platform-tools") else "system-image"


def _env() -> dict[str, str]:
    home = os.path.join(SDK_ROOT, "home")
    return {**os.environ, "ANDROID_SDK_ROOT": SDK_ROOT, "ANDROID_HOME": SDK_ROOT,
            "ANDROID_AVD_HOME": os.path.join(SDK_ROOT, "avd"), "ANDROID_USER_HOME": home,
            "ANDROID_EMULATOR_HOME": home, "HOME": home}


def adb_path() -> str:
    return os.path.join(SDK_ROOT, "platform-tools", "adb")


# ── SDK install ──────────────────────────────────────────────────────────────

_install_lock = asyncio.Lock()


def _archive(xml_text: str, path: str) -> tuple[str, Optional[int], str]:
    """(file, size or None, sha1) of the Linux x86_64 archive of the stable revision of `path`."""
    root = ET.fromstring(xml_text)
    for p in root.iter():
        if not p.tag.endswith("remotePackage") or p.get("path") != path:
            continue
        channel = p.find("channelRef")
        if channel is not None and channel.get("ref") != "channel-0":
            continue
        for a in p.iter("archive"):
            os_ = a.find("host-os")
            arch = a.find("host-arch")
            if os_ is not None and os_.text != "linux":
                continue
            if arch is not None and arch.text not in ("x64", "x86_64"):
                continue
            c = a.find("complete")
            size = c.findtext("size")
            return (c.find("url").text, int(size) if size and size.strip().isdigit() else None,
                    c.find("checksum").text)
    raise RuntimeError(f"Android SDK repository has no Linux archive for {path}")


async def ensure_sdk(status: Status) -> None:
    """Install whatever of the SDK is missing (once; concurrent callers wait)."""
    async with _install_lock:
        import httpx
        os.makedirs(SDK_ROOT, exist_ok=True)
        xml_cache: dict[str, str] = {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as client:
            for path, (xml_url, dest, top) in _PACKAGES.items():
                final = os.path.join(SDK_ROOT, dest)
                if os.path.exists(os.path.join(final, ".mrgr-installed")):
                    continue
                if xml_url not in xml_cache:
                    status("starting", f"reading the Android SDK repository for {_target(path)}",
                           step="download", target=_target(path))
                    r = await client.get(xml_url)
                    r.raise_for_status()
                    xml_cache[xml_url] = r.text
                name, size, sha1 = _archive(xml_cache[xml_url], path)
                await _download_and_unpack(client, xml_url.rsplit("/", 1)[0] + "/" + name, size, sha1,
                                           final, top, _target(path), status)
        _ensure_avd()


async def _download_and_unpack(client, url: str, size: Optional[int], sha1: str, final: str, top: str,
                               label: str, status: Status) -> None:
    """Download (size: from the repository XML; else the response's Content-Length; else unknown),
    check the SHA-1, unpack. Progress goes out per whole percent (or per 16 MB with no size)."""
    tmp = os.path.join(SDK_ROOT, ".tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    zip_path = os.path.join(tmp, "pkg.zip")
    digest = hashlib.sha1()

    def report(done: int, total: Optional[int]) -> None:
        if total:
            text = f"downloading {label}: {min(done * 100 // total, 100)}% of {total >> 20} MB"
        else:
            text = f"downloading {label}: {done >> 20} MB"
        status("starting", text, step="download", target=label, done=done, total=total)

    async with client.stream("GET", url) as r:
        r.raise_for_status()
        if not size:
            length = r.headers.get("content-length", "")
            size = int(length) if length.isdigit() and int(length) > 0 else None
        logger.info("android: downloading %s (%s)", url, f"{size >> 20} MB" if size else "size unknown")
        done, mark = 0, -1
        report(0, size)
        with open(zip_path, "wb") as f:
            async for chunk in r.aiter_bytes(1 << 20):
                f.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                now_mark = done * 100 // (size * _PUSH_PERCENT) if size else done // _PUSH_BYTES
                if now_mark != mark:
                    mark = now_mark
                    report(done, size)
        report(done, size)
    if digest.hexdigest() != sha1:
        raise RuntimeError(f"{url}: SHA-1 mismatch (got {digest.hexdigest()}, want {sha1})")
    status("starting", f"unpacking {label}", step="unpack", target=label)
    # unzip(1), not zipfile: it keeps the executables' modes.
    proc = await asyncio.create_subprocess_exec("unzip", "-q", zip_path, "-d", tmp,
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"unzip {label}: {err.decode(errors='replace')[-300:]}")
    shutil.rmtree(final, ignore_errors=True)
    os.makedirs(os.path.dirname(final), exist_ok=True)
    os.rename(os.path.join(tmp, top), final)
    open(os.path.join(final, ".mrgr-installed"), "w").close()
    shutil.rmtree(tmp, ignore_errors=True)
    logger.info("android: installed %s into %s", label, final)


def _ensure_avd() -> None:
    avd_home = os.path.join(SDK_ROOT, "avd")
    avd_dir = os.path.join(avd_home, f"{AVD_NAME}.avd")
    os.makedirs(avd_dir, exist_ok=True)
    os.makedirs(os.path.join(SDK_ROOT, "home"), exist_ok=True)
    os.makedirs(os.path.join(SDK_ROOT, "platforms"), exist_ok=True)  # older emulators look for it
    with open(os.path.join(avd_home, f"{AVD_NAME}.ini"), "w") as f:
        f.write(f"avd.ini.encoding=UTF-8\npath={avd_dir}\npath.rel=avd/{AVD_NAME}.avd\ntarget=android-{API}\n")
    config = {
        "avd.ini.encoding": "UTF-8", "AvdId": AVD_NAME, "avd.ini.displayname": AVD_NAME,
        "abi.type": "x86_64", "hw.cpu.arch": "x86_64", "hw.cpu.ncore": "2",
        "image.sysdir.1": f"system-images/android-{API}/{TAG}/x86_64/", "tag.id": TAG,
        "hw.lcd.width": str(WIDTH), "hw.lcd.height": str(HEIGHT), "hw.lcd.density": str(DENSITY),
        "hw.ramSize": "2048", "disk.dataPartition.size": "4G", "hw.keyboard": "yes",
        "hw.gpu.enabled": "yes", "hw.gpu.mode": "swiftshader_indirect", "showDeviceFrame": "no",
        "hw.audioInput": "no", "hw.audioOutput": "no", "fastboot.forceColdBoot": "yes",
    }
    with open(os.path.join(avd_dir, "config.ini"), "w") as f:
        f.writelines(f"{k}={v}\n" for k, v in config.items())
    # The device window at the display's top-left (with -fixed-scale: 1:1), so the X display's
    # WxH corner is exactly the device screen: stream, X input and device coordinates agree.
    # The emulator's side toolbar opens right of it, outside the display.
    with open(os.path.join(avd_dir, "emulator-user.ini"), "w") as f:
        f.write("window.x = 0\nwindow.y = 0\nwindow.scale = 1\n")


def _png_all_black(png: bytes) -> bool:
    """True for a PNG that looks like a black frame: its decoded data has only filter-type bytes,
    zeros and 0xff (opaque alpha). A pure white screen can match too: it then costs only retries."""
    import struct
    import zlib
    if not png.startswith(b"\x89PNG"):
        return False
    pos, idat = 8, []
    while pos + 8 <= len(png):
        length, kind = struct.unpack(">I4s", png[pos:pos + 8])
        if kind == b"IDAT":
            idat.append(png[pos + 8:pos + 8 + length])
        pos += 12 + length
    try:
        data = zlib.decompress(b"".join(idat))
    except zlib.error:
        return False
    return bool(data) and not data.translate(None, b"\x00\x01\x02\x03\x04\xff")


# ── emulators ────────────────────────────────────────────────────────────────

def _run_dir(session_id: str) -> str:
    """The emulator's own temp folder: a direct child of RUN_ROOT whatever the id holds."""
    return os.path.join(RUN_ROOT, session_id.replace(os.sep, "_").lstrip(".") or "_")


def _is_our_emulator(pid: int) -> bool:
    """An emulator process (launcher, qemu, crash handler) of this SDK that runs our AVD or one of
    our run folders. Only processes we can read (same user) can match."""
    try:
        exe = os.readlink(f"/proc/{pid}/exe")
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv = f.read().split(b"\0")
        with open(f"/proc/{pid}/environ", "rb") as f:
            env = f.read().split(b"\0")
    except OSError:
        return False
    if not exe.startswith(os.path.join(SDK_ROOT, "emulator") + os.sep):
        return False
    runs_our_avd = any(a == b"-avd" and b == AVD_NAME.encode() for a, b in zip(argv, argv[1:]))
    tmp_prefix = ("ANDROID_TMP=" + RUN_ROOT + os.sep).encode()
    return runs_our_avd or any(e.startswith(tmp_prefix) for e in env)


def _kill_orphan_emulators(owned: set[int]) -> None:
    """Kill emulator processes left running by an earlier agent process (not in `owned`)."""
    me = os.getpid()
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) in owned or int(name) == me:
            continue
        pid = int(name)
        if _is_our_emulator(pid):
            logger.info("android: killing an emulator process left by an earlier run (pid %s)", pid)
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError as e:
                logger.info("android: could not kill pid %s: %s", pid, e)


def _remove_orphans(owned: set[int]) -> None:
    """Remove what earlier agent processes left: their emulator processes (`owned`: pids of this
    process's emulators, kept), then the whole RUN_ROOT and the shared folder older versions used.
    Call before this process starts its first emulator: every run folder there is an orphan."""
    _kill_orphan_emulators(owned)
    for path in (RUN_ROOT, _SHARED_TMP):
        if os.path.isdir(path):
            logger.info("android: removing emulator files left by an earlier run: %s", path)
            shutil.rmtree(path, ignore_errors=True)


class Emulator:
    def __init__(self, manager: "EmulatorManager", session_id: str, port: int) -> None:
        self._manager = manager
        self.session_id = session_id
        self.port = port                      # console port; adb is port + 1
        self.serial = f"emulator-{port}"
        self.x: XSession | None = None
        self.proc: asyncio.subprocess.Process | None = None
        self.state = "starting"
        self.status_message: str | None = None
        self._status: Status = lambda *a, **k: None
        self.width, self.height = WIDTH, HEIGHT
        self.last_used = time.monotonic()
        self._injector = None
        self._stopped = False
        self.tmp_dir = _run_dir(session_id)

    @property
    def is_alive(self) -> bool:
        if self._stopped or self.state == "failed":
            return False
        return self.proc is None or self.proc.returncode is None

    def touch(self) -> None:
        self.last_used = time.monotonic()

    async def start(self, status: Status) -> None:
        """Display, SDK (first time), emulator, boot. Ends in state ready or failed."""
        self._status = status
        try:
            if is_arm64():
                raise RuntimeError("The Android emulator is not available on ARM machines: "
                                   "Google has no emulator for Linux arm64.")
            self._set(status, "starting", "starting the display", step="display")
            side = max(self.width, self.height)  # room for both orientations
            # A square screen fits the device window 1:1 in both orientations (the emulator scales
            # its window down to fit the screen); stream and screenshots capture the device corner.
            self.x = await self._manager.xsessions.create(f"android-{self.session_id}", width=side,
                                                          height=side, screen=f"{side}x{side}")
            self.x.capture(self.width, self.height)
            await ensure_sdk(lambda s, m, **p: self._set(status, s, m, **p))
            if self._stopped:
                return
            self._set(status, "starting", "starting the emulator", step="launch")
            kvm = os.access("/dev/kvm", os.R_OK | os.W_OK)
            argv = [os.path.join(SDK_ROOT, "emulator", "emulator"), "-avd", AVD_NAME, "-read-only",
                    "-port", str(self.port), "-no-audio", "-no-snapshot", "-no-boot-anim",
                    "-gpu", "swiftshader_indirect", "-fixed-scale", "-no-nested-warnings", "-no-mouse-reposition", "-accel", "on" if kvm else "off"]
            os.makedirs(self.tmp_dir, exist_ok=True)
            self.proc = await asyncio.create_subprocess_exec(
                *argv, env={**_env(), "DISPLAY": self.x.display, "ANDROID_TMP": self.tmp_dir}, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            asyncio.create_task(self._drain())
            logger.info("android: emulator started (session=%s display=%s serial=%s kvm=%s pid=%s)",
                        self.session_id, self.x.display, self.serial, kvm, self.proc.pid)
            self._set(status, "booting", "Android is booting" + ("" if kvm else
                      " (no /dev/kvm: software emulation, this takes minutes)"), step="boot")
            await self._wait_boot()
            if self.proc.returncode is not None:
                raise RuntimeError(f"the emulator exited (code {self.proc.returncode}) while booting")
            self._set(status, "ready", None)
            self.touch()
            asyncio.create_task(self._watch_exit(status))
        except Exception as e:
            logger.warning("android: start failed (session=%s): %r", self.session_id, e)
            # Some errors (e.g. httpx timeouts) have no text: name the error type then.
            self._set(status, "failed", (str(e).strip() or type(e).__name__)[:500])
            await self.stop()
            self.state = "failed"

    async def stop(self) -> None:
        self._stopped = True
        if self.proc is not None and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 10)
            except asyncio.TimeoutError:
                self.proc.kill()
                await self.proc.wait()
        # The process is gone (or never ran): its files go with it, however it ended.
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        if self._injector is not None:
            self._injector.close()
            self._injector = None
        if self.x is not None:
            await self._manager.xsessions.destroy(self.x.session_id)
        self._manager._forget(self)
        if self.state != "failed":
            self.state = "stopped"
        logger.info("android: emulator stopped (session=%s)", self.session_id)

    # ── adb ──────────────────────────────────────────────────────────────────

    async def adb(self, *args: str, timeout: float = 60, stdin: bytes | None = None) -> bytes:
        """Run adb against this emulator; returns stdout, raises with stderr on failure."""
        proc = await asyncio.create_subprocess_exec(
            adb_path(), "-s", self.serial, *args, env=_env(),
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(stdin), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError(f"adb {' '.join(args[:3])}: timed out after {timeout:.0f} s") from None
        if proc.returncode != 0:
            raise RuntimeError(f"adb {' '.join(args[:3])}: {(err or out).decode(errors='replace').strip()[-500:]}")
        return out

    async def screenshot(self) -> bytes:
        """PNG of the device screen (device pixels, the coordinates tap/swipe take). With host-side
        (swiftshader) rendering `screencap` returns an all-black frame now and then: retry those."""
        self._ready()
        png = b""
        for attempt in range(4):
            png = await self.adb("exec-out", "screencap", "-p")
            if not _png_all_black(png):
                return png
            await asyncio.sleep(0.5)
        logger.info("android: screenshot still black after retries (session=%s)", self.session_id)
        return png

    async def keyevent(self, key: str) -> None:
        self._ready()
        await self.adb("shell", "input", "keyevent", key)

    async def type_text(self, text: str) -> None:
        """Type through the emulator's hardware keyboard (console `event text`): the guest's
        `input text` drops characters in real fields. Non-ASCII text falls back to `input text`."""
        self._ready()
        for i, line in enumerate(text.split("\n")):
            if i:
                await self.adb("shell", "input", "keyevent", "KEYCODE_ENTER")
            if not line:
                continue
            if line.isascii():
                for k in range(0, len(line), 100):  # console lines are short
                    await self.adb("emu", "event", "text", line[k:k + 100])
            else:
                await self.adb("shell", "input", "text", shlex.quote(line.replace(" ", "%s")))

    async def tap(self, x: int, y: int) -> None:
        self._ready()
        await self.adb("shell", "input", "tap", str(int(x)), str(int(y)))

    async def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        self._ready()
        await self.adb("shell", "input", "swipe", *(str(int(v)) for v in (x1, y1, x2, y2, ms)))

    async def shell(self, command: str, timeout: float = 120) -> tuple[int, str]:
        """Run a device shell command: (exit code, stdout+stderr). A failing command is a result, not an error."""
        self._ready()
        out = await self.adb("shell", f"({command}) 2>&1; echo \"__mrgr_exit=$?\"", timeout=timeout)
        text = out.decode(errors="replace")
        body, _, code = text.rstrip().rpartition("__mrgr_exit=")
        return (int(code) if code.isdigit() else -1), body

    async def install(self, apk_path: str) -> str:
        """Install (or replace) an APK from a local file; returns adb's output."""
        self._ready()
        out = await self.adb("install", "-r", "-t", "-g", apk_path, timeout=300)
        self.touch()
        return out.decode(errors="replace").strip()

    async def rotate(self) -> None:
        """Turn the device a quarter: the emulator window turns too, so the display and stream follow."""
        self._ready()
        await self.adb("emu", "rotate")
        self.width, self.height = self.height, self.width
        x = self.x
        streaming, url = x.is_streaming, x.rtsp_url
        if streaming:
            await x.stop_stream()
        x.capture(self.width, self.height)
        if streaming and url:
            await x.start_stream(url)

    def injector(self):
        """X input into the emulator window (mouse = touch), like the browser's."""
        self.touch()
        if self._injector is None:
            if self.x is None:
                raise RuntimeError("the emulator's display isn't running")
            from agent.infra.browser.input import InputInjector
            self._injector = InputInjector(self.x.display)
        return self._injector

    def prolong_stream(self) -> None:
        self.touch()
        if self.x is not None:
            self._manager.xsessions.prolong_stream(self.x.session_id)

    def _set(self, status: Status, state: str, message: str | None, **progress) -> None:
        self.state, self.status_message = state, message
        status(state, message, **progress)

    async def _watch_exit(self, status: Status) -> None:
        """An emulator that exits by itself (crash, or the OOM killer: qemu is the pod's biggest
        process) is reported as failed with the reason, not as a silent stop."""
        rc = await self.proc.wait()
        if self._stopped:
            return
        why = " - killed, most likely out of memory" if rc == -9 else ""
        logger.warning("android: emulator exited by itself (session=%s rc=%s)", self.session_id, rc)
        self._set(status, "failed", f"the emulator exited (code {rc}){why}; `mrgr android start` starts a new one")
        await self.stop()

    async def _drain(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        async for raw in self.proc.stdout:
            line = raw.decode(errors="replace").rstrip()
            if line:
                logger.debug("android[%s]: %s", self.session_id, line[:500])

    async def _wait_boot(self) -> None:
        deadline = time.monotonic() + BOOT_TIMEOUT
        while time.monotonic() < deadline:
            if self.proc.returncode is not None:
                raise RuntimeError(f"the emulator exited (code {self.proc.returncode}) while booting")
            try:
                out = await self.adb("shell", "getprop", "sys.boot_completed", timeout=10)
                if out.strip() == b"1":
                    self._set(self._status, "booting", "Android has booted, waiting for the home screen", step="settle")
                    await self._hide_error_dialogs()
                    await self._wait_settled()
                    return
            except RuntimeError:
                pass  # adb not connected yet
            await asyncio.sleep(2)
        raise RuntimeError(f"Android didn't finish booting in {BOOT_TIMEOUT:.0f} s")

    async def _wait_settled(self, limit: float = 90) -> None:
        """sys.boot_completed comes before Android has settled: the launcher isn't drawn yet (black
        screen) and a 'system isn't responding' dialog often pops up. Wait until the launcher has
        focus and two screenshots in a row aren't black; dismiss ANR/crash dialogs on the way
        (BACK = 'Wait'). Never fails: ready anyway after `limit` (logged)."""
        t0 = time.monotonic()
        deadline = t0 + limit
        drawn = 0
        while time.monotonic() < deadline and self.proc.returncode is None:
            try:
                focus = (await self.adb("shell", "dumpsys window | grep -m1 mCurrentFocus", timeout=10)).decode(errors="replace")
                if "Not Responding" in focus or "isn't responding" in focus or "Application Error" in focus:
                    logger.info("android: dismissing a dialog after boot (session=%s): %s", self.session_id, focus.strip()[:200])
                    await self.adb("shell", "input keyevent KEYCODE_BACK; am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS", timeout=10)
                    drawn = 0
                elif "launcher" in focus.lower() and not _png_all_black(await self.adb("exec-out", "screencap", "-p", timeout=15)):
                    drawn += 1
                    if drawn >= 2:
                        logger.info("android: settled %.0f s after boot (session=%s)", time.monotonic() - t0, self.session_id)
                        return
                else:
                    drawn = 0
            except RuntimeError:
                drawn = 0
            await asyncio.sleep(2)
        if self.proc.returncode is None:
            logger.info("android: not settled %.0f s after boot, going on (session=%s)", limit, self.session_id)

    async def _hide_error_dialogs(self) -> None:
        """No 'isn't responding' / crash popups (Android's hidden Global setting, as CI emulators
        use): a hung app is restarted instead, and the popup never blocks taps and typing. The
        setting is read on a configuration change, so nudge one (font scale there and back)."""
        try:
            await self.adb("shell", "settings put global hide_error_dialogs 1; settings put system font_scale 1.01; "
                           "settings put system font_scale 1.0", timeout=20)
        except RuntimeError as e:
            logger.info("android: hide_error_dialogs failed (session=%s): %s", self.session_id, e)

    def _ready(self) -> None:
        if self.state != "ready":
            raise RuntimeError(f"the emulator is {self.state}" + (f": {self.status_message}" if self.status_message else ""))
        self.touch()


class EmulatorManager:
    def __init__(self) -> None:
        self.xsessions = XSessionManager(stream_timeout=settings.BROWSER_STREAM_TIMEOUT)
        self._emulators: dict[str, Emulator] = {}
        self._idle_task: asyncio.Task | None = None
        # One manager per agent process, made for its first emulator: nothing here is ours yet.
        _remove_orphans({e.proc.pid for e in self._emulators.values() if e.proc is not None})

    def new(self, session_id: str) -> Emulator:
        """A new (not yet started) emulator: `await emu.start(status)`."""
        self.xsessions.start()
        if self._idle_task is None or self._idle_task.done():
            self._idle_task = asyncio.create_task(self._idle_watchdog())
        used = {e.port for e in self._emulators.values()}
        port = next(p for p in range(5554, 5682, 2) if p not in used)
        emu = Emulator(self, session_id, port)
        self._emulators[session_id] = emu
        return emu

    def get(self, session_id: str) -> Emulator | None:
        return self._emulators.get(session_id)

    def _forget(self, emu: Emulator) -> None:
        if self._emulators.get(emu.session_id) is emu:
            del self._emulators[emu.session_id]

    async def _idle_watchdog(self) -> None:
        """Stop emulators nobody used (commands, input, a watched stream) for IDLE_TIMEOUT."""
        while True:
            await asyncio.sleep(_IDLE_CHECK)
            now = time.monotonic()
            for emu in list(self._emulators.values()):
                if emu.state == "ready" and now - emu.last_used > IDLE_TIMEOUT:
                    logger.info("android: emulator idle for %.0f min, stopping (session=%s)",
                                (now - emu.last_used) / 60, emu.session_id)
                    emu.status_message = f"stopped after {IDLE_TIMEOUT / 60:.0f} min without use"
                    await emu.stop()


_manager: EmulatorManager | None = None


def emulator_manager() -> EmulatorManager:
    global _manager
    if _manager is None:
        _manager = EmulatorManager()
    return _manager
