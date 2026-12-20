from __future__ import annotations

import asyncio
import json
import os

from agent.shared.interfaces.vault_engine import IVaultEngine
from agent.infra.engines.sandbox.local.local import LocalSandboxEngine
from agent.infra.engines.sandbox import get_local_storage_sandbox_engine


class LocalFolderVaultEngine(LocalSandboxEngine, IVaultEngine):
    def __init__(self, path: str) -> None:
        super().__init__(path)
        self._keys_file = os.path.join(path, ".vault_keys.json")
        os.makedirs(path, exist_ok=True)

    @classmethod
    def for_project(cls, project_path: str, vault_id: str | None = None) -> "LocalFolderVaultEngine":
        sub_path = os.path.join("vaults", vault_id) if vault_id else "vaults"
        engine = get_local_storage_sandbox_engine(project_path, sub_path)
        return cls(engine.cwd)

    async def list_dir(self, path: str = "") -> list[dict]:
        entries = await super().list_dir(path)
        return [e for e in entries if os.path.basename(e["path"]) != ".vault_keys.json"]

    async def list_keys(self) -> list[str]:
        return list((await self._load_keys()).keys())

    async def get_key(self, key: str) -> str:
        return (await self._load_keys())[key]

    async def set_key(self, key: str, value: str) -> None:
        keys = await self._load_keys()
        keys[key] = value
        await self._save_keys(keys)

    async def delete_key(self, key: str) -> None:
        keys = await self._load_keys()
        del keys[key]
        await self._save_keys(keys)

    async def _load_keys(self) -> dict[str, str]:
        def _read() -> dict[str, str]:
            if not os.path.exists(self._keys_file):
                return {}
            with open(self._keys_file) as f:
                return json.load(f)
        return await asyncio.to_thread(_read)

    async def _save_keys(self, keys: dict[str, str]) -> None:
        def _write() -> None:
            with open(self._keys_file, "w") as f:
                json.dump(keys, f, indent=2)
            os.chmod(self._keys_file, 0o600)
        await asyncio.to_thread(_write)
