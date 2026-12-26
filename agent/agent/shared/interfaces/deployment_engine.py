from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Protocol


class DeployPhases(Protocol):
    """Receives the steps of a deploy run as the engine sees them (common.tracing.SpanRun is one): start(name)
    ends the current step and starts the next, end_phase() ends it, fail_phase(reason) marks it failed. An
    engine reports only steps it can tell apart reliably; output it does not recognise starts no step."""

    def start(self, phase: str) -> None: ...

    def end_phase(self) -> None: ...

    def fail_phase(self, reason: str) -> None: ...


class IDeploymentEngine(ABC):
    # True when the engine can set up a fresh server for an env (stream_bootstrap).
    supports_bootstrap: bool = False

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

    @abstractmethod
    async def get_ssh_command(self, server: str, vault_data: dict, env: str | None = None) -> dict:
        """Return {'cmd': list[str], 'cwd': str|None, 'server': str} to open SSH to a server of env ('' = its
        only one). cmd must not leave a local shell when the connection ends."""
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
    async def restart(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        """Start services again on the image they have: no build, no changed vault or settings."""
        ...

    @abstractmethod
    async def logs(self, services: list[str], vault_data: dict, lines: int = 100, env: str | None = None) -> dict: ...

    @abstractmethod
    def stream_logs(self, services: list[str], vault_data: dict, lines: int = 100, follow: bool = False, env: str | None = None) -> AsyncIterator[str]: ...

    @abstractmethod
    def stream_deploy(self, services: list[str], vault_data: dict, env: str | None = None,
                      phases: DeployPhases | None = None) -> AsyncIterator[str]: ...

    def stream_bootstrap(self, vault_data: dict, env: str | None = None) -> AsyncIterator[str]:
        """Set up env's fresh server so that the first deploy works; output and end like stream_deploy."""
        raise ValueError("this deployment engine cannot set up a server")
