from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import threading

from pydantic import Field, PrivateAttr

from common import Observable
from agent.shared.interfaces.vault import IVault
from agent.shared.interfaces.vault_engine import IVaultEngine
from agent.infra.engines.vault.local_folder.local_folder import LocalFolderVaultEngine

from agent.app.deployment.agent_vaults import AgentVaults, whole_save
from agent.app.sandbox_session import SandboxSession
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)


def _resolve_vault_engine(engine: str, path: str) -> IVaultEngine:
    if engine == "local_folder":
        return LocalFolderVaultEngine(path)
    raise ValueError(f"unsupported vault engine {engine!r}")


def _default_vault_engine(project_path: str, vault_id: str | None = None) -> IVaultEngine:
    return LocalFolderVaultEngine.for_project(project_path, vault_id)


class Vault(Observable, IVault):
    id: str = Field(default="")
    name: str = Field(default="")
    engine: str = Field(default="local_folder")
    keys: list[str] = Field(default_factory=list)
    # Agents may use and change everything in here. Only the user sets it (set_agents_allowed).
    agents_allowed: bool = False

    _vault_engine: IVaultEngine = PrivateAttr()
    _storage_session: SandboxSession | None = PrivateAttr(default=None)
    _agent_vaults: AgentVaults | None = PrivateAttr(default=None)
    # Held (in a thread) by what agents do with the files: one at a time.
    _files_lock: threading.Lock = PrivateAttr(default_factory=threading.Lock)
    _persist_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)  # keeps saves in order

    def __init__(
        self,
        *,
        project_path: str,
        vault_id: str | None = None,
        storage_session: SandboxSession | None = None,
        agent_vaults: AgentVaults | None = None,
        **data,
    ):
        vault_engine = _default_vault_engine(project_path, vault_id)
        super().__init__(**data)
        self._vault_engine = vault_engine
        self._storage_session = storage_session
        self._agent_vaults = agent_vaults
        self.create_task(self._refresh_keys())

    @classmethod
    def create(
        cls,
        project_path: str,
        vault_id: str,
        name: str,
        engine: str = "local_folder",
        *,
        storage_session: SandboxSession | None = None,
        agent_vaults: AgentVaults | None = None,
        agents_allowed: bool = False,
    ) -> "Vault | None":
        if engine != "local_folder":
            logger.warning("unsupported vault engine %r, skipping vault creation", engine)
            return None
        try:
            return cls(
                project_path=project_path,
                vault_id=vault_id,
                id=vault_id,
                name=name,
                storage_session=storage_session,
                agent_vaults=agent_vaults,
                agents_allowed=agents_allowed,
            )
        except Exception:
            logger.warning("failed to create vault for %r", vault_id, exc_info=True)
            return None

    @ui_exposed
    def get_vault_engine(self) -> IVaultEngine:
        return self._vault_engine

    @ui_exposed
    def update_settings(self, name: str, engine: str) -> None:
        self.name = name
        if engine != self.engine:
            self.engine = engine
            self._reinit_engine(engine)
        self.create_task(self._persist())

    @ui_exposed
    async def set_agents_allowed(self, allowed: bool) -> None:
        """The user's mark. Taking it off is refused while agents manage an environment with this vault."""
        allowed = allowed is True
        async with self._agent_vaults.lock:
            if allowed == self.agents_allowed:
                return
            if not allowed:
                self._agent_vaults.check_release(self.id)
            async with self._persist_lock:
                if self._storage_session is None:
                    raise ValueError("this vault does not exist any more")
                try:
                    await whole_save(self._save(allowed))
                except BaseException as e:
                    self.create_task(self._persist())  # the file may be half changed
                    if not isinstance(e, Exception):  # cancelled
                        raise
                    logger.warning("Failed to save the mark of vault %s", self.id, exc_info=True)
                    raise RuntimeError("the vault could not be saved, nothing was changed") from e
                self.agents_allowed = allowed

    @ui_exposed
    async def set_key(self, key: str, value: str) -> None:
        await self._vault_engine.set_key(key, value)
        if key not in self.keys:
            self.keys = [*self.keys, key]

    @ui_exposed
    async def delete_key(self, key: str) -> None:
        await self._vault_engine.delete_key(key)
        self.keys = [k for k in self.keys if k != key]

    @ui_exposed
    async def resolve(self, requirements: dict) -> dict:
        key_patterns: list[str] = requirements.get("keys", [])
        file_patterns: list[str] | None = requirements.get("files", None)

        logger.info("Resolving vault requirements: key_patterns=%s, file_patterns=%s", key_patterns, file_patterns)

        resolved_keys: dict[str, str] = {}
        if key_patterns:
            for pattern in key_patterns:
                for key in self.keys:
                    if fnmatch.fnmatch(key, pattern):
                        logger.debug("Resolved key '%s' via pattern '%s'", key, pattern)
                        resolved_keys[key] = await self._vault_engine.get_key(key)
            logger.info("Resolved %d key(s) from patterns %s", len(resolved_keys), key_patterns)

        resolved_files: dict[str, str] = {}
        if file_patterns is not None:
            tmp = SandboxSession(id="", engine=self._vault_engine)
            all_files = await tmp.list_all_files()
            for pattern in file_patterns:
                if pattern is None:
                    continue
                for entry in all_files:
                    if fnmatch.fnmatch("/" + entry.path, pattern):
                        logger.debug("Resolved file '%s' via pattern '%s'", entry.path, pattern)
                        resolved_files[entry.path] = await self._vault_engine.read_file(entry.path)
            logger.info("Resolved %d file(s) from patterns %s", len(resolved_files), file_patterns)

        return {"keys": resolved_keys, "files": resolved_files}

    async def _persist(self) -> None:
        async with self._persist_lock:
            if self._storage_session is None:
                return
            try:
                await self._save(self.agents_allowed)
            except Exception:
                logger.warning("Failed to persist vault %s", self.id, exc_info=True)

    async def _save(self, agents_allowed: bool) -> None:
        data = {"id": self.id, "name": self.name, "engine": self.engine, "agents_allowed": agents_allowed}
        await self._storage_session.write_file(f"{self.id}.json", json.dumps(data, ensure_ascii=False))

    async def _refresh_keys(self) -> None:
        self.keys = await self._vault_engine.list_keys()

    def _reinit_engine(self, engine: str) -> None:
        try:
            vault_engine = _resolve_vault_engine(engine, self._vault_engine._cwd)
            self._vault_engine = vault_engine
            self.create_task(self._refresh_keys())
        except ValueError:
            logger.warning("unsupported vault engine %r, engine not reinitialized", engine)
