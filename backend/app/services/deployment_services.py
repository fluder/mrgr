from dataclasses import dataclass
from datetime import datetime

from app.entities import DeploymentService
from app.exceptions import Forbidden
from infra.repositories import DeploymentServicesRepository

__all__ = ["DeploymentServicesService"]


@dataclass
class DeploymentServicesService:
    repo: DeploymentServicesRepository
    account_id: str

    async def upsert(self, name: str, environment: str, status: str) -> DeploymentService:
        if not self.account_id:
            raise Forbidden("Account is required")
        entity_id = DeploymentService.make_id(self.account_id, environment, name)
        existing = await self.repo.get(entity_id)
        now = datetime.now()
        if existing is None:
            entity = DeploymentService(
                id=entity_id,
                account_id=self.account_id,
                name=name,
                environment=environment,
                status=status,
                updated_at=now,
            )
        else:
            existing.status = status
            existing.updated_at = now
            entity = existing
        await self.repo.save(entity)
        return entity
