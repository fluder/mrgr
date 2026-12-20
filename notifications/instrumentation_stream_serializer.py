"""What notifications's stream-serializer traces (scripts/stream_serializer.py imports it first). Same syntax and
mechanism as instrumentation.py (common/tracing_imports.py); nothing is installed with tracing off.

Roots: one per serialized CDC event, 'stream <collection> <operation>' with trace.kind=stream
(EntityStreamSerializer._handle); its children are the conversion and the NATS KV publishes. Events of
collections the serializer doesn't map are skipped without a span.
"""
from common.tracing import configure_span_caps, tracing_requested

INCLUDE = [
    "api.schemas",  # CDC document -> stream event conversions (from_debezium_event)
    "entity_stream.**",
]

EXCLUDE = [
    # The consume loop: it runs as long as the process (one root per event is _handle).
    "entity_stream.entity_stream_serializer.EntityStreamSerializer.run",
    # Per-call name helper of the NATS engine.
    "entity_stream.engines.bus.nats.NatsBusEngine._bucket",
]

# Span cap, the safety net for what EXCLUDE misses (see instrumentation.py).
SPAN_CAP_SECONDS = 120
SPAN_CAPS: dict[str, float | None] = {
}

configure_span_caps(SPAN_CAP_SECONDS, SPAN_CAPS)

if tracing_requested():
    from common import tracing_imports

    tracing_imports.install(INCLUDE, EXCLUDE)
