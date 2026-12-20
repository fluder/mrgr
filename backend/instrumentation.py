"""What the backend traces. Every coverage rule lives here: the traced code carries no markers for it.

Syntax: "pkg.mod" = exactly that module, "pkg.**" = the package with all its submodules; an EXCLUDE entry may
also name "pkg.mod.Class", "pkg.mod.Class.method" or "pkg.mod.func". Exclude wins. SPAN_CAPS patterns cover
the name and everything under it; the longest pattern wins.

Imported first by backend-api (main.py). With tracing off (no OTEL exporter in the env) nothing is installed
and the plain code runs. Every function and method of an included module gets a span named
"<module>.<qualname>"; generators, properties, dunders, nested functions and pydantic hooks are never traced.
Mechanism: common/tracing_imports.py (the same as the agent's).
Explicit @traced(...) in the code stays only where it carries more than coverage: the computed name and
trace.kind of a root (http, relay, ws), args=False where a token is an argument.
"""
from common.tracing import configure_span_caps, tracing_requested

INCLUDE = [
    "api.**",
    "app.**",
    "infra.**",
]

EXCLUDE = [
    # WebSocket endpoints and the relay connection loop: they live as long as the connection.
    "api.endpoints.ws.agent_ws_endpoint",
    "api.endpoints.ws.agent_client_ws_endpoint",
    "infra.agent_relay_connection.AgentRelayConnection.run",
    "infra.agent_relay_connection.AgentRelayConnection._stale_watchdog",
    "infra.agent_relay_connection.AgentRelayConnection._on_envelope",  # per frame; applies RELAY_UNTRACED_TYPES
    "infra.agent_relay_connection._untraced_on_envelope",
    # Name / attributes of the relay root: evaluated before its span starts (they would be roots themselves).
    "api.agent_client_handlers.default._chain",
    "api.agent_client_handlers.default._relay_name",
    "api.agent_client_handlers.default._relay_attrs",

    # Per relayed message (agent -> browser frames incl. change events; heartbeats): volume; a client RPC
    # has its own 'relay <req_type>' root, the agent's work is in the agent's trace.
    "api.agent_handlers.default.handle_default_envelope",
    "api.agent_handlers.misc.handle_ping",
    "api.agent_client_handlers.misc.handle_ping",
    "api.agent_client_handlers.presence.handle_presence",
    "infra.agent_relay_connection.FastApiWsTransport.send_text",
    "infra.connection_manager.WsConnectionManager.get_agent",
    "infra.connection_manager.WsConnectionManager.get_client",
    "infra.connection_manager.WsConnectionManager.get_clients",

    # /stream/ (constant background traffic; its HTTP route is untraced in main.py): its notifications push
    # runs in a task of its own, which would start new traces.
    "api.endpoints.stream",
    "infra.notifications_client",

    # Tiny helpers called per URL / attribute while a proxied page is rewritten.
    "api.endpoints.proxy._rewrite_set_cookie",
    "api.endpoints.proxy._rewrite_url",
    "api.endpoints.proxy._rewrite_srcset",
]

# Routes run with tracing off (main.py applies this list; "ws:*" = every WebSocket route). Their children are not
# recorded either; tasks they start begin clean, so declared roots inside (ws connects, relayed RPCs) still trace.
UNTRACED_ROUTES = [
    "/stream/",  # constant background traffic; its GET is an SSE stream that lives as long as the tab
    "ws:*",      # a WebSocket route lives as long as the connection; its auth dependencies would be own roots
]

# Relayed message types not traced at all (keep-alives: a one-span trace each, several per minute per tab),
# including what handles them locally (presence -> NATS publish).
RELAY_UNTRACED_TYPES = {"ping", "presence"}

# Span cap, the safety net for what EXCLUDE misses: a span older than this is ended and marked truncated=true
# (the function keeps running) and nothing more is recorded below it. A WARNING names each truncated span.
SPAN_CAP_SECONDS = 120

# Per-pattern caps in seconds (None = no cap), only for operations shown to take longer than the default.
SPAN_CAPS: dict[str, float | None] = {
}

configure_span_caps(SPAN_CAP_SECONDS, SPAN_CAPS)

if tracing_requested():
    from common import tracing_imports

    tracing_imports.install(INCLUDE, EXCLUDE)
