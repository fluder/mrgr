"""X display helpers shared by every X session (browser, Android emulator, ...): CVT modelines for
RandR resizes and the ffmpeg x11grab -> RTSP command. Stdlib only: the browser jail's host
process (agent.infra.browser.host) imports it inside the jail."""

from __future__ import annotations

import math


def cvt_modeline(width: int, height: int, refresh: float = 60.0) -> list[str]:
    """VESA CVT v1.1 standard-blanking modeline timing parameters (as ``cvt`` prints them).

    K=128, so C'=30 and M'=300 in the blanking duty-cycle formula. Verified against cvt(1) for
    1280x720, 1920x1080, 1024x768, 390x844, ...
    """
    CELL = 8
    MIN_VSYNC_BP = 550.0  # µs
    MIN_V_PORCH = 3
    H_SYNC_PCT = 8
    C_PRIME = 30.0
    M_PRIME = 300.0

    h_pixels = int(math.ceil(width / CELL)) * CELL
    if h_pixels * 3 == height * 4:
        v_sync = 4       # 4:3
    elif h_pixels * 9 == height * 16:
        v_sync = 5       # 16:9
    elif h_pixels * 10 == height * 16:
        v_sync = 6       # 16:10
    elif h_pixels * 4 == height * 5:
        v_sync = 7       # 5:4
    else:
        v_sync = 10

    h_period_est = (1_000_000.0 / refresh - MIN_VSYNC_BP) / (height + MIN_V_PORCH)
    vsync_bp = math.floor(MIN_VSYNC_BP / h_period_est) + 1
    v_total = height + MIN_V_PORCH + vsync_bp
    duty = C_PRIME - M_PRIME * h_period_est / 1000.0
    h_blank = int(math.floor(h_pixels * duty / (100.0 - duty) / (2 * CELL))) * 2 * CELL
    h_total = h_pixels + h_blank
    h_sync = int(math.floor(H_SYNC_PCT / 100.0 * h_total / CELL)) * CELL
    h_fp = h_blank // 2 - h_sync
    pixel_clock = math.floor(h_total / h_period_est / 0.25) * 0.25  # MHz, floored to 0.25

    h_ss = h_pixels + h_fp
    h_se = h_ss + h_sync
    v_ss = height + MIN_V_PORCH
    v_se = v_ss + v_sync
    return [
        f"{pixel_clock:.2f}",
        str(h_pixels), str(h_ss), str(h_se), str(h_total),
        str(height), str(v_ss), str(v_se), str(v_total),
        "-hsync", "+vsync",
    ]


def ffmpeg_argv(display: str, width: int, height: int, framerate: int, bitrate: int, rtsp_url: str) -> list[str]:
    return [
        "ffmpeg", "-loglevel", "warning",
        "-f", "x11grab",
        "-video_size", f"{width & ~1}x{height & ~1}",  # libx264 refuses odd sizes (375x667)
        "-framerate", str(framerate),
        "-draw_mouse", "0",
        "-i", display,
        "-vf", "format=yuv420p",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-g", str(max(1, framerate // 2)),
        "-b:v", f"{bitrate}k",
        "-f", "rtsp",
        "-rtsp_transport", "tcp",
        rtsp_url,
    ]


def small_ffmpeg_argv(display: str, width: int, height: int, rtsp_url: str) -> list[str]:
    """The small video of a display: all of it, scaled down into 432x432 (never up), 5 fps, a key
    frame every 2 s."""
    return [
        "ffmpeg", "-nostdin", "-nostats", "-loglevel", "error",
        "-f", "x11grab",
        "-video_size", f"{width & ~1}x{height & ~1}",
        "-framerate", "5",
        "-draw_mouse", "0",
        "-probesize", "32",  # starts sooner: at 5 fps it would first wait for some frames
        "-i", display,
        "-vf", "scale='min(432,iw)':'min(432,ih)':force_original_aspect_ratio=decrease"
               ":force_divisible_by=2,format=yuv420p",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-tune", "zerolatency",
        "-threads", "1",
        "-g", "10",
        "-b:v", "100k", "-maxrate", "100k", "-bufsize", "100k",
        "-f", "rtsp",
        "-rtsp_transport", "tcp",
        rtsp_url,
    ]


