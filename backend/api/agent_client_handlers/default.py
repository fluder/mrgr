import json
import re

from api_interface.schemas.proto import ObservableRpcEnvelopeSchema, MsgType
from common.router import Router
from common.tracing import current_traceparent, traced
from infra.agent_relay_connection import AgentRelayConnection

agent_client_router = Router()


_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_CHAIN_PEEK_LIMIT = 4096  # chars: larger frames (file contents, long args) are not parsed for a name


def _chain(envelope: ObservableRpcEnvelopeSchema) -> str:
    """'project.agent_sessions.N.run_prompt' of a small single-frame rpc_call (indexes / uuids as N), else ''.
    Method names only: arguments are never read."""
    if envelope.req_type != "rpc_call" or not envelope.data or len(envelope.data) > _CHAIN_PEEK_LIMIT \
            or envelope.chunk_end is False:
        return ""
    try:
        steps = json.loads(envelope.data).get("chain") or []
        return ".".join("N" if str(s.get("method", "")).isdigit() or _UUID.fullmatch(str(s.get("method", "")))
                        else str(s.get("method", "")) for s in steps)
    except Exception:
        return ""


def _relay_name(envelope: ObservableRpcEnvelopeSchema, client_connection: AgentRelayConnection) -> str:
    chain = _chain(envelope)
    return f"relay rpc {chain}" if chain else f"relay {envelope.req_type or envelope.msg_type}"


def _relay_attrs(envelope: ObservableRpcEnvelopeSchema, client_connection: AgentRelayConnection) -> dict:
    attrs = {"rpc.msg_type": str(envelope.msg_type), "rpc.req_type": envelope.req_type or ""}
    if chain := _chain(envelope):
        attrs["rpc.chain"] = chain
    return attrs


@agent_client_router.register_default_envelope()
@traced(name=_relay_name, kind="relay", args=False, attrs=_relay_attrs)
async def handle_default_envelope(
    envelope: ObservableRpcEnvelopeSchema,
    client_connection: AgentRelayConnection,
) -> bool:
    # Reply routes back via the agent echoing session_id on every reply frame
    # (see agent_handlers/default.py) -- no request_id-tracking table needed.
    if envelope.msg_type != MsgType.request or client_connection.has_local_handler(envelope.req_type):
        return False
    from infra.connection_manager import ws_connection_manager
    agent_connection = ws_connection_manager.get_agent(client_connection.account_id)
    if agent_connection is None:
        await client_connection.send_error("Agent not connected", envelope.request_id, client_connection.session_id)
        return True
    # traceparent: always this relay span's (None when tracing is off), never one the browser sent.
    forwarded = envelope.model_copy(update={"session_id": client_connection.session_id,
                                            "traceparent": current_traceparent()})
    await agent_connection.send_envelope(forwarded)
    return True
