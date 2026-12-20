import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

__all__ = ["PushSubscription"]


class PushSubscription(BaseModel):
    # uuid5 of the endpoint URL: one row per browser/device subscription.
    id: str
    account_id: str
    endpoint: str
    keys: dict[str, str]
    user_agent: str = ""
    created_at: datetime = Field(default_factory=datetime.now)
    failing_since: Optional[datetime] = None

    @staticmethod
    def make_id(endpoint: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, endpoint))

    def subscription_info(self) -> dict:
        return {"endpoint": self.endpoint, "keys": self.keys}
