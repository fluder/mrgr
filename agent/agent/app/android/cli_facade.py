"""`mrgr android …` on the server: the `android` chain root, bound to the calling agent session
(agent.api.handlers.cli). An agent drives only its own emulator (one per agent session), which
is listed with the user's in the project's Deploy > Android tab."""

from __future__ import annotations

import base64
import os
import tempfile
from typing import TYPE_CHECKING, Optional
from agent.shared.exposure import cli_exposed

if TYPE_CHECKING:
    from agent.app.android.android_session import AndroidSession
    from agent.app.project import Project


MAX_APK = 500 * 1024 * 1024

# APK uploads in progress, one per agent session (a new one replaces it): (temp path, declared size).
# The CLI reads the file inside the member's jail and sends it in pieces; the server never opens member paths.
_uploads: dict[str, tuple[str, int]] = {}


def _discard_upload(sid: str) -> None:
    path, _ = _uploads.pop(sid, (None, 0))
    if path:
        try:
            os.unlink(path)
        except OSError:
            pass


class AndroidCli:
    def __init__(self, project: "Project", agent_session_id: str) -> None:
        self._project = project
        self._sid = agent_session_id

    def _mine(self) -> Optional["AndroidSession"]:
        mine = [s for s in self._project.deployment.android_sessions.values() if s.agent_session_id == self._sid]
        return next((s for s in mine if s.is_alive), mine[-1] if mine else None)

    def _running(self) -> "AndroidSession":
        s = self._mine()
        if s is None or not s.is_alive:
            raise RuntimeError("no emulator running for this session: `mrgr android start`")
        return s

    @staticmethod
    def _info(s: "AndroidSession") -> dict:
        return {"id": s.id, "state": s.state, "status_message": s.status_message,
                "step": s.step, "step_target": s.step_target,
                "download_done": s.download_done, "download_total": s.download_total,
                "width": s.width, "height": s.height, "is_alive": s.is_alive}

    @cli_exposed
    async def start(self) -> dict:
        """Start this session's emulator (or return the running one); it boots in the background."""
        return self._info(await self._project.deployment.create_android_session(agent_session_id=self._sid))

    @cli_exposed
    async def status(self) -> Optional[dict]:
        s = self._mine()
        return self._info(s) if s is not None else None

    @cli_exposed
    async def stop(self) -> bool:
        _discard_upload(self._sid)
        s = self._mine()
        if s is None:
            return False
        await self._project.deployment.destroy_android_session(s.id)
        return True

    @cli_exposed
    async def screenshot(self) -> str:
        return await self._running().screenshot()

    # ── input and apps (agent only: adb on the device, not X events) ─────────

    @cli_exposed
    async def tap(self, x: int, y: int) -> None:
        await self._running()._emu.tap(x, y)

    @cli_exposed
    async def swipe(self, x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> None:
        await self._running()._emu.swipe(x1, y1, x2, y2, ms)

    @cli_exposed
    async def type_text(self, text: str) -> None:
        await self._running().insert_text(text)

    @cli_exposed
    async def key(self, key: str) -> None:
        """An Android key: a KEYCODE_* name (KEYCODE_ prefix optional, e.g. BACK, ENTER) or its number."""
        key = key.strip().upper()
        if not key.isdigit() and not key.startswith("KEYCODE_"):
            key = "KEYCODE_" + key
        await self._running()._emu.keyevent(key)

    @cli_exposed
    async def shell(self, command: str) -> dict:
        code, output = await self._running()._emu.shell(command)
        return {"exit_code": code, "output": output}

    @cli_exposed
    async def install_begin(self, size: int) -> None:
        if size > MAX_APK:
            raise ValueError(f"APK too big ({size / 1048576:.0f} MB); max {MAX_APK // 1048576} MB")
        self._running()
        _discard_upload(self._sid)
        fd, path = tempfile.mkstemp(prefix="mrgr_apk_", suffix=".apk")
        os.close(fd)
        _uploads[self._sid] = (path, size)

    @cli_exposed
    async def install_append(self, data_b64: str) -> None:
        path, size = self._upload()
        data = base64.b64decode(data_b64)
        if os.path.getsize(path) + len(data) > size:
            _discard_upload(self._sid)
            raise ValueError("APK upload is bigger than announced")
        with open(path, "ab") as f:
            f.write(data)

    @cli_exposed
    async def install_finish(self) -> str:
        path, size = self._upload()
        try:
            if os.path.getsize(path) != size:
                raise ValueError("APK upload is incomplete")
            return await self._running()._emu.install(path)
        finally:
            _discard_upload(self._sid)

    def _upload(self) -> tuple[str, int]:
        up = _uploads.get(self._sid)
        if up is None:
            raise RuntimeError("no APK upload in progress (install_begin first)")
        return up
