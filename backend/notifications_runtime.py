"""Process-wide notification components of backend-api. Notifications themselves live in the
`notifications` service: the backend publishes agent events and tab presence to NATS (`notifications_service`) and
proxies the user's requests (settings in the stream push, `/api/notifications/*`) to it (`client`).
The contract is declared in `api_interface.schemas.notifications`."""
import settings
from deps import mongo_client
from app.services import NotificationsService
from infra.notification_queue import NotificationQueue
from infra.notifications_client import NotificationsClient
from infra.repositories import ProjectsRepository

queue = NotificationQueue(
    settings.NATS_URL,
    settings.NATS_NOTIFY_STREAM, settings.NATS_NOTIFY_SUBJECT,
    settings.NATS_PRESENCE_STREAM, settings.NATS_PRESENCE_SUBJECT,
)
notifications_service = NotificationsService(projects=ProjectsRepository(db=getattr(mongo_client, settings.MONGO_DB)), queue=queue)
client = NotificationsClient(settings.NOTIFICATIONS_SERVICE_URL, timeout=settings.NOTIFICATIONS_SERVICE_TIMEOUT)


async def stop() -> None:
    await client.close()
    await queue.close()
