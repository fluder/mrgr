"""
Decorator-based message router with type-driven dependency injection.

The same pattern is needed by every ObservableRPC connection class in this
codebase (agent ``ServerConnection``, backend ``ObservableRpcConnection``):

- handler functions are registered by message ``type`` via ``@router.register("foo")``;
- ``@router.producer`` registers per-connection background tasks;
- handler parameters are resolved by **type annotation** from a context
  (long-lived services) plus the inbound ``data`` dict (per-message values).

This module is the single source of truth for that machinery — connection
classes plug it in and stay focused on transport/envelope concerns.

Resolution rules (in :func:`resolve_deps`, applied in order per parameter):

1. ``dict``-annotated (or unannotated) parameter — receives the full
   ``data`` dict.
2. Annotation is a key in ``context`` — injected directly.
3. Annotation is ``Optional[T]`` / ``T | None`` and ``T`` is a context key
   — injected (possibly ``None``).
4. Annotation is a Pydantic ``BaseModel`` subclass — materialized via
   ``cls(**data)`` (raises ``ValidationError`` on invalid input).
5. Otherwise — pulled from ``data[name]`` with the parameter's default
   (or ``None``) as the fallback.
"""

import asyncio
import inspect
import logging
import types
import typing
from typing import Any, Callable

from pydantic import BaseModel

logger = logging.getLogger("common.router")


# ---------------------------------------------------------------------------
# Dependency resolution
# ---------------------------------------------------------------------------


def resolve_deps(handler: Callable, data: dict, context: dict) -> dict:
    """Resolve handler kwargs from *data* and type-keyed *context*.

    See module docstring for the full ordering of resolution rules.
    """
    localns = {cls.__name__: cls for cls in context if isinstance(cls, type)}
    try:
        hints = typing.get_type_hints(handler, localns=localns)
    except Exception:
        hints = {}
    sig = inspect.signature(handler)
    kwargs: dict = {}
    for name, param in sig.parameters.items():
        annotation = hints.get(name, inspect.Parameter.empty)
        if annotation is inspect.Parameter.empty or annotation is dict:
            kwargs[name] = data
            continue
        origin = typing.get_origin(annotation)
        args = typing.get_args(annotation)
        is_union = origin is typing.Union or (
            hasattr(types, "UnionType") and isinstance(annotation, types.UnionType)
        )
        if is_union:
            inner = next((a for a in args if a is not type(None)), None)
            if inner is not None and inner in context:
                kwargs[name] = context.get(inner)
                continue
        elif annotation in context:
            kwargs[name] = context[annotation]
            continue
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            kwargs[name] = annotation(**data)
            continue
        default = param.default if param.default is not inspect.Parameter.empty else None
        kwargs[name] = data.get(name, default)
    return kwargs


def missing_required_deps(handler: Callable, context: dict) -> list[str]:
    """Names of required (non-Optional) context-typed parameters whose
    context value is currently ``None``.

    The agent uses this to silently skip per-session handlers when the
    inbound request has no session bound to it."""
    localns = {cls.__name__: cls for cls in context if isinstance(cls, type)}
    try:
        hints = typing.get_type_hints(handler, localns=localns)
    except Exception:
        return []
    sig = inspect.signature(handler)
    missing: list[str] = []
    for name in sig.parameters:
        annotation = hints.get(name, inspect.Parameter.empty)
        if annotation is inspect.Parameter.empty or annotation is dict:
            continue
        origin = typing.get_origin(annotation)
        args = typing.get_args(annotation)
        is_optional = (origin is typing.Union or (
            hasattr(types, "UnionType") and isinstance(annotation, types.UnionType)
        )) and type(None) in args
        if not is_optional and annotation in context and context[annotation] is None:
            missing.append(name)
    return missing


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------