def _url_password(url: str) -> str:
    userinfo, at, _ = url.partition("://")[2].partition("/")[0].rpartition("@")
    return userinfo.partition(":")[2] if at else ""


def redact_url(url: str) -> str:
    """``url`` with the password of its user info masked: safe to log."""
    password = _url_password(url)
    return url.replace(":" + password + "@", ":***@", 1) if password else url


async def relay_stderr(stream, url: str, log) -> None:
    """Pass a publisher's stderr lines to ``log`` with ``url``'s password masked (ffmpeg prints
    its output URL in errors)."""
    password = _url_password(url)
    async for line in stream:
        text = line.decode(errors="replace").rstrip()
        log(text.replace(password, "***") if password else text)


async def stderr_tail(stream, url: str) -> str:
    """Read a publisher's stderr to its end (the pipe never fills up); returns the last of it, with
    ``url``'s password masked."""
    tail = b""
    while chunk := await stream.read(4096):
        tail = (tail + chunk)[-4096:]
    text = tail.decode(errors="replace").strip()
    password = _url_password(url)
    return (text.replace(password, "***") if password else text)[-300:]


REFRESH_RATES = (60, 120)  # display refresh rates (Hz) an X session may run at


class RandR:
    """Resizes an X display and sets its refresh rate (a CVT mode per size and rate; Chromium
    paces requestAnimationFrame by it). The mode is created on a connection that stays open: a mode made
    by a client that exits is gone again, so ``xrandr --newmode`` in a subprocess never worked.
    xrandr then adds it and switches to it (it orders the CRTC/screen-size changes itself).
    Blocking: call it from a worker thread."""

    def __init__(self, display: str, env: dict[str, str]) -> None:
        self.display = display
        self.env = env
        self.xd = None  # the persistent connection (python-xlib, imported on first use)
        self._modes: set[str] = set()

    def connect(self) -> None:
        if self.xd is None:
            from Xlib import display as xdisplay
            self.xd = xdisplay.Display(self.display)

    def resize(self, width: int, height: int, refresh: int = 60) -> None:
        import subprocess
        self.connect()

        def xrandr(*args: str) -> str:
            r = subprocess.run(["xrandr", *args], env=self.env, capture_output=True, text=True, timeout=10)
            if r.returncode != 0:
                raise RuntimeError(f"xrandr {' '.join(args)}: {r.stderr.strip()}")
            return r.stdout

        def output() -> str:
            return next((ln.split()[0] for ln in xrandr().splitlines()
                         if ln and not ln[0].isspace() and not ln.startswith("Screen")), "screen")

        if refresh not in REFRESH_RATES:
            raise ValueError(f"refresh rate must be one of {REFRESH_RATES}, not {refresh!r}")
        name = f"mrgr_{width}x{height}" if refresh == 60 else f"mrgr_{width}x{height}_{refresh}"
        if name not in self._modes:
            p = cvt_modeline(width, height, float(refresh))
            clock, hd, hss, hse, ht, vd, vss, vse, vt = p[:9]
            mode = dict(id=0, width=int(hd), height=int(vd), dot_clock=int(float(clock) * 1e6),
                        h_sync_start=int(hss), h_sync_end=int(hse), h_total=int(ht), h_skew=0,
                        v_sync_start=int(vss), v_sync_end=int(vse), v_total=int(vt),
                        name_length=len(name), flags=0x2 | 0x4)  # -hsync +vsync
            self.xd.screen().root.xrandr_create_mode(mode, name)
            self.xd.sync()
            self._modes.add(name)
            xrandr("--addmode", output(), name)
        xrandr("--output", output(), "--mode", name)

    def close(self) -> None:
        if self.xd is not None:
            try:
                self.xd.close()
            except Exception:  # noqa: BLE001
                pass
            self.xd = None
