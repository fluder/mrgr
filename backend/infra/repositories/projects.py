from dataclasses import dataclass
from typing import Optional

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.entities import Project
from infra.query.project import ProjectQuerySet

__all__ = ["ProjectsRepository"]


@dataclass
class ProjectsRepository:
    db: AsyncDatabase

    async def get(self, uuid: str) -> Optional[Project]:
        data = await self.db.projects.find_one(ProjectQuerySet().by_uuid(uuid))
        return data and Project(id=data["_id"], **{k: v for k, v in data.items() if k != "_id"})

    async def get_by_relative_path(self, account_id: str, relative_path: str) -> Optional[Project]:
        data = await self.db.projects.find_one(ProjectQuerySet().by_relative_path(account_id, relative_path))
        return data and Project(id=data["_id"], **{k: v for k, v in data.items() if k != "_id"})

    async def list_for_account(self, account_id: str) -> list[Project]:
        cursor = self.db.projects.find({"account_id": account_id, "is_deleted": {"$ne": True}})
        return [Project(id=d["_id"], **{k: v for k, v in d.items() if k != "_id"}) async for d in cursor]

    async def save(self, project: Project):
        await self.db.projects.find_one_and_update(
            ProjectQuerySet().by_uuid(project.id),
            {
                "$set": project.model_dump(exclude={"id"}),
                "$setOnInsert": {"_id": project.id}
            },
            {"_id": 1},
            upsert=True,
            return_document=ReturnDocument.AFTER
        )
