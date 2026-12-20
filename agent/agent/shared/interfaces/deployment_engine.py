from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator


class IDeploymentEngine(ABC):
    # True when restart() rebuilds from the source folder (so it redeploys that folder's code).
    restart_rebuilds: bool = False

    @classmethod
    async def get_metadata(cls, project_path: str | None, settings: dict) -> dict:
        """Return discoverable metadata (e.g. envs/profiles/services) without a full engine instance."""
        return {}

    @abstractmethod
    def get_vault_requirements(self) -> dict: ...

    @abstractmethod
    async def get_status(self, services: list[str], vault_data: dict, env: str | None = None) -> dict: ...

    @abstractmethod
    async def get_attach_command(self, service: str, vault_data: dict, env: str | None = None) -> dict:
        """Return {'cmd': list[str], 'cwd': str|None} to spawn an interactive shell in a service."""
        ...

    def service_folders(self, service: str) -> list[str] | None:
        """Project folders (relative to the project root) service is built from, as listed in its
        settings; None when it has no list (then a conflict anywhere refuses its worktree deploy)."""
        return None

    @abstractmethod
    async def list_envs(self) -> list[str]: ...

    @abstractmethod
    async def list_services(self, vault_data: dict, env: str | None = None) -> list[tuple[str, str]]:
        """Return list of (name, status) pairs. Status is '' if unknown."""
        ...

    @abstractmethod
    async def deploy(self, services: list[str], vault_data: dict, env: str | None = None) -> dict: ...

    @abstractmethod
    async def stop(self, services: list[str], vault_data: dict, env: str | None = None) -> dict: ...

    @abstractmethod
    async def restart(self, services: list[str], vault_data: dict, env: str | None = None) -> dict: ...

    @abstractmethod
    async def logs(self, services: list[str], vault_data: dict, lines: int = 100, env: str | None = None) -> dict: ...

    @abstractmethod
    def stream_logs(self, services: list[str], vault_data: dict, lines: int = 100, follow: bool = False, env: str | None = None) -> AsyncIterator[str]: ...

    @abstractmethod
    def stream_deploy(self, services: list[str], vault_data: dict, env: str | None = None) -> AsyncIterator[str]: ...
