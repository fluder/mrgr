from typing import Optional

from common import ObservableRoot
from .project import Project
from agent.infra.engines.repository.detect import detect_repo_engine, detect_repo_url


class ProjectCatalog(ObservableRoot):
    projects: dict[str, Project]

    async def for_path(self, path: str) -> Project:
        """Get or create a project for a local path."""
        if path in self.projects:
            return self.projects[path]
        project = Project(path=path)
        self.projects[project.location] = project
        await project.restore_sessions()
        await project.restore_vaults()
        await project.deployment.restore_envs()
        await project.restore_team()
        return project

    async def for_managed_repo(self, path: Optional[str] = None, repo_url: Optional[str] = None) -> Project:
        """Get or create a managed-repo project, keyed by remote URL.

        Pass repo_url directly, or path to a local clone — the remote URL is
        detected from it, turning the physical repo into a managed project."""
        repo_url = repo_url or detect_repo_url(path)
        if not repo_url:
            raise ValueError(f"Could not determine managed repo URL (path={path!r})")

        # A project is stored under its location (path or, without one, repo_url): look it up
        # by both, or a call with a path would build (and restore the sessions of) a new one each time.
        for key in (path, repo_url):
            existing = self.projects.get(key) if key else None
            if existing is not None and existing.managed_repo_url == repo_url:
                return existing
        project = Project(path=path, managed_repo_url=repo_url)
        self.projects[project.location] = project
        await project.restore_sessions()
        await project.restore_vaults()
        await project.deployment.restore_envs()
        await project.restore_team()
        return project


catalog = ProjectCatalog(projects={})
