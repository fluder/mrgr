import inspect
import re
import typing
from typing import Any, Optional

from api_interface.schemas.rpc import RpcCallSchema

from common import brief_args
from common.router import Router

from agent.app.session import Session
from agent.shared.exposure import UI, exposed
from agent.infra.transport.browser_session import BrowserSession

from agent.log import rpc as logger
from common.tracing import traced

router = Router()


def _inject_session(func: Any, args: list, kwargs: dict, inject_session: Any) -> tuple[list, dict]:
    """Inject *inject_session* into any Session-annotated parameter of *func*.

    The generated frontend client sends these params too (always null), so we
    drop any caller-supplied value -- positional or keyword -- before injecting,
    otherwise the param gets two values and the call raises TypeError.
    """
    if inject_session is None:
        return args, kwargs
    try:
        hints = typing.get_type_hints(func, localns={"Session": Session})
        sig = inspect.signature(func)
        # Bind the call, then overwrite each Session param by name -- dropping
        # whatever the caller passed. .args/.kwargs rebuilds a correct call
        # regardless of where the param sits, so no positional-shift pitfalls.
        bound = sig.bind_partial(*args, **kwargs)
        for name in sig.parameters:
            if hints.get(name) is Session:
                bound.arguments[name] = inject_session
        return list(bound.args), dict(bound.kwargs)
    except Exception:
        return args, kwargs


def _keyed_item(items: list, key: str) -> Any:
    """The item of a list whose key field (its model's `__rpc_key__`) equals key."""
    for item in items:
        field = getattr(type(item), "__rpc_key__", "")
        if field and str(getattr(item, field, "")) == key:
            return item
    raise ValueError(f"no item {key!r} in the list (it is gone)")


async def _resolve_chain(root: Any, chain: list, *, channel: str, inject_session: Optional[Any] = None) -> Any:
    """Walk `root.chain[0].method(...)`, then `.chain[1].method(...)` on whatever
    that returned, and so on -- each step's result feeds the next step's call.

    A step whose name resolves to a non-callable attribute is treated as plain
    navigation (e.g. `project` on `Session`) instead of a call -- this is what
    lets a chain reach into a nested entity (`project` field) before invoking a
    method on it (`create_agent_session`).

    A step is treated as a list item instead of an attribute name when the
    current result is a list -- this mirrors the frontend's generated `*Store`
    classes, whose `_chainPath` for a list item is `[...parentChainPath, field,
    String(index)]` (see `*.generated.ts`'s constructor and app_store/rpc/entity.ts),
    so a chain built from one of those paths resolves straight through. Items of a
    model that names a key field (`__rpc_key__`) are addressed by it instead,
    `"@<key>"`: the path stays valid while the list changes around the item (an index
    sent before a refresh would name whatever is at that position by the time it
    arrives).

    `channel` (agent.shared.exposure.UI / CLI): a call step needs the method to be exposed to it
    (@ui_exposed / @cli_exposed); navigation needs no mark. Keyword arguments named with "_" are
    refused: such parameters are for the server's own calls (keep them keyword-only, so no
    positional argument reaches them either)."""
    result = root
    for step in chain:
        if step.method.startswith("_"):
            raise ValueError(f"cannot access private member {step.method!r}")
        if isinstance(result, list) and step.method.startswith("@"):
            result = _keyed_item(result, step.method[1:])
            continue
        if isinstance(result, list):
            if not step.method.isdigit():
                raise ValueError(f"list index must be a non-negative integer, got {step.method!r}")
            index = int(step.method)
            if index >= len(result):
                raise ValueError(f"list index {index} out of range (length {len(result)})")
            result = result[index]
            continue
        if isinstance(result, dict):
            if step.method not in result:
                raise ValueError(f"dict has no key {step.method!r}")
            result = result[step.method]
            continue
        attr = getattr(result, step.method, None)
        if attr is None:
            raise ValueError(f"{type(result).__name__!r} has no attribute {step.method!r}")
        if not callable(attr):
            result = attr
            continue
        if not exposed(attr, channel):
            raise PermissionError(f"{type(result).__name__}.{step.method} is not exposed to the {channel}")
        # Parameters named with "_" are the server's own (e.g. an action's _recover): never a caller's.
        private = [k for k in step.kwargs if k.startswith("_")]
        if private:
            raise PermissionError(f"{type(result).__name__}.{step.method}: cannot pass private argument(s) "
                                  f"{', '.join(map(repr, private))}")
        # Arguments in brief (common.brief_args): file contents and secrets never reach the log.
        brief = brief_args([*((str(i), a) for i, a in enumerate(step.args)), *step.kwargs.items()])
        if step.method != "prolong_small_stream":  # every 4 s per card
            logger.debug("%s.%s(%s)", type(result).__name__, step.method,
                         "typed text" if step.method == "send_keys" else  # may be a password
                         ", ".join(repr(v) if k.isdigit() else f"{k}={v!r}" for k, v in brief.items()))
        args, kwargs = _inject_session(attr, step.args, step.kwargs, inject_session)
        result = attr(*args, **kwargs)
        if inspect.isawaitable(result):
            result = await result
    return result


_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def _chain_name(req: RpcCallSchema, browser_session: BrowserSession) -> str:
    """'rpc container.workspace.diff'; list indexes and uuids (session ids) as N so the names group
    ('agent_sessions.N.update_settings', 'container.sandbox.sessions.N.watch_files')."""
    return "rpc " + ".".join("N" if step.method.isdigit() or _UUID.fullmatch(step.method) else step.method for step in req.chain)


@router.register("rpc_call")
@traced(name=_chain_name, kind="rpc", attrs=lambda req, browser_session: {"rpc.chain": ".".join(step.method for step in req.chain)})
async def handle_rpc_call(req: RpcCallSchema, browser_session: BrowserSession) -> Any:
    result = await _resolve_chain(browser_session.session, req.chain, channel=UI, inject_session=browser_session.session)
    if req.chain[-1].method != "prolong_small_stream":
        logger.info("rpc_call chain=%s -> %s", [step.method for step in req.chain], type(result).__name__)
    return result