class Router:
    """Registry of handlers, an optional default, and producers.

    A connection class typically holds one composite Router and merges
    others into it via :meth:`include`.  Services registered alongside an
    included router populate the dispatch context, so handlers receive
    them via type-annotated parameters.
    """

    def __init__(self) -> None:
        self._handlers: dict[str, Callable] = {}
        self._default_envelope_handler: Callable | None = None
        self._producers: list[Callable] = []
        self._context: dict = {}

    # ---- registration ---------------------------------------------------

    def register(self, msg_type: str) -> Callable:
        """Decorator: register *func* as the handler for *msg_type*."""
        def decorator(func: Callable) -> Callable:
            self._handlers[msg_type] = func
            return func
        return decorator

    def register_default_envelope(self) -> Callable:
        """Decorator: register *func* as the fallback handler invoked on the
        raw envelope, before reassembly. Returns bool: True = handled (stop),
        False = fall through to normal dispatch."""
        def decorator(func: Callable) -> Callable:
            self._default_envelope_handler = func
            return func
        return decorator

    def producer(self, func: Callable) -> Callable:
        """Decorator: register *func* as a per-connection background task
        (used by the agent for watchers, deployment streams, etc.)."""
        self._producers.append(func)
        return func

    # ---- composition ----------------------------------------------------

    def include(self, other: "Router", *services: object) -> None:
        """Merge *other*'s handlers/default/producers into ``self`` and
        register *services* as type-keyed dispatch context entries.

        Mirrors the ``include_router`` pattern of FastAPI / the existing
        connection classes."""
        for service in services:
            self._context[type(service)] = service
        self._handlers.update(other._handlers)
        if other._default_envelope_handler is not None:
            self._default_envelope_handler = other._default_envelope_handler
        self._producers.extend(other._producers)
        # Carry over any services the included router itself collected.
        self._context.update(other._context)

    def add_service(self, service: object) -> None:
        """Make *service* available to handlers via its concrete type."""
        self._context[type(service)] = service

    # ---- inspection -----------------------------------------------------

    @property
    def producers(self) -> list[Callable]:
        return list(self._producers)

    def get(self, msg_type: str) -> Callable | None:
        """Return the specific handler for *msg_type*, or ``None``."""
        return self._handlers.get(msg_type)

    def get_default_envelope_handler(self) -> Callable | None:
        """Return the registered `register_default_envelope()` handler, or ``None``."""
        return self._default_envelope_handler

    def has_handler(self, msg_type: str) -> bool:
        """Whether a specific (non-default) handler is registered for *msg_type*."""
        return msg_type in self._handlers

    # ---- dispatch -------------------------------------------------------

    async def dispatch(
        self,
        msg_type: str,
        data: dict,
        extra_context: dict | None = None,
    ) -> Any:
        """Resolve and invoke the handler for *msg_type*.

        Returns whatever the handler returns:

        - regular handlers: their return value (possibly ``None``);
        - async generators: the generator object (caller iterates);
        - missing handler / required deps unavailable: ``None``.

        ``ValidationError`` from Pydantic materialization propagates so the
        caller can encode it according to its envelope conventions."""
        handler = self._handlers.get(msg_type)
        if handler is None:
            return None
        context = {**self._context, **(extra_context or {})}
        if missing := missing_required_deps(handler, context):
            logger.info("router: skipping %s — required deps None: %s", msg_type, missing)
            return None
        kwargs = resolve_deps(handler, data, context)
        result = handler(**kwargs)
        if inspect.isasyncgen(result):
            return result
        if asyncio.iscoroutine(result):
            return await result
        return result

    def dispatch_task(
        self,
        fn: Callable,
        extra_context: dict | None = None,
    ) -> "asyncio.Task":
        """Resolve deps for *fn* and schedule it as an asyncio task.

        Exceptions (other than CancelledError) are logged and suppressed so
        one failing producer doesn't tear down others."""
        context = {**self._context, **(extra_context or {})}
        kwargs = resolve_deps(fn, {}, context)

        async def _run() -> None:
            try:
                await fn(**kwargs)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Task %s failed", fn.__name__)

        return asyncio.create_task(_run())


__all__ = [
    "Router",
    "missing_required_deps",
    "resolve_deps",
]
