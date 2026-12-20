"""Which methods the outside may call: the UI (frontend RPC) and the `mrgr` CLI (agents).

Exposure is opt-in. A method is callable over a channel only when it carries that channel's
mark; every other method, public or not, is internal (the app's own layers call it):

    @ui_exposed                 the frontend may call it (codegen generates it into the stores)
    @cli_exposed                the `mrgr` CLI may call it (agents, jailed or not)
    @ui_exposed @cli_exposed    both

Marks go on methods only, one by one: a class can't be marked as a whole (TypeError), so
every exposed method is visible where it is defined.

Wrappers keep the mark when they use functools.wraps (it copies the function's __dict__);
bound methods read it from their function. agent.api.handlers.rpc._resolve_chain checks it on
every call step; navigation through fields, list items and dict keys needs no mark.
"""
from __future__ import annotations

from typing import Any, Callable, TypeVar

UI, CLI = "ui", "cli"
_ATTR = "__exposed__"

T = TypeVar("T", bound=Callable[..., Any])


def _mark(target: Any, channel: str) -> Any:
    if isinstance(target, type):
        raise TypeError(f"mark the methods of {target.__name__} one by one, not the whole class")
    func = target.__func__ if isinstance(target, (staticmethod, classmethod)) else target
    setattr(func, _ATTR, frozenset(getattr(func, _ATTR, ())) | {channel})
    return target


def ui_exposed(target: T) -> T:
    """The frontend may call it."""
    return _mark(target, UI)


def cli_exposed(target: T) -> T:
    """The `mrgr` CLI may call it."""
    return _mark(target, CLI)


def channels(attr: Any) -> frozenset[str]:
    """The channels `attr` (a function or a bound method) is exposed to."""
    return getattr(attr, _ATTR, frozenset())


def exposed(attr: Any, channel: str) -> bool:
    return channel in channels(attr)
