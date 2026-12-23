"""OpenTelemetry spans for mrgr services: @traced, applied to whole modules by each service's rules file
(instrumentation.py, imported first; mechanism: common.tracing_imports).

Tracing is off unless the standard OpenTelemetry env asks for an exporter:
  OTEL_EXPORTER_OTLP_ENDPOINT=<url>   export spans over OTLP (needs an OTLP exporter package)
  OTEL_TRACES_EXPORTER=console        print finished spans to stdout (local checks)
OTEL_SERVICE_NAME names the service (default: setup_tracing's argument). When off, a decorated
function costs one flag check per call.
"""
import asyncio
import contextlib
import contextvars
import functools
import inspect
import logging
import os
import threading
import time
from typing import Any, Callable, Optional, TypeVar, Union, overload

from opentelemetry import context as otel_context
from opentelemetry import trace

from common import brief_args, mask_url_credentials
from opentelemetry.trace import Status, StatusCode

logger = logging.getLogger(__name__)

F = TypeVar("F", bound=Callable[..., Any])

_enabled = False
_tracer = trace.get_tracer("mrgr")
_name_prefix = ""  # stripped from module paths in default span names (configure_span_names)
_no_trace: contextvars.ContextVar[bool] = contextvars.ContextVar("mrgr_no_trace", default=False)  # untraced(strict=True)


_KIND = "trace.kind"


def _root_kind_processor() -> Any:
    """Span processor: every trace root has `trace.kind` (one Jaeger filter per kind of trace). Entry
    points set theirs (traced(kind=...): rpc, session, ws); the acp library's own spans get `acp`;
    any other root (a background job, or a function that became a root on its own) gets `background`.
    A span whose parent is remote (another service's span, see remote_parent) is this service's root."""
    from opentelemetry.sdk.trace import SpanProcessor

    class _RootKind(SpanProcessor):
        def on_start(self, span: Any, parent_context: Any = None) -> None:
            if (span.parent is None or span.parent.is_remote) and not (span.attributes or {}).get(_KIND):
                span.set_attribute(_KIND, "acp" if span.name.startswith("acp.") else "background")

    return _RootKind()


def _exporters() -> tuple[Optional[str], set[str]]:
    otlp = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    exporters = {e.strip() for e in os.environ.get("OTEL_TRACES_EXPORTER", "").split(",") if e.strip()}
    return otlp, exporters


def tracing_requested() -> bool:
    """True when the OpenTelemetry env asks for an exporter (setup_tracing will turn tracing on)."""
    otlp, exporters = _exporters()
    return bool(otlp) or "console" in exporters


def configure_span_names(strip_prefix: str = "") -> None:
    """Default span names are '<module>.<qualname>' with `strip_prefix` removed from the module path
    (the agent: 'agent.'). Names are fixed when a function is decorated: call it in the rules file, before
    the modules it covers are imported."""
    global _name_prefix
    _name_prefix = strip_prefix


def setup_tracing(default_service: str) -> bool:
    """Install the tracer provider once at service startup (no-op unless an exporter is asked for).
    Returns whether tracing is on."""
    global _enabled, _tracer
    if _enabled:
        return True
    if not tracing_requested():
        return False
    otlp, exporters = _exporters()
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SimpleSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": os.environ.get("OTEL_SERVICE_NAME", default_service)}),
                              sampler=_cap_sampler())
    if "console" in exporters:
        provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
    if otlp:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        except ImportError:
            logger.warning("tracing: OTEL_EXPORTER_OTLP_ENDPOINT is set but no OTLP exporter package is installed")
        else:
            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    provider.add_span_processor(_root_kind_processor())
    trace.set_tracer_provider(provider)
    _tracer = trace.get_tracer("mrgr")
    _enabled = True
    threading.Thread(target=_sweeper, name="tracing-span-cap", daemon=True).start()
    logger.info("tracing: on (otlp=%s exporters=%s, span cap %s s)", otlp or "-", ",".join(sorted(exporters)) or "-",
                _cap_default)
    from common import tracing_imports
    tracing_imports.log_summary()
    return True

