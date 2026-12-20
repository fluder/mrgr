from dataclasses import dataclass
from typing import Optional

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.entities import DeploymentService
from infra.query.deployment_service import DeploymentServiceQuerySet

__all__ = ["DeploymentServicesRepository"]


@dataclass
class DeploymentServicesRepository:
    db: AsyncDatabase

    async def get(self, uuid: str) -> Optional[DeploymentService]:
        data = await self.db.deployment_services.find_one(DeploymentServiceQuerySet().by_uuid(uuid))
        return data and DeploymentService(id=data["_id"], **{k: v for k, v in data.items() if k != "_id"})

    async def save(self, service: DeploymentService):
        await self.db.deployment_services.find_one_and_update(
            DeploymentServiceQuerySet().by_uuid(service.id),
            {
                "$set": service.model_dump(exclude={"id"}),
                "$setOnInsert": {"_id": service.id},
            },
            {"_id": 1},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
