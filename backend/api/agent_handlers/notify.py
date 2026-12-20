from api_interface.schemas.notifications import NotifyAckSchema, NotifySchema
from common.router import Router
from infra.agent_relay_connection import AgentRelayConnection

agent_router = Router()


@agent_router.register("notify")
async def handle_notify(event: NotifySchema, agent_connection: AgentRelayConnection) -> NotifyAckSchema:
    """Agent-wide notification event (no session_id). Enriched with the project and queued to NATS
    for the notifications service. The ack lets the agent drop it from its outbox."""
    from notifications_runtime import notifications_service
    await notifications_service.notify(agent_connection.account_id, event)
    return NotifyAckSchema(id=event.id)
