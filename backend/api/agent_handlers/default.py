from api_interface.schemas.proto import ObservableRpcEnvelopeSchema
from common.router import Router

agent_router = Router()


@agent_router.register_default_envelope()
async def handle_default_envelope(envelope: ObservableRpcEnvelopeSchema) -> bool:
    # forwards pushes and relayed replies by session_id alone -- our own
    # pending calls are already claimed by _on_envelope before this runs
    if not envelope.session_id:
        return False
    from infra.connection_manager import ws_connection_manager
    client = ws_connection_manager.get_client(envelope.session_id)
    if client is None:
        return True  # client disconnected — silently drop rather than fall through to _on_body
    await client.send_envelope(envelope)
    return True
