"""Deploys of an agent session's own worktree: `mrgr deployment <env> deploy` (the default;
`--branch` deploys the branch instead).

Exposed to the CLI as the `session_deployment` chain root (agent/api/handlers/cli.py), which
is bound server-side to the calling session: the worktree deployed is always the caller's own,
so the CLI never sends a path and no session can deploy another's files."""

from __future__ import annotations

from typing import TYPE_CHECKING, Awaitable, Callable

from agent.app.deployment import agent_envs
from agent.shared.interfaces.project_container import IProjectContainer
from agent.shared.exposure import cli_exposed

if TYPE_CHECKING:
    from agent.app.project import Project


class SessionDeployment:
    def __init__(self, project: "Project", agent_session_id: str, get_container: Callable[[], Awaitable[IProjectContainer]]):
        self._project = project
        self._session_id = agent_session_id
        self._get_container = get_container

    @cli_exposed
    async def add_env(self, name: str, vault: str, instance: str, engine: str = "dtool") -> dict:
        return await agent_envs.add(self._project, self._session_id, name, vault, instance, engine)

    @cli_exposed
    async def remove_env(self, env_id: str) -> None:
        await agent_envs.remove(self._project, self._session_id, env_id)

    @cli_exposed
    async def target(self, env_id: str = "", branch: bool = False) -> str:
        """What a deploy from this session ships: with branch, 'branch <name>' of env; else
        'task <id> (<title>)' for a team doer (its task) or 'your worktree on branch
        <name>'; '' when the project has no session worktrees (a plain folder: only the branch
        deploys)."""
        from agent.app.repository.managed.managed_repository_session import ManagedRepositorySession

        if branch:
            env = self._project.deployment.envs.get(env_id)
            name = env._branch if env is not None else None
            return f"branch {name}" if name else "the project's branch"

        container = await self._get_container()
        if not isinstance(container, ManagedRepositorySession):
            return ""
        worktree = await self._project.session_worktree(self._session_id, container)
        team = self._project.team
        doer = team.doer_of_session(self._session_id) if team is not None else None
        if doer is not None:
            task = next((t for t in team.tasks if t.id == doer[1]), None)
            if task is not None:
                return f"task {task.id} ({task.title})" if task.title else f"task {task.id}"
        return f"your worktree on branch {worktree.branch}"

    @cli_exposed
    async def deploy(self, env_id: str, service: str) -> dict:
        """Deploy service of env from the calling session's worktree.
        Returns {"process": name of the deploy process to follow}."""
        from agent.app.repository.managed.managed_repository_session import ManagedRepositorySession

        env = self._project.deployment.envs.get(env_id)
        if env is None:
            raise ValueError(f"deployment environment {env_id!r} not found")
        env.check_agent(self._session_id, worktree=True)
        svc = next((s for s in env.services if s.name == service), None)
        if svc is None:
            raise ValueError(f"service {service!r} not found in environment {env.name!r}")

        container = await self._get_container()
        if not isinstance(container, ManagedRepositorySession):
            raise ValueError("worktree deploys need a managed repository (this project has no session worktrees)")
        worktree = await self._project.session_worktree(self._session_id, container)

        conflicts = await worktree.deploy_blockers()
        notes = []
        folders = svc._source_folders()
        if conflicts and folders is not None:
            outside = [f for f in conflicts if not _in_folders(f, folders)]
            conflicts = [f for f in conflicts if f not in outside]
            if outside:
                notes.append(
                    f"Note: conflicted files outside {service}'s folders ({', '.join(folders)}), "
                    f"deploying anyway: {', '.join(outside)}"
                )
        if conflicts:
            raise ValueError(
                "worktree has unresolved conflicts, resolve them first "
                f"(see `mrgr worktree conflicts`): {', '.join(conflicts)}"
            )
        status = await worktree.refresh()
        if not status.changes and not status.handed_in:
            notes.append(f"Note: this worktree has no changes against branch {worktree.branch!r}; deploying it anyway.")

        process = await svc._deploy_worktree(self._session_id, worktree.path, notes)
        return {"process": process}


def _in_folders(path: str, folders: list[str]) -> bool:
    """path (relative to the project root) lies in one of folders ('.' or '' is the whole project)."""
    for folder in folders:
        folder = folder.strip().strip("/")
        if folder in ("", ".") or path == folder or path.startswith(folder + "/"):
            return True
    return False
