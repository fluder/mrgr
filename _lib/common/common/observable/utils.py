from typing import Any, Union, get_args, get_origin

import jsonpatch
from pydantic import BaseModel

from ._tracked_dict import _json_pointer_escape

_NO_ORIGINAL = object()

ENTITY_TAG_KEY = "_entity_class_name"
"""Injected into every @observable model's dump so the frontend knows which
Store class to wrap a plain JSON object into (see @/app_store/rpc/entity.ts)."""


def _type_matches(node: Any, data: dict) -> bool:
    """True if data carries no type tag, or its tag matches node's class name."""
    tag = data.get(ENTITY_TAG_KEY)
    return tag is None or tag == type(node).__name__


def _container_kind(annotation: Any) -> type | None:
    """Resolve list/dict through Optional[...]/X | None to the bare container type."""
    origin = get_origin(annotation)
    if origin is Union:
        for arg in get_args(annotation):
            kind = _container_kind(arg)
            if kind is not None:
                return kind
        return None
    if origin in (list, dict):
        return origin
    if annotation in (list, dict):
        return annotation
    return None


def _entity_class(annotation: Any) -> type | None:
    """Resolve annotation to an Observable subclass (through Optional), or None."""
    from . import Observable  # lazy: avoids circular dep at load time
    origin = get_origin(annotation)
    if origin is Union:
        for arg in get_args(annotation):
            found = _entity_class(arg)
            if found is not None:
                return found
        return None
    if isinstance(annotation, type) and issubclass(annotation, Observable):
        return annotation
    return None


def _container_item_annotation(annotation: Any) -> Any | None:
    """The inner item type of list[X] / dict[K, X] (through Optional), or None."""
    origin = get_origin(annotation)
    if origin is Union:
        for arg in get_args(annotation):
            found = _container_item_annotation(arg)
            if found is not None:
                return found
        return None
    args = get_args(annotation)
    if origin is list and args:
        return args[0]
    if origin is dict and len(args) == 2:
        return args[1]
    return None


def _entity_container_item_class(annotation: Any) -> type | None:
    """If annotation is list[X]/dict[K,X] and X is an Observable subclass, return X."""
    from . import Observable  # lazy: avoids circular dep at load time
    item = _container_item_annotation(annotation)
    if isinstance(item, type) and issubclass(item, Observable):
        return item
    return None


def _contains_any(annotation: Any) -> bool:
    """True if annotation is or contains bare Any -- caller-defined opaque data.
    Stops at BaseModel boundaries (nested model's opaque fields are its own concern)."""
    if annotation is Any:
        return True
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin is Union:
        return any(_contains_any(a) for a in args if a is not type(None))
    if origin in (list, dict, set, frozenset):
        return not args or any(_contains_any(a) for a in args)
    if annotation in (list, dict, set, frozenset):
        return True
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return False
    return False


def _strip_entity_tag(value: Any) -> Any:
    """Recursively strip ENTITY_TAG_KEY from already-dumped JSON data.
    Applied only to opaque fields so caller-defined data can't spoof the
    discriminator the frontend uses (see @/app_store/rpc/entity.ts)."""
    if isinstance(value, dict):
        return {k: _strip_entity_tag(v) for k, v in value.items() if k != ENTITY_TAG_KEY}
    if isinstance(value, list):
        return [_strip_entity_tag(v) for v in value]
    return value


def _structural_container_ops(original: Any, current: Any) -> list[dict[str, Any]]:
    """Whole-field diff for a list/dict of Observable items by identity.
    Same-identity items dump to identical JSON on both sides (no op); only
    genuinely added/removed items produce ops. Sidesteps snapshot-aliasing:
    shallow list()/dict() copies keep the same live object, so its dump is
    always "current" on both sides."""
    if isinstance(original, dict):
        original_dump = {k: v.model_dump(mode="json") for k, v in original.items()}
        current_dump = {k: v.model_dump(mode="json") for k, v in current.items()}
    else:
        original_dump = [v.model_dump(mode="json") for v in original]
        current_dump = [v.model_dump(mode="json") for v in current]
    return jsonpatch.make_patch(original_dump, current_dump).patch


