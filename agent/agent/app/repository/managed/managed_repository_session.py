from __future__ import annotations

from typing import Callable, Optional

from common import Observable
from pydantic import Field, PrivateAttr

from agent.shared.interfaces.project_container import IProjectContainer
from agent.shared.interfaces.repository import IRepository
from agent.log import git as logger

from ...sandbox import Sandbox
from .managed_repository import ManagedRepository
from .managed_repository_workspace import ManagedRepositoryWorkspace
from agent.infra.logging import status_log
from agent.shared.exposure import ui_exposed


class ManagedRepositorySession(Observable, IRepository, IProjectContainer):
    """One browser session's (or CLI connection's) view of a managed repository: the branch it
    shows, the workspace on it, and the sandbox the agent uses. Everything repository-level is
    on ManagedRepository (the shared singleton); this is the per-connection state only."""

    url: str
    path: str  # storage root of this managed repository
    workspace: Optional[ManagedRepositoryWorkspace] = None
    sandbox: Optional[Sandbox] = None
    branches: list[str] = Field(default_factory=list)
    remote_url: Optional[str] = None  # address of the remote for display (login hidden); None = no remote
    active_key: Optional[str] = None
    # Selecting it opened a project that was here before, with commits or changes not on its remote.
    earlier_work: bool = False
    engine: str = "jj"

    _repo: ManagedRepository = PrivateAttr()
    _on_branch_changed: Optional[Callable[[str, str], None]] = PrivateAttr(default=None)

    def __init__(self, repo: ManagedRepository, branches: list[str]) -> None:
        super().__init__(url=repo.url, path=repo.root, branches=branches)
        status_log.track(self, "managed_repo")
        self._repo = repo

    @property
    def repo(self) -> ManagedRepository:
        return self._repo

    @ui_exposed
    async def use_key(self, name: str) -> None:
        from agent.app import ssh_keys_catalog as ssh_keys_module
        key_path = await ssh_keys_module.ssh_keys_catalog.get_key_path(name)
        await self._repo.use_ssh_key(key_path)
        await self._repo.show_remote()

    @ui_exposed
    async def set_remote(self, remote_url: str, key: str) -> None:
        """Set or change the remote and the key of the project; both are checked first and nothing is
        changed on an error. remote_url: "" or the shown one keeps the present address. key: name of
        a key in the SSH keys catalog, "" = no key."""
        from agent.app import ssh_keys_catalog as ssh_keys_module
        key_path = await ssh_keys_module.ssh_keys_catalog.get_key_path(key) if key else None
        await self._repo.set_remote(remote_url, key_path)

    @ui_exposed
    async def remove_remote(self) -> None:
        await self._repo.remove_remote()

    @ui_exposed
    async def select_branch(self, branch: str) -> None:
        """Switch to branch. Every branch has its own working copy and sessions, so
        nothing is stashed or overwritten: the other branch stays exactly as it was."""
        workspace = await self._repo.workspace(branch)
        self.workspace = workspace
        self.sandbox = workspace.get_sandbox()
        if self._repo.state().branch != branch:
            await self._repo.edit_state(lambda s: setattr(s, "branch", branch))
        await workspace.refresh(fetch=True)
        self.branches = await self._repo.list_branches()
        if self._on_branch_changed:
            self._on_branch_changed(branch, workspace._desc.path)

    @ui_exposed
    async def refresh_branches(self) -> None:
        """Fetch the remote and read the branch list again (the branch picker opens)."""
        try:
            await self._repo.desc.fetch()
        except Exception as e:
            logger.debug("fetch failed, listing known branches: %s", e)
        self.branches = await self._repo.list_branches()

    @ui_exposed
    async def create_branch(self, name: str) -> None:
        source = self.workspace.name if self.workspace else await self._repo.default_branch()
        await self._repo.create_branch(name, source)
        await self.select_branch(name)

    @ui_exposed
    async def set_identity(self, name: str, email: str) -> None:
        await self._repo.desc.set_identity(name, email)

