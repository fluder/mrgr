from __future__ import annotations

from common.tracing import traced
import asyncio
import json
import logging

from pydantic import Field, PrivateAttr

from common import ObservableRoot
from agent.app.agent import agent_home
from agent.app.sandbox import Sandbox
from agent.app.sandbox_session import SandboxSession
from agent.infra.engines.agent.acp import registry as acp_registry
from agent.infra.engines.sandbox import get_global_storage_sandbox_engine
from agent.shared.interfaces.vault_engine import IVaultEngine

from agent.shared.types import HarnessInfo

from .harness import Harness
from .vault import agents_vault, read_env
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

# The installed harnesses as a single JSON file holding a list of ids.
_INSTALLED_FILE = "installed.json"

# How often the background task re-checks the registry; the fetch itself only
# happens when the cached copy is stale (see acp.registry._MAX_AGE).
_REFRESH_INTERVAL = 1800.0


class HarnessCatalog(ObservableRoot):
    """Registry of harnesses (agent backends): what can be installed and what is, with its config."""

    available: dict[str, HarnessInfo] = Field(default_factory=dict)
    installed: dict[str, Harness] = Field(default_factory=dict)

    _storage_session: SandboxSession = PrivateAttr()
    _vault: IVaultEngine = PrivateAttr()

    def __init__(self, **data):
        super().__init__(**data)
        self._vault = agents_vault()
        # Global (not project-scoped): harness config is per machine, shared by all projects.
        storage = Sandbox(engine=get_global_storage_sandbox_engine("harnesses"), kind="storage")
        self._storage_session = storage.create_session("harnesses")

    @classmethod
    async def restore(cls) -> "HarnessCatalog":
        catalog = cls(available=dict(acp_registry.agents()), installed={})
        await catalog._restore()
        return catalog

    @ui_exposed
    @traced(kind="background")
    async def refresh(self, force: bool = False) -> None:
        """Re-read the ACP registry and update `available` and installed harness metadata."""
        await acp_registry.refresh(force=force)
        self.available = dict(acp_registry.agents())
        for harness in self.installed.values():
            info = self.available.get(harness.info.id)
            if info:
                harness.info = info
                harness._sync_env()

    @ui_exposed
    async def install(self, harness_id: str) -> Harness:
        if harness_id in self.installed:
            return self.installed[harness_id]
        if harness_id not in self.available:
            raise ValueError(f"unknown harness {harness_id!r}")
        if acp_registry.get(harness_id) is None:
            await acp_registry.refresh(force=True)
        # Only list it as installed once the download succeeded.
        await acp_registry.install(harness_id)
        if harness_id in self.installed:  # a concurrent install finished first
            return self.installed[harness_id]
        # A previous install's credentials are still in the vault; reuse them.
        harness = self._make(harness_id, env=await read_env(self._vault, harness_id) or {})
        self.installed = {**self.installed, harness_id: harness}
        await self._persist_installed()
        harness.check()
        return harness

    @ui_exposed
    async def uninstall(self, harness_id: str) -> None:
        if harness_id not in self.installed:
            return
        self.installed = {k: v for k, v in self.installed.items() if k != harness_id}
        await self._persist_installed()

    async def _restore(self) -> None:
        try:
            ids = [str(i) for i in json.loads(await self._storage_session.read_file(_INSTALLED_FILE))]
        except Exception:
            return  # nothing persisted yet (or unreadable)
        restored = {}
        for harness_id in ids:
            try:
                restored[harness_id] = self._make(harness_id, env=await read_env(self._vault, harness_id) or {})
            except Exception:
                logger.warning("Failed to restore harness %s", harness_id, exc_info=True)
        self.installed = restored
        for harness in restored.values():
            harness.check()

    async def _refresh_loop(self) -> None:
        """Keep `available` fresh in the background; runs forever."""
        while True:
            try:
                await self.refresh()
            except Exception:
                logger.warning("harness-catalog: background registry refresh failed", exc_info=True)
            await asyncio.sleep(_REFRESH_INTERVAL)

    async def _persist_installed(self) -> None:
        """Install list only; credentials live in the agents vault (see Harness._persist_env)."""
        try:
            await self._storage_session.write_file(_INSTALLED_FILE, json.dumps(sorted(self.installed)))
        except Exception:
            logger.warning("Failed to persist installed harnesses", exc_info=True)

    def _make(self, harness_id: str, env: dict[str, str]) -> Harness:
        # Keep installs whose agent left the registry usable, just unnamed.
        info = self.available.get(harness_id) or HarnessInfo(id=harness_id, name=harness_id)
        return Harness(
            info=info,
            env=env,
            vault=self._vault,
        )

    def _launch_env(self, harness_id: str) -> dict[str, str]:
        """Env to launch `harness_id` with: its settings (when installed) and its home."""
        harness = self.installed.get(harness_id)
        if harness:
            return harness._launch_env()
        return agent_home.home_env(harness_id)
