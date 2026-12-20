from __future__ import annotations

import asyncio
from typing import AsyncGenerator, Callable

from agent.shared.interfaces.sandbox_engine import ISandboxEngine
from agent.shared.interfaces.vault_engine import IVaultEngine

_FILES = "files"
_KEYS = "keys"
_FILES_PFX = _FILES + "/"
_KEYS_PFX = _KEYS + "/"
_ROOT_POLL_INTERVAL = 1.0  # seconds


class VaultSandboxEngine(ISandboxEngine):
    """Project-level virtual filesystem routing to multiple vault engines.

    Path format: <vault_name>/files/<path> or <vault_name>/keys/<key_name>

    At root, lists vault display names as virtual directories. The display name
    is the vault's name field, falling back to the vault_id when the name is empty.
    """

    cwd = None

    def __init__(self, vault_info: Callable[[], dict[str, tuple[str, IVaultEngine]]]) -> None:
        # vault_info() → dict[vault_id, (display_name, engine)]
        self._get_vault_info = vault_info
        self._keys_events: dict[str, asyncio.Event] = {}

    async def read_file(self, path: str, max_size: int | None = None, bytes: bool = False) -> str:
        if max_size is not None or bytes:
            raise NotImplementedError("Vault files are read as text only")
        display_name, rest = self._split(path)
        engine = self._get_vault_engine(display_name)
        if rest.startswith(_KEYS_PFX):
            return await engine.get_key(rest[len(_KEYS_PFX):])
        if rest.startswith(_FILES_PFX):
            return await engine.read_file(rest[len(_FILES_PFX):])
        raise FileNotFoundError(f"Invalid vault path: {path!r}")

    async def write_file(self, path: str, content: str) -> None:
        display_name, rest = self._split(path)
        engine = self._get_vault_engine(display_name)
        if rest.startswith(_KEYS_PFX):
            key = rest[len(_KEYS_PFX):]
            if "/" in key:
                raise ValueError(f"Vault key names cannot contain '/': {key!r}")
            await engine.set_key(key, content)
            self._notify_keys_changed(display_name)
        elif rest.startswith(_FILES_PFX):
            await engine.write_file(rest[len(_FILES_PFX):], content)
        else:
            raise ValueError(f"Cannot write to vault path: {path!r}")

    async def remove_file(self, path: str) -> None:
        display_name, rest = self._split(path)
        engine = self._get_vault_engine(display_name)
        if rest.startswith(_KEYS_PFX):
            await engine.delete_key(rest[len(_KEYS_PFX):])
            self._notify_keys_changed(display_name)
        elif rest.startswith(_FILES_PFX):
            await engine.remove_file(rest[len(_FILES_PFX):])
        else:
            raise ValueError(f"Cannot remove vault path: {path!r}")

    async def remove_dir(self, path: str) -> None:
        raise ValueError("Deleting folders is not supported in the vault")

    async def move_path(self, src: str, dst: str) -> None:
        raise ValueError("Renaming is not supported in the vault")

    async def make_dir(self, path: str) -> None:
        raise ValueError("Creating folders is not supported in the vault")

    async def list_dir(self, path: str = "") -> list[dict]:
        if not path or path == ".":
            return [
                {"path": display, "is_dir": True, "is_empty": False, "modified_at": 0.0}
                for display in self._vaults_by_display()
            ]
        display_name, rest = self._split(path)
        engine = self._get_vault_engine(display_name)
        if not rest:
            return [
                {"path": f"{display_name}/{_FILES}", "is_dir": True, "is_empty": False, "modified_at": 0.0},
                {"path": f"{display_name}/{_KEYS}", "is_dir": True, "is_empty": False, "modified_at": 0.0},
            ]
        if rest == _KEYS:
            return [
                {"path": f"{display_name}/{_KEYS}/{k}", "is_dir": False, "is_empty": False, "modified_at": 0.0}
                for k in await engine.list_keys()
            ]
        if rest.startswith(_KEYS_PFX):
            return []
        if rest == _FILES or rest.startswith(_FILES_PFX):
            sub = rest[len(_FILES_PFX):] if rest.startswith(_FILES_PFX) else ""
            entries = await engine.list_dir(sub)
            return [{**e, "path": f"{display_name}/{_FILES}/{e['path']}"} for e in entries]
        return []

    async def watch_path(self, path: str, *, recursive: bool = False) -> AsyncGenerator[None, None]:
        if not path or path == ".":
            # The root lists vault display names, which change when a vault is added,
            # removed or renamed. vault_info() is an in-memory lookup, so poll it.
            last = sorted(self._vaults_by_display())
            while True:
                await asyncio.sleep(_ROOT_POLL_INTERVAL)
                current = sorted(self._vaults_by_display())
                if current != last:
                    last = current
                    yield
        display_name, rest = self._split(path)
        engine = self._get_vault_engine(display_name)
        if rest == _KEYS or rest.startswith(_KEYS_PFX):
            event = self._get_keys_event(display_name)
            while True:
                await event.wait()
                event.clear()
                yield
        elif rest == _FILES or rest.startswith(_FILES_PFX):
            sub = rest[len(_FILES_PFX):] if rest.startswith(_FILES_PFX) else ""
            async for _ in engine.watch_path(sub, recursive=recursive):
                yield
        else:
            await asyncio.Event().wait()
            yield  # unreachable

    def _vaults_by_display(self) -> dict[str, IVaultEngine]:
        """Map display_name → engine. Empty names fall back to vault_id."""
        result: dict[str, IVaultEngine] = {}
        for vault_id, (name, engine) in self._get_vault_info().items():
            result[name if name else vault_id] = engine
        return result

    def _get_vault_engine(self, display_name: str) -> IVaultEngine:
        engine = self._vaults_by_display().get(display_name)
        if engine is None:
            raise FileNotFoundError(f"Unknown vault: {display_name!r}")
        return engine

    def _get_keys_event(self, display_name: str) -> asyncio.Event:
        if display_name not in self._keys_events:
            self._keys_events[display_name] = asyncio.Event()
        return self._keys_events[display_name]

    def _notify_keys_changed(self, display_name: str) -> None:
        self._get_keys_event(display_name).set()

    @staticmethod
    def _split(path: str) -> tuple[str, str]:
        """Split '<display_name>/rest' → (display_name, rest)."""
        parts = path.split("/", 1)
        return parts[0], parts[1] if len(parts) > 1 else ""
