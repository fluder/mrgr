import asyncio
import logging
from typing import Optional

from pydantic import PrivateAttr

from common import ObservableRoot
from agent.log import error_origin, log_error_type
from .project import Project
from .repository.managed.managed_repository import ManagedRepository
from agent.infra.engines.repository.detect import detect_repo_engine, detect_repo_url
from agent.infra.engines.repository.empty_project import is_empty_project_url
from agent.infra.engines.repository.jj.engine import JJManagedRepositoryEngine

logger = logging.getLogger(__name__)


class ProjectCatalog(ObservableRoot):
    # A project is listed from the start of its load (its agent sessions look it up here): get one
    # with for_path / for_managed_repo, which return it only when it is loaded.
    projects: dict[str, Project]

    _loads: dict[int, asyncio.Task] = PrivateAttr(default_factory=dict)  # id(project) -> its running load

    async def for_path(self, path: str) -> Project:
        """Get or create a project for a local path."""
        return await self.loaded(self.projects.get(path) or self._add(Project(path=path)))

    async def for_managed_repo(self, path: Optional[str] = None, repo_url: Optional[str] = None,
                               create: bool = False) -> Project:
        """Get or create a managed-repo project, keyed by remote URL.

        Pass repo_url directly, or path to a local clone — the remote URL is
        detected from it, turning the physical repo into a managed project.
        create: make the repository of an empty project; without it a missing one raises."""
        repo_url = repo_url or detect_repo_url(path)
        if not repo_url:
            raise ValueError(f"Could not determine managed repo URL (path={path!r})")

        if is_empty_project_url(repo_url):
            await ManagedRepository.prepare_empty(repo_url, JJManagedRepositoryEngine(), create)

        # A project is stored under its location (path or, without one, repo_url): look it up
        # by both, or a call with a path would build (and restore the sessions of) a new one each time.
        for key in (path, repo_url):
            existing = self.projects.get(key) if key else None
            if existing is not None and existing.managed_repo_url == repo_url:
                return await self.loaded(existing)
        return await self.loaded(self._add(Project(path=path, managed_repo_url=repo_url)))

    async def loaded(self, project: Project) -> Project:
        """The project once its load is done, its team included. A caller that is cancelled leaves the
        load running. Raises if the project was closed meanwhile: a new load here would bring it back."""
        load = self._loads.get(id(project))
        if load is not None:
            await asyncio.wait([load])
            if not load.cancelled():
                load.result()  # raises what the load failed with
            if self.projects.get(project.location) is not project:
                raise RuntimeError("The project was closed while it was loading")
        return project

    def cancel_load(self, project: Project) -> None:
        """Stop the load of a project closed meanwhile: it leaves nothing it started running."""
        load = self._loads.get(id(project))
        if load is not None and not load.cancelling():  # a second cancel would cut its cleanup short
            load.cancel()

    def _add(self, project: Project) -> Project:
        self.projects[project.location] = project
        load = self._loads[id(project)] = self.create_task(self._load(project), name="load-project")
        load.add_done_callback(log_error_type)  # everybody who waited may have given up before it fails
        return project

    async def _load(self, project: Project) -> None:
        try:
            await project.restore_sessions()
            await project.restore_vaults()
            await project.deployment.restore_envs()
            await project.restore_team()
        except BaseException:  # failed or cancelled: not left half loaded, the next call loads it again
            if self.projects.get(project.location) is project:  # else closed meanwhile, maybe opened again
                del self.projects[project.location]  # detaches it: what it started is stopped
            raise
        finally:
            del self._loads[id(project)]


catalog = ProjectCatalog(projects={})


async def restore_projects() -> None:
    """Agent start: load the projects that work without anyone opening them, one after the other:
    those with a Telegram bot and the linked ones."""
    from .team import project_links, telegram
    urls = await asyncio.to_thread(telegram.projects_with_bots)
    linked = [url for link in project_links.project_links.links if link.on for url in link.projects]
    for url in dict.fromkeys(urls):
        await load_project(url)
    for url in dict.fromkeys(linked):
        if await project_links.linkable_project(url) is not None:  # opening a removed one would clone it again
            await load_project(url)


async def load_project(repo_url: str) -> None:
    """Load a project nobody waits for: an error is only logged, without its text (it may hold the address)."""
    from .team.project_messages import path_parts
    try:
        await catalog.for_managed_repo(repo_url=repo_url)
    except Exception as e:
        logger.warning("loading project %s failed: %s", path_parts(repo_url)[-1], error_origin(e))
