import logging

from api_interface.schemas.notifications import PresenceAckSchema, PresenceSchema
from common.router import Router
from infra.agent_relay_connection import AgentRelayConnection

agent_client_router = Router()
logger = logging.getLogger("services")


@agent_client_router.register("presence")
async def handle_presence(presence: PresenceSchema, client_connection: AgentRelayConnection) -> PresenceAckSchema:
    """The tab reports what it shows (not relayed to the agent). Published to NATS for the notifications
    service, which skips push for what a focused tab shows and marks that read/resolved."""
    from notifications_runtime import notifications_service
    try:
        await notifications_service.presence(client_connection.account_id, client_connection.session_id, presence)
    except Exception:
        logger.exception("presence publish failed")
        return PresenceAckSchema(ok=False)
    return PresenceAckSchema()
