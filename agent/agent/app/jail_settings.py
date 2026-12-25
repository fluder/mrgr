"""
Jail engine settings (the "Sandbox" tab in Settings).

One engine for every jail: agents, logins, inspection shells and browsers. The container sets
the default (``MRGR_JAIL_ENGINE``); a choice made here overrides it globally (not per project: the jail protects the host's secrets, which are the
same for every project) and is persisted in global storage. It applies to agents, logins and
browsers started afterwards; running ones keep their jail until they restart.
"""

from __future__ import annotations

import asyncio
import json
import logging

from pydantic import Field, PrivateAttr

from common import Observable, ObservableRoot
from agent.app.sandbox import Sandbox
from agent.app.sandbox_session import SandboxSession
from agent.infra.engines import jail as jail_engines
from agent.infra.engines.sandbox import get_global_storage_sandbox_engine
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

_FILE = "settings.json"


class JailEngineInfo(Observable):
    id: str = Field(default="")
    name: str = Field(default="")
    available: bool = Field(default=False)
    reason: str = Field(default="")           # why it can't run here
    isolated: bool = Field(default=False)
    fs_model: str = Field(default="")
    domain_allowlist: bool = Field(default=False)
    private_range_block: bool = Field(default=False)
    per_path_sockets: bool = Field(default=False)
    port_access: bool = Field(default=False)
    enter: str = Field(default="")
    pid_isolation: bool = Field(default=False)
    browsers: bool = Field(default=False)


class JailSettings(ObservableRoot):
    # The override chosen here ("" = use the container default).
    engine: str = Field(default="")
    # The container default, and what is in effect now.
    default_engine: str = Field(default="")
    effective_engine: str = Field(default="")
    error: str = Field(default="")            # e.g. the effective engine can't run here
    engines: dict[str, JailEngineInfo] = Field(default_factory=dict)

    _storage_session: SandboxSession = PrivateAttr()
    _first_check: asyncio.Task | None = PrivateAttr(default=None)

    def __init__(self, **data):
        super().__init__(**data)
        storage = Sandbox(engine=get_global_storage_sandbox_engine("jail_settings"), kind="storage")
        self._storage_session = storage.create_session("jail_settings")

    @classmethod
    async def restore(cls) -> "JailSettings":
        s = cls()
        try:
            saved = json.loads(await s._storage_session.read_file(_FILE))
        except Exception:
            saved = {}
        try:
            jail_engines.set_override(saved.get("engine"))  # an older file's "browser_engine" is ignored
            s.engine = saved.get("engine") or ""
        except jail_engines.JailError:
            logger.warning("jail settings: ignoring invalid saved choice %r", saved, exc_info=True)
        # Not awaited: a slow check must not hold up the agent's start. Until it is through every engine
        # can be chosen; set_engine and jail starts wait for the check themselves.
        s._show({name: None for name in jail_engines.classes()})
        s._first_check = asyncio.create_task(s._check_at_start())
        return s

    @ui_exposed
    async def refresh(self) -> None:
        """For the UI: re-probe the engines."""
        await self._refresh()

    @ui_exposed
    async def set_engine(self, engine: str = "") -> None:
        """Choose the engine ("" = the container default). Changing to an engine that
        can't run here is refused (it would only fail every agent and browser start)."""
        engine = (engine or "").strip().lower()
        if engine != self.engine:
            await jail_engines.resolve(engine or jail_engines.ENV_DEFAULT)
        jail_engines.set_override(engine)
        self.engine = engine
        await self._storage_session.write_file(_FILE, json.dumps({"engine": engine}))
        logger.info("jail settings: engine=%r", engine or "(default)")
        await self._refresh()

    async def _check_at_start(self) -> None:
        """Nobody awaits this one: what goes wrong is only seen in the log."""
        try:
            await self._refresh()
        except Exception:
            logger.exception("jail settings: checking the engines at the start failed")
        if self.error:
            logger.warning("jail settings: %s", self.error)

    async def _refresh(self) -> None:
        """Re-probe the engines (Fence's probe starts bwrap once)."""
        names = list(jail_engines.classes())
        reasons = dict(zip(names, await asyncio.gather(
            *(jail_engines.check(name, fresh=True) for name in names))))
        self._show(reasons)
        self.effective_engine = await self._effective(reasons)

    def _show(self, reasons: dict[str, str | None]) -> None:
        engines = {}
        for name, cls in jail_engines.classes().items():
            reason = reasons[name] or ""
            c = cls.capabilities
            engines[name] = JailEngineInfo(
                id=name, name=name, available=not reason, reason=reason, isolated=c.isolated,
                fs_model=c.fs_model, domain_allowlist=c.domain_allowlist,
                private_range_block=c.private_range_block, per_path_sockets=c.per_path_sockets,
                port_access=c.port_access, enter=c.enter, pid_isolation=c.pid_isolation, browsers=c.browsers,
            )
        self.engines = engines
        self.default_engine = jail_engines.ENV_DEFAULT
        self.effective_engine = self.effective_engine or jail_engines.engine_name()

    async def _effective(self, reasons: dict[str, str | None]) -> str:
        try:
            name = (await jail_engines.resolve(jail_engines.engine_name(), reasons)).name
            self.error = ""
            return name
        except jail_engines.JailError as e:
            self.error = str(e)
            return jail_engines.engine_name()


jail_settings = JailSettings()  # replaced by the restored instance at startup (cli.py)
