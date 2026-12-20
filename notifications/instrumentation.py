"""What notifications-api traces. Every coverage rule lives here: the traced code carries no markers for it.

Syntax: "pkg.mod" = exactly that module, "pkg.**" = the package with all its submodules; an EXCLUDE entry may
also name "pkg.mod.Class", "pkg.mod.Class.method" or "pkg.mod.func". Exclude wins. SPAN_CAPS patterns cover
the name and everything under it; the longest pattern wins.

Imported first by notifications-api (main.py). With tracing off (no OTEL exporter in the env) nothing is
installed and the plain code runs. Every function and method of an included module gets a span named
"<module>.<qualname>"; generators, properties, dunders, nested functions and pydantic hooks are never traced.
Mechanism: common/tracing_imports.py (the same as backend-api's and the agent's).
Explicit @traced(...) in the code stays only where it carries more than coverage: the computed name and
trace.kind of a root, args=False where a secret is an argument.
"""
from common.tracing import configure_span_caps, tracing_requested

INCLUDE = [
    "api.**",
    "app.**",
    "infra.**",
]

EXCLUDE = [
    # NATS consumer loops: they run as long as the process (one task each, started in runtime.start).
    "infra.bus.NotificationsBus.consume_notify",
    "infra.bus.NotificationsBus.consume_presence",
]

# Routes run with tracing off (common.tracing.trace_http_routes; "ws:*" = every WebSocket route).
UNTRACED_ROUTES = [
    "/internal/health/",  # probes
    "/internal/stream/",  # backend-api's POST /stream/ push (constant background traffic, untraced there too)
]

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