# ---- span cap: no span stays open longer than its cap -------------------------------------------------
# A span older than its cap (instrumentation.py: SPAN_CAP_SECONDS, SPAN_CAPS) is ended by one sweeper
# thread and marked truncated=true; the function keeps running. Below a truncated span nothing is recorded
# (_CapSampler drops it, and so everything under it) except declared roots (traced(kind=...)), which then
# start their own trace.
_TRUNCATED = "truncated"
_cap_default: Optional[float] = 120.0
_cap_rules: dict[str, Optional[float]] = {}
_open_spans: dict[int, tuple[Any, float, float, str]] = {}  # id(span) -> (span, deadline, cap, function)
_warned: dict[str, list] = {}  # function -> [last warning time, truncations since]
_WARN_EVERY = 600.0


def configure_span_caps(default: Optional[float], caps: Optional[dict[str, Optional[float]]] = None) -> None:
    """Max span age in seconds (None: no cap); caps: per pattern ("pkg.mod.Class.method", "pkg.mod",
    "pkg.**": that name and everything under it, the longest pattern wins)."""
    global _cap_default, _cap_rules
    _cap_default = default
    _cap_rules = {p.removesuffix(".**"): v for p, v in (caps or {}).items()}


def _cap_for(full_name: str) -> Optional[float]:
    best, cap = -1, _cap_default
    for pattern, value in _cap_rules.items():
        if (full_name == pattern or full_name.startswith(pattern + ".")) and len(pattern) > best:
            best, cap = len(pattern), value
    return cap


def _is_truncated(span: Any) -> bool:
    attributes = getattr(span, "attributes", None)
    return bool(attributes) and attributes.get(_TRUNCATED) is True


def _stale(span: Any) -> bool:
    """The span ended more than the default cap ago: what still starts under it is a leaked long-lived task
    (one that copied the context of the call that started it), and would grow that trace without bound."""
    end = getattr(span, "end_time", None)
    return end is not None and _cap_default is not None and time.time_ns() - end > _cap_default * 1e9


def _suppressed(span: Any) -> bool:
    """Truncated, dropped below a truncated span, or stale: nothing is recorded under it."""
    ctx = span.get_span_context()
    return ctx.is_valid and (not ctx.trace_flags.sampled or _is_truncated(span) or _stale(span))


def _watch(span: Any, cap: Optional[float], full_name: str) -> Optional[int]:
    if cap is None or not span.is_recording():
        return None
    key = id(span)
    _open_spans[key] = (span, time.monotonic() + cap, cap, full_name)
    return key


def _sweep_once(now: float) -> None:
    for key, (span, deadline, cap, full_name) in list(_open_spans.items()):
        if now < deadline or _open_spans.pop(key, None) is None:
            continue  # not due, or the function just ended it
        span.set_attributes({_TRUNCATED: True, "truncated.after_s": cap})
        span.end()
        _warn_truncated(span.name, full_name, cap, now)


