import asyncio
import logging
import os
from typing import Any, Optional

from pydantic import Field

from common import ObservableRoot
from agent.shared.interfaces.project_container import IProjectContainer
from agent.infra.engines.sandbox import get_local_sandbox_engine
from .project import Project
from .project_catalog import catalog
from .repository.managed.managed_repository import ManagedRepository
from agent.infra.engines.repository.jj.engine import JJManagedRepositoryEngine
from agent.infra.engines.repository.detect import detect_repo_url
from agent.infra.engines.repository.empty_project import empty_project_url, is_empty_project_url
from . import ssh_keys_catalog as ssh_keys_module
from .ssh_keys_catalog import SSHKeysCatalog
from .harness import HarnessCatalog, harness_catalog
from .language_server import LanguageServerCatalog, language_server_catalog
from .clone_catalog import CloneCatalog, clone_catalog
from . import jail_settings as jail_settings_module
from .jail_settings import JailSettings
from .team import catalog as team_catalog_module
from .team.catalog import TeamCatalog
from .sandbox import Sandbox
from agent.infra.logging import status_log
from .harness import AGENTS_VAULT_NAME, agents_vault
from agent.infra.engines.sandbox.vault.vault import VaultSandboxEngine
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)


class Session(ObservableRoot):
    project: Optional[Project] = None
    container: Optional[IProjectContainer] = None
    # Opt-in of this browser session: project snapshots and live task changes send task stubs
    # (no history) with summary fields; history comes page by page from ProjectTeam.task_history().
    task_history_lazy: bool = False
    # Opt-in on top of it: closed tasks come without their long texts, open ones without the versions of their
    # description (ProjectTeam.task_texts() has them). Not in the state a page gets: only one that asked knows it.
    task_texts_lazy: bool = Field(default=False, exclude=True)
    root_sandbox: Sandbox
    # Vault file browser of this UI session; routes to the selected project's vaults.
    vault_sandbox: Sandbox
    ssh_keys: SSHKeysCatalog
    harnesses: HarnessCatalog
    language_servers: LanguageServerCatalog
    jail: JailSettings
    teams: TeamCatalog
    # Clones of managed repositories (shared, so a reloaded page finds its running clone).
    clones: CloneCatalog

    def __init__(self, **data):
        data["root_sandbox"] = Sandbox(engine=get_local_sandbox_engine(), kind="root")
        data["vault_sandbox"] = Sandbox(engine=VaultSandboxEngine(self._vault_info), kind="vault")
        # The shared catalog is restored from disk once at startup (see cli.py);
        # read it from the module so sessions pick up the restored instance.
        data["ssh_keys"] = ssh_keys_module.ssh_keys_catalog
        data["harnesses"] = harness_catalog
        data["language_servers"] = language_server_catalog
        data["jail"] = jail_settings_module.jail_settings  # restored at startup (cli.py)
        data["teams"] = team_catalog_module.team_catalog  # restored at startup (cli.py)
        data["clones"] = clone_catalog
        super().__init__(**data)
        status_log.track(self, "session")

    @classmethod
    def create(cls) -> "Session":
        return cls(project=None, container=None)

    @ui_exposed
    async def reconcile(self, data: dict[str, Any]) -> None:
        self.task_history_lazy = bool(data.get("task_history_lazy", False))
        self.task_texts_lazy = bool(data.get("task_texts_lazy", False))
        project_data = data.get("project") or {}
        managed_repo_url = project_data.get("managed_repo_url")
        path = project_data.get("path")
        if managed_repo_url or path:
            try:
                project = await (catalog.for_managed_repo(path=path, repo_url=managed_repo_url) if managed_repo_url else catalog.for_path(path))
                self.container = await project.get_container()
                self.project = project
            except Exception:
                logger.warning("Session reconciliation failed to select project", exc_info=True)

    @ui_exposed
    def set_task_history_lazy(self, enabled: bool = True) -> None:
        """Opt this page session into lazy task histories (call before select_project; additive:
        an older agent has no such method and the page falls back to the embedded history)."""
        self.task_history_lazy = bool(enabled)

    @ui_exposed
    def set_task_texts_lazy(self, enabled: bool = True) -> None:
        """Opt this page session into lazy task texts, beside set_task_history_lazy() and like it: call it before
        select_project; an older agent has no such method and the page gets the texts with the tasks."""
        self.task_texts_lazy = bool(enabled)

    def _dump_field(self, field: str, value: Any) -> Any:
        # Open-time /project replace op: for a lazy page skip task histories in the dump itself
        # (never serialize them); project_lazy_ops adds the stubs. Non-lazy sessions are unchanged.
        if field == "project" and self.task_history_lazy and value is not None:
            return value.model_dump(mode="json",
                                    exclude={"team": {"tasks": {"__all__": {"history"}}}})
        return super()._dump_field(field, value)

    @ui_exposed
    async def select_project(self, path: str) -> IProjectContainer:
        path = os.path.join(self.root_sandbox.cwd, path)
        project = await catalog.for_path(path)
        container = await project.get_container()
        # Temporarily workaround
        # TODO: improve obesrvable rpc to replace old instead of patching if instance is replaced in python
        self.container = None
        self.project = None
        self.container = container
        self.project = project
        return container

    @ui_exposed
    async def select_managed_project(self, repo_url: str, ssh_key: Optional[str] = None,
                                     create: bool = False, clone: bool = False) -> IProjectContainer:
        """Open (importing on first use) the managed repository for repo_url: a git URL
        or the absolute path of a local repository. ssh_key: name of a key in the SSH keys
        catalog to import with (it stays the repository's key for fetch/push).
        create: make the empty project of an address from new_project_url(); one that is
        already there is opened as it is. Without it a missing empty project raises.
        A clone shows in clones (progress, cancel) and goes on when this call is gone.
        clone: from the Clone form; the container's earlier_work says if the project was here before, with local work."""
        async def open_project() -> tuple[Project, IProjectContainer]:
            # Looked up as it is before this open, and next to it: the open does not wait longer for it.
            # A project started empty is only opened, never cloned.
            earlier_work = (asyncio.create_task(ManagedRepository.has_local_work(repo_url, JJManagedRepositoryEngine()))
                            if clone and not is_empty_project_url(repo_url) else None)
            # Registering the project starts its background jobs, which may start the clone too.
            project = await catalog.for_managed_repo(path=None, repo_url=repo_url, create=create)
            container = await project.get_container(ssh_key=ssh_key)
            if earlier_work:
                container.earlier_work = await earlier_work
            return project, container
        project, container = await clone_catalog.run(repo_url, open_project())
        self.container = None
        self.project = None
        self.container = container
        self.project = project
        return container

    @ui_exposed
    async def managed_remotes(self, repo_urls: list[str]) -> dict[str, dict[str, Optional[str]]]:
        """Per project (its repo_url): remote_url, the present address for display, and active_key, the
        name of its key. The projects are not loaded; one without a repository here is left out."""
        return await ManagedRepository.remotes(repo_urls, JJManagedRepositoryEngine())

    @ui_exposed
    def managed_repo_url_for(self, path: str) -> str:
        """The URL to import a folder under the root folder as a managed repository:
        its origin remote if it has one, else the folder itself."""
        abs_path = os.path.join(self.root_sandbox.cwd, path)
        return detect_repo_url(abs_path) or abs_path

    @ui_exposed
    def new_project_url(self, name: str) -> str:
        """The address for a new empty project of that name, to create with select_managed_project()."""
        return empty_project_url(name)

    @ui_exposed
    async def close(self) -> None:
        self.project = None
        self.container = None
        await self.root_sandbox._on_detached()
        await self.vault_sandbox._on_detached()
        await self.cancel_tasks()

    @ui_exposed
    def unselect_project(self) -> None:
        self.project = None
        self.container = None

    def _vault_info(self) -> dict:
        # Global agents vault first, so a project vault with the same name still wins.
        vaults = self.project.vaults if self.project is not None else {}
        return {
            "_agents": (AGENTS_VAULT_NAME, agents_vault()),
            **{vid: (v.name, v.get_vault_engine()) for vid, v in vaults.items()},
        }
