import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from app.entities import Notification, PushSubscription
from infra.repositories import PushSubscriptionsRepository
from infra.webpush import WebPushSender

logger = logging.getLogger("notifications")

__all__ = ["PushSubscriptionsService"]


@dataclass
class PushSubscriptionsService:
    """The account's Web Push devices: (un)subscribing and delivering to all of them. A subscription the push
    service reports gone (404/410), or one failing for longer than `expiration`, is pruned."""
    repo: PushSubscriptionsRepository
    sender: WebPushSender
    expiration: timedelta = timedelta(hours=24)

    async def public_key(self) -> str:
        """VAPID public key the browser needs to subscribe."""
        return await self.sender.public_key()

    async def subscribe(self, account_id: str, endpoint: str, keys: dict[str, str], user_agent: Optional[str] = None) -> PushSubscription:
        sub = PushSubscription(
            id=PushSubscription.make_id(endpoint),
            account_id=account_id,
            endpoint=endpoint,
            keys=keys,
            user_agent=(user_agent or "")[:300],
        )
        await self.repo.save(sub)
        return sub

    async def unsubscribe(self, account_id: str, endpoint: str) -> None:
        await self.repo.delete(PushSubscription.make_id(endpoint), account_id=account_id)

    async def send(self, account_id: str, n: Notification) -> int:
        """Pushes `n` to all of the account's devices; returns to how many it was delivered."""
        payload = {"id": n.id, "title": n.title, "body": n.body, "url": n.url, "tag": n.id, "category": n.category}
        sent = 0
        for sub in await self.repo.for_account(account_id):
            result = await self.sender.send(sub.subscription_info(), payload, topic=n.id.replace("-", "")[:32])
            if result.ok:
                sent += 1
                if sub.failing_since is not None:
                    await self.repo.set_failing(sub.id, None)
                continue
            logger.warning("push to %s failed: %s", sub.endpoint[:60], result.error)
            now = datetime.now()
            if result.gone or (sub.failing_since and now - sub.failing_since > self.expiration):
                await self.repo.delete(sub.id)
            elif sub.failing_since is None:
                await self.repo.set_failing(sub.id, now)
        return sent

    async def send_test(self, account_id: str, title: str, body: str) -> int:
        """"Send test" in the settings: bypasses preferences and isn't stored."""
        n = Notification(id="test", account_id=account_id, event_id="test", category="test",
                         title=title, body=body, url="/", created_at=datetime.now())
        return await self.send(account_id, n)