def _warn_truncated(span_name: str, full_name: str, cap: float, now: float) -> None:
    state = _warned.get(full_name)
    if state is None:
        _warned[full_name] = [now, 0]
        logger.warning("tracing: span %s truncated after %g s - exclude %s or raise its cap (instrumentation.py)",
                       span_name, cap, full_name)
        return
    state[1] += 1
    if now - state[0] >= _WARN_EVERY:
        logger.warning("tracing: span %s truncated %d more times in the last %d min", span_name, state[1],
                       int((now - state[0]) // 60))
        state[0], state[1] = now, 0


def _sweep_interval() -> float:
    caps = [c for c in [_cap_default, *_cap_rules.values()] if c is not None]
    return min(5.0, max(0.2, min(caps) / 10)) if caps else 5.0


def _sweeper() -> None:
    while True:
        time.sleep(_sweep_interval())
        try:
            _sweep_once(time.monotonic())
        except Exception:
            logger.exception("tracing: span cap sweep failed")


def _cap_sampler() -> Any:
    """Drops every span whose parent is truncated or stale (ended > cap ago); under a dropped span
    ParentBased drops the rest."""
    from opentelemetry.sdk.trace.sampling import ALWAYS_ON, Decision, ParentBased, Sampler, SamplingResult

    class _CapSampler(Sampler):
        def __init__(self) -> None:
            self._base = ParentBased(ALWAYS_ON)

        def should_sample(self, parent_context, trace_id, name, kind=None, attributes=None, links=None,
                          trace_state=None):
            parent = trace.get_current_span(parent_context)
            if _is_truncated(parent) or _stale(parent):
                return SamplingResult(Decision.DROP)
            return self._base.should_sample(parent_context, trace_id, name, kind, attributes, links, trace_state)

        def get_description(self) -> str:
            return "CapSampler"

    return _CapSampler()


# ---- trace context across services: W3C traceparent in a request envelope --------------------------------
def current_traceparent() -> Optional[str]:
    """The W3C traceparent of the current span, for a request sent to another service (the envelope's
    traceparent field), so the receiver's spans join this trace. None when tracing is off or there is no
    sampled span: then nothing is sent."""
    if not _enabled:
        return None
    ctx = trace.get_current_span().get_span_context()
    if not ctx.is_valid or not ctx.trace_flags.sampled:
        return None
    return f"00-{ctx.trace_id:032x}-{ctx.span_id:016x}-{int(ctx.trace_flags):02x}"


def remote_parent(traceparent: Optional[str]) -> Any:
    """Context manager: run the block under the remote span named by a W3C `traceparent` (another
    service's request), so the spans it starts join that trace; the first of them counts as this service's
    root (it keeps its trace.kind). A no-op when tracing is off or the value is missing or invalid.
    Only the block runs under it: tasks it starts still begin clean (install_task_factory)."""
    if not _enabled or not traceparent:
        return contextlib.nullcontext()
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    ctx = TraceContextTextMapPropagator().extract({"traceparent": traceparent})
    span = trace.get_current_span(ctx)
    if not span.get_span_context().is_valid:
        return contextlib.nullcontext()
    return trace.use_span(span, end_on_exit=False, record_exception=False, set_status_on_exception=False)


def install_task_factory(loop: Optional[asyncio.AbstractEventLoop] = None) -> bool:
    """A task never belongs to the trace of whoever created it: every task of `loop` (default: the running
    one) starts with a copy of the creator's context WITHOUT the current span (other context variables
    as they are). So a connection's receive loop, a watcher or a debounced refresh started inside a traced
    call is not recorded under that call, which ends long before it; its spans start their own traces.
    A caller that passes context= explicitly gets exactly that context (the way to keep a fan-out inside a
    request in its trace: asyncio.create_task(coro, context=contextvars.copy_context())). Chains to a task
    factory set before. Only when tracing is on (False: nothing installed)."""
    if not _enabled:
        return False
    loop = loop or asyncio.get_running_loop()
    previous = loop.get_task_factory()
    if getattr(previous, "__mrgr_untraced_tasks__", False):
        return True

    def factory(loop: asyncio.AbstractEventLoop, coro: Any, **kwargs: Any) -> asyncio.Future:
        if kwargs.get("context") is None:
            context = contextvars.copy_context()
            context.run(otel_context.attach, otel_context.Context())
            kwargs["context"] = context
        if previous is not None:
            return previous(loop, coro, **kwargs)
        return asyncio.Task(coro, loop=loop, **kwargs)

    factory.__mrgr_untraced_tasks__ = True  # type: ignore[attr-defined]
    loop.set_task_factory(factory)
    logger.info("tracing: task factory installed (tasks start without the creator's span)")
    return True


def _span_name(func: Callable[..., Any]) -> str:
    module = func.__module__
    if _name_prefix:
        module = module.removeprefix(_name_prefix)
    return f"{module}.{func.__qualname__}"


@overload
def traced(func: F) -> F: ...
@overload
def traced(name: Optional[Union[str, Callable[..., str]]] = None, *, attrs: Optional[Callable[..., dict]] = None,
           args: bool = True, kind: Optional[str] = None) -> Callable[[F], F]: ...


def traced(func: Any = None, name: Optional[Union[str, Callable[..., str]]] = None, *,
           attrs: Optional[Callable[..., dict]] = None, args: bool = True, kind: Optional[str] = None) -> Any:
    """Run the function in a span (`@traced`, or `@traced(kind=..., attrs=..., args=False)` for what differs
    from the default; the span name is always the default module.Class.function path, except where name= is
    needed to tell spans apart, e.g. an rpc / http root): sync or async,
    exceptions are recorded on the span and re-raised. The call's arguments become span
    attributes `arg.<name>` in brief (common.brief_args: no file contents or secrets);
    attrs(*args, **kwargs) adds or overrides attributes; args=False records no arguments;
    name may be a function of the call's arguments returning the span name; kind is the
    `trace.kind` of the span when it is a trace root or its parent is remote (entry points: rpc, session, ws, named background
    jobs; any other root gets `background` from _RootKind); a function with a kind is a declared root: below
    a truncated span it starts its own trace. Spans are ended at their cap (see configure_span_caps).
    Generator functions are returned as they are (a span would end before the first item).
    Nothing is evaluated when tracing is off."""
    if isinstance(func, str):
        func, name = None, func
    if func is None:
        return lambda f: traced(f, name, attrs=attrs, args=args, kind=kind)
    if inspect.isgeneratorfunction(func) or inspect.isasyncgenfunction(func):
        return func
    static_name = name if isinstance(name, str) else _span_name(func)
    namer = name if callable(name) else None
    record_args = args
    start_attrs = {_KIND: kind} if kind else None

    cap_cache: list = []  # [cap seconds or None], resolved at the first traced call (rules are set by then)
    full_name = f"{func.__module__}.{func.__qualname__}"

    @contextlib.contextmanager
    def _span(a, kw):
        span_name = static_name
        if namer is not None:
            try:
                span_name = namer(*a, **kw)
            except Exception:
                logger.debug("tracing: span name of %s failed", static_name, exc_info=True)
        parent = trace.get_current_span()
        context = None
        if start_attrs is not None and _suppressed(parent):
            context = otel_context.Context()  # a declared root below a truncated span: its own trace
        # The kind only on a root: Jaeger's attribute search matches any span of a trace. A span under a
        # remote parent (another service's span) is this service's root, so it keeps its kind.
        parent_ctx = parent.get_span_context()
        root = start_attrs is not None and (context is not None or not parent_ctx.is_valid or parent_ctx.is_remote)
        span = _tracer.start_span(span_name, context=context, attributes=start_attrs if root else None,
                                  record_exception=False, set_status_on_exception=False)
        if not cap_cache:
            cap_cache.append(_cap_for(full_name))
        key = _watch(span, cap_cache[0], full_name)
        try:
            with trace.use_span(span, end_on_exit=False, record_exception=False, set_status_on_exception=False):
                yield span
        finally:
            if key is None or _open_spans.pop(key, None) is not None:
                span.end()  # else the sweeper ended it at the cap

    try:
        sig: Optional[inspect.Signature] = inspect.signature(func)
    except (TypeError, ValueError):
        sig = None

    def _set_attrs(span, a, kw):
        if not span.is_recording():
            return
        try:
            if record_args and sig is not None:
                bound = sig.bind_partial(*a, **kw).arguments
                brief = brief_args([(k, v) for k, v in bound.items() if k not in ("self", "cls")])
                span.set_attributes({f"arg.{k}": v for k, v in brief.items() if v is not None})
            if attrs is not None:
                span.set_attributes({k: mask_url_credentials(v) if isinstance(v, str) else v
                                     for k, v in attrs(*a, **kw).items()})
        except Exception:
            logger.debug("tracing: attributes of %s failed", static_name, exc_info=True)

    if inspect.iscoroutinefunction(func):
        @functools.wraps(func)
        async def async_wrapper(*args, **kwargs):
            if not _enabled or _no_trace.get():
                return await func(*args, **kwargs)
            with _span(args, kwargs) as span:
                _set_attrs(span, args, kwargs)
                try:
                    return await func(*args, **kwargs)
                except BaseException as e:
                    _record(span, e)
                    raise
        async_wrapper.__traced__ = True  # type: ignore[attr-defined]
        return async_wrapper

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        if not _enabled or _no_trace.get():
            return func(*args, **kwargs)
        with _span(args, kwargs) as span:
            _set_attrs(span, args, kwargs)
            try:
                return func(*args, **kwargs)
            except BaseException as e:
                _record(span, e)
                raise
    wrapper.__traced__ = True  # type: ignore[attr-defined]
    return wrapper


def _record(span: Any, e: BaseException) -> None:
    import asyncio
    if not span.is_recording():
        return  # dropped below a truncated span, or ended at its cap
    if isinstance(e, asyncio.CancelledError):
        span.set_attribute("cancelled", True)
        return
    # Error texts can quote a URL with credentials (e.g. a failed clone): masked like the arguments.
    import traceback
    text, safe = str(e), _safe_error_text(e)
    message = mask_url_credentials(safe)
    stack = "".join(traceback.format_exception(e))
    span.record_exception(e, attributes={
        "exception.message": message,
        "exception.stacktrace": mask_url_credentials(stack.replace(text, safe) if safe != text else stack),
    })
    span.set_status(Status(StatusCode.ERROR, message[:200]))


def _safe_error_text(e: BaseException) -> str:
    """str(e) without the values it quotes where an error type is known to quote its input: a pydantic
    ValidationError lists each invalid field with its input value (an email, a password hash of a document),
    and a custom validator's message may quote it too: only the field and the error type are kept."""
    errors = getattr(e, "errors", None)
    if type(e).__name__ == "ValidationError" and callable(errors):
        try:
            items = errors(include_url=False, include_input=False, include_context=False)
            lines = [f"{len(items)} validation error(s) for {getattr(e, 'title', '?')}"]
            lines += [f"{'.'.join(str(p) for p in item.get('loc', ()))}: {item.get('type', '')}"
                      for item in items]
            return "\n".join(lines)
        except Exception:
            return f"{type(e).__name__} (details not recorded)"
    return str(e)


def untraced(func: F = None, *, strict: bool = False) -> Any:
    """Run an async function with tracing suppressed: it runs under a non-sampled span, so no span
    inside it is recorded (the parent-based sampler follows the parent). For noisy or long-lived entry
    points that are not functions of an instrumented module (e.g. a web framework route). Tasks it starts
    begin clean (install_task_factory), and declared roots (traced(kind=...)) inside still start their own
    trace - unless strict: then nothing at all is traced in the call, declared roots and the tasks it starts
    included (keep-alive messages). Costs one flag check when tracing is off."""
    if func is None:
        return lambda f: untraced(f, strict=strict)

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        if not _enabled:
            return await func(*args, **kwargs)
        from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags
        from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
        ids = RandomIdGenerator()
        ctx = SpanContext(ids.generate_trace_id(), ids.generate_span_id(), is_remote=False,
                          trace_flags=TraceFlags(TraceFlags.DEFAULT))
        token = _no_trace.set(True) if strict else None
        try:
            with trace.use_span(NonRecordingSpan(ctx), end_on_exit=False):
                return await func(*args, **kwargs)
        finally:
            if token is not None:
                _no_trace.reset(token)
    wrapper.__traced__ = True  # type: ignore[attr-defined]  # the import hook leaves it alone
    return wrapper


def trace_http_routes(app: Any, untraced_routes: Any = ()) -> None:
    """One trace root per HTTP request of a FastAPI `app` (trace.kind=http), named 'HTTP <METHOD> <route
    template>' - never the URL (a path can carry a token). ASGI arguments are not
    recorded. Routes whose template is in `untraced_routes` run with tracing off ("ws:*": every WebSocket
    route). Call after all routers are included, only when tracing is on (setup_tracing returned True)."""
    from fastapi.routing import APIRoute, APIWebSocketRoute
    untraced_set = set(untraced_routes)
    for route in app.routes:
        if isinstance(route, APIWebSocketRoute):
            if "ws:*" in untraced_set or route.path in untraced_set:
                route.app = untraced(route.app)
            continue
        if not isinstance(route, APIRoute):
            continue
        if route.path in untraced_set:
            route.app = untraced(route.app)
        else:
            route.app = traced(route.app, name=lambda scope, receive, send, path=route.path: f"HTTP {scope.get('method', '')} {path}",
                               kind="http", args=False,
                               attrs=lambda scope, receive, send: {"http.method": scope.get("method", "")})
