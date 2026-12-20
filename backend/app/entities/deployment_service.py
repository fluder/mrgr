import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from app.exceptions import ConflictUpdate

__all__ = ["DeploymentService"]


def _make_id(account_id: str, environment: str, name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{account_id}:{environment}:{name}"))


class DeploymentService(BaseModel):
    id: str
    account_id: str
    name: str
    environment: str   # 'dev' or 'prod'
    status: str
    updated_at: datetime = Field(default_factory=datetime.now)
    is_deleted: bool = False

    @classmethod
    def make_id(cls, account_id: str, environment: str, name: str) -> str:
        return _make_id(account_id, environment, name)

    def merge(self, other: "DeploymentService"):
        if other.updated_at <= self.updated_at:
            raise ConflictUpdate("Conflict update")
        self.status = other.status
        self.updated_at = other.updated_at
        self.is_deleted = other.is_deleted