def _prefix_patch(ops: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
    result = []
    for op in ops:
        new_op = {**op, "path": f"{prefix}{op['path']}"}
        if "from" in op:  # "move"/"copy" ops carry a second path needing the same prefix
            new_op["from"] = f"{prefix}{op['from']}"
        result.append(new_op)
    return result


def _segment(node: "Any", parent: "Any", field: str) -> str | None:
    """JSON Pointer segment for the edge parent.field → node. None if the link is stale."""
    container = getattr(parent, field, None)
    if isinstance(container, (list, tuple)):
        index = next((i for i, x in enumerate(container) if x is node), None)
        return None if index is None else f"/{_json_pointer_escape(field)}/{index}"
    if isinstance(container, dict):
        key = next((k for k, v in container.items() if v is node), None)
        return None if key is None else f"/{_json_pointer_escape(field)}/{_json_pointer_escape(str(key))}"
    return f"/{_json_pointer_escape(field)}" if container is node else None


def _advance_subsumed(subsumed: bool, node: "Any", parent: "Any", field: str) -> bool:
    """True if entity's own ops are already covered by an ancestor's whole-field diff."""
    if subsumed or field not in parent._self_changed_fields:
        return subsumed
    if field in type(parent).__entity_container_fields__:
        original = parent._original.get(field, _NO_ORIGINAL)
        if original is _NO_ORIGINAL:
            return True
        if isinstance(original, dict):
            return not any(v is node for v in original.values())
        return not any(x is node for x in original)
    return True


def _paths_from(root: "Any", entity: "Any", *, all_paths: bool = False) -> list[tuple[list[str], bool]]:
    """Paths from entity upward to root, each with its subsumed flag.

    all_paths=False (default): stop after the first path found — cheap
    reachability check; empty list means entity isn't reachable from root.
    all_paths=True: return every distinct path — required for diamond DAGs
    where the same entity appears at multiple locations under root.
    """
    if root is entity:
        return [([], False)]
    results = []
    stack = [(entity, [], False)]
    visited = {id(entity)} if not all_paths else None
    while stack:
        node, segs, subsumed = stack.pop()
        for parent_ref, field in node._parent_links:
            parent = parent_ref()
            if parent is None:
                continue
            seg = _segment(node, parent, field)
            if seg is None:
                continue
            new_segs = segs + [seg]
            new_subsumed = _advance_subsumed(subsumed, node, parent, field)
            if parent is root:
                results.append((list(reversed(new_segs)), new_subsumed))
                if not all_paths:
                    return results
            elif visited is None or id(parent) not in visited:
                if visited is not None:
                    visited.add(id(parent))
                stack.append((parent, new_segs, new_subsumed))
    return results


def _walk_parents(start: "Any"):
    """DFS upward through parent links. Yields (node, live_parents) for each node once."""
    visited: set = set()
    stack = [start]
    while stack:
        node = stack.pop()
        if id(node) in visited:
            continue
        visited.add(id(node))
        parents = [p for ref, _ in node._parent_links if (p := ref()) is not None]
        for parent in parents:
            stack.append(parent)
        yield node, parents


def _publish_op(entity: "Any", op: dict[str, Any]) -> None:
    """Deliver op to every stream_changes() subscriber on every ancestor path.

    No visited-set deduplication: diamond DAGs (entity at two locations under
    the same subscriber root) emit one correctly-prefixed op per path.
    """
    stack = [(entity, "")]  # (node, path_from_node_down_to_entity)
    while stack:
        node, path = stack.pop()
        if node._stream_subscribers:
            for queue, ref in list(node._stream_subscribers.items()):
                if ref() is None:
                    node._stream_subscribers.pop(queue, None)
                    continue
                queue.put_nowait(_prefix_patch([op], path)[0])
        for parent_ref, field in node._parent_links:
            parent = parent_ref()
            if parent is None:
                continue
            seg = _segment(node, parent, field)
            if seg is not None:
                stack.append((parent, seg + path))
