from __future__ import annotations

from abc import abstractmethod

from .sandbox_engine import ISandboxEngine


class IVaultEngine(ISandboxEngine):
    @abstractmethod
    async def get_key(self, key: str) -> str: ...

    @abstractmethod
    async def set_key(self, key: str, value: str) -> None: ...

    @abstractmethod
    async def delete_key(self, key: str) -> None: ...

    @abstractmethod
    async def list_keys(self) -> list[str]: ...
