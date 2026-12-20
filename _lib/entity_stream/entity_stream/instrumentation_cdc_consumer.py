"""What the cdc_consumer service traces (scripts/cdc_consumer imports it first). Same syntax and mechanism as
the services' instrumentation.py (common/tracing_imports.py); nothing is installed with tracing off.

Roots: one per published database change, 'cdc <collection> <operation>' with trace.kind=cdc
(CDCStreamer._publish); its children are the bus publish and the resume token save. A first start without a
resume token publishes every document once (full sync): one root each.
"""
from common.tracing import configure_span_caps, tracing_requested

INCLUDE = [
    "entity_stream.**",
]

EXCLUDE = [
    # Imported before the hook: the package itself (empty) and this rules file.
    "entity_stream",
    "entity_stream.instrumentation_cdc_consumer",
    # The watch loop: it runs as long as the process (one root per change is _publish).
    "entity_stream.cdc_streamer.CDCStreamer.watch_database",
    # Per-call name helper of the NATS engine.
    "entity_stream.engines.bus.nats.NatsBusEngine._bucket",
]

# Span cap, the safety net for what EXCLUDE misses.
SPAN_CAP_SECONDS = 120
SPAN_CAPS: dict[str, float | None] = {
}

configure_span_caps(SPAN_CAP_SECONDS, SPAN_CAPS)

if tracing_requested():
    from common import tracing_imports

    tracing_imports.install(INCLUDE, EXCLUDE)
