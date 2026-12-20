from dataclasses import dataclass
from app.entities import NotificationSettings
from infra.repositories import NotificationSettingsRepository

__all__ = ["NotificationSettingsService"]


@dataclass
class NotificationSettingsService:
    repo: NotificationSettingsRepository

    async def get(self, account_id: str) -> NotificationSettings:
        return await self.repo.get(account_id) or NotificationSettings.default(account_id)

    async def update(self, account_id: str, incoming: NotificationSettings) -> NotificationSettings:
        """Applies the client's settings (last write wins) and returns the stored state."""
        current = await self.get(account_id)
        incoming = incoming.model_copy(update={"id": account_id, "account_id": account_id})
        if current.merge(incoming):
            await self.repo.save(current)
        return current
