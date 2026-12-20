"""
Jail engine settings (the "Sandbox" tab in Settings).

One engine for every jail: agents, logins, inspection shells and browsers. The container sets
the default (``MRGR_JAIL_ENGINE``); a choice made here overrides it globally (not per project: the jail protects the host's secrets, which are the
same for every project) and is persisted in global storage. It applies to agents, logins and
browsers started afterwards; running ones keep their jail until they restart.
"""

from __future__ import annotations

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
    reason: str = Field(default="")           # why it can't run here (empty when available)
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
        s._refresh()
        return s

    @ui_exposed
    async def refresh(self) -> None:
        """For the UI: re-probe the engines."""
        self._refresh()

    @ui_exposed
    async def set_engine(self, engine: str = "") -> None:
        """Choose the engine ("" = the container default). An engine that can't run here is
        refused (it would only fail every agent and browser start)."""
        engine = (engine or "").strip().lower()
        if engine and engine != "auto":
            cls = jail_engines.classes().get(engine)
            if cls is None:
                raise ValueError(f"unknown jail engine {engine!r}")
            reason = cls.probe()
            if reason:
                raise ValueError(f"{engine} can't run here: {reason}")
        jail_engines.set_override(engine)
        self.engine = engine
        await self._storage_session.write_file(_FILE, json.dumps({"engine": engine}))
        logger.info("jail settings: engine=%r", engine or "(default)")
        self._refresh()

    def _refresh(self) -> None:
        """Re-probe the engines (cheap: file and setting checks, no jail is started)."""
        engines = {}
        for name, cls in jail_engines.classes().items():
            reason = cls.probe() or ""
            c = cls.capabilities
            engines[name] = JailEngineInfo(
                id=name, name=name, available=not reason, reason=reason, isolated=c.isolated,
                fs_model=c.fs_model, domain_allowlist=c.domain_allowlist,
                private_range_block=c.private_range_block, per_path_sockets=c.per_path_sockets,
                port_access=c.port_access, enter=c.enter, pid_isolation=c.pid_isolation, browsers=c.browsers,
            )
        self.engines = engines
        self.default_engine = jail_engines.ENV_DEFAULT
        self.effective_engine = self._effective()

    def _effective(self) -> str:
        try:
            name = jail_engines.get_engine().name
            self.error = ""
            return name
        except jail_engines.JailError as e:
            self.error = str(e)
            return jail_engines.engine_name()


jail_settings = JailSettings()  # replaced by the restored instance at startup (cli.py)
