import logging
from dataclasses import dataclass
from typing import Optional

from api_interface.schemas.notifications import NotifyMessageSchema, NotifySchema, PresenceMessageSchema, PresenceSchema
from app.entities import Project
from infra.notification_queue import NotificationQueue
from infra.repositories import ProjectsRepository

logger = logging.getLogger("services")

__all__ = ["NotificationsService", "find_project"]


def find_project(projects: list[Project], path: Optional[str], managed_repo_url: Optional[str]) -> Optional[Project]:
    """Same matching as the frontend's ProjectStore.selectedProjectId."""
    if managed_repo_url:
        return next((p for p in projects if p.repo_url == managed_repo_url), None)
    if not path:
        return None
    best = None
    for p in projects:
        rel = p.relative_path
        if p.repo_url or not rel:
            continue
        if path == rel or path.endswith("/" + rel):
            if best is None or len(rel) > len(best.relative_path):
                best = p
    return best


@dataclass
class NotificationsService:
    """backend-api's side of notifications: hands agent events and tab presence to the notifications
    service through NATS (never calls the service, so these work while it is down)."""
    projects: ProjectsRepository
    queue: NotificationQueue

    async def notify(self, account_id: str, event: NotifySchema) -> None:
        """Resolves the event's project (owned by the backend) and queues it for the notifications service."""
        project = find_project(await self.projects.list_for_account(account_id), event.project_path, event.managed_repo_url)
        await self.queue.publish_notify(account_id, NotifyMessageSchema(
            id=event.id,
            category=event.category,
            title=event.title,
            body=event.body,
            project_id=project.id if project else None,
            project_name=project.name if project else None,
            agent_session_id=event.agent_session_id,
            data=event.data,
            created_at=event.created_at,
        ))

    async def presence(self, account_id: str, tab_id: str, presence: PresenceSchema) -> None:
        await self.queue.publish_presence(PresenceMessageSchema(
            account_id=account_id, tab_id=tab_id,
            **presence.model_dump(exclude={"type"}),
        ))

    async def tab_gone(self, account_id: str, tab_id: str) -> None:
        await self.queue.publish_presence(PresenceMessageSchema(account_id=account_id, tab_id=tab_id, gone=True))
