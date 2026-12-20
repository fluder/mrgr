from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from app.entities import Project
from app.exceptions import Forbidden
from app.services import check_account, or_not_found
from infra.repositories import ProjectsRepository

__all__ = ["ProjectsService"]


@dataclass
class ProjectsService:
    repo: ProjectsRepository
    account_id: Optional[str]

    async def create(self, uuid: str, relative_path: str = "") -> Project:
        if not self.account_id:
            raise Forbidden("Account is required")
        return Project(
            id=uuid,
            name="Untitled",
            account_id=self.account_id,
            relative_path=relative_path,
            updated_at=datetime.min,
        )

    async def get(self, uuid: str) -> Project:
        project = or_not_found(await self.repo.get(uuid))
        check_account(project, self.account_id)
        return project

    async def get_by_relative_path(self, relative_path: str) -> Optional[Project]:
        if not self.account_id:
            raise Forbidden("Account is required")
        return await self.repo.get_by_relative_path(self.account_id, relative_path)

    async def save(self, project: Project):
        await self.repo.save(project)
