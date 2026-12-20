import asyncio
import weakref
from collections.abc import AsyncIterator
from typing import Any

from pydantic import BaseModel, ConfigDict, PrivateAttr, TypeAdapter, model_serializer
from pydantic.errors import PydanticUserError


def _type_adapter(annotation: Any) -> "TypeAdapter[Any]":
    try:
        return TypeAdapter(annotation, config=ConfigDict(arbitrary_types_allowed=True))
    except PydanticUserError:
        # BaseModel/dataclass/TypedDict already carry their own config
        return TypeAdapter(annotation)

import jsonpatch
from ._tracked_list import _TrackedList
from ._tracked_dict import _TrackedDict, _json_pointer_escape
from .utils import (
    _NO_ORIGINAL,
    ENTITY_TAG_KEY,
    _container_kind,
    _entity_class,
    _container_item_annotation,
    _entity_container_item_class,
    _contains_any,
    _strip_entity_tag,
    _structural_container_ops,
    _prefix_patch,
    _paths_from,
    _publish_op,
    _type_matches,
    _walk_parents,
)


def _wrap(raw: Any, owner: "Observable", field: str) -> Any:
    """Ensure raw is a _TrackedList/_TrackedDict bound to owner/field."""
    if isinstance(raw, (_TrackedList, _TrackedDict)):
        if raw._owner_ref() is owner and raw._field == field:
            return raw
        raw = list(raw) if isinstance(raw, _TrackedList) else dict(raw)
    if isinstance(raw, list):
        return _TrackedList(raw, owner=owner, field=field)
    if isinstance(raw, dict):
        return _TrackedDict(raw, owner=owner, field=field)
    return raw


class Observable(BaseModel):
    """Base class for change-tracked Pydantic models.

    Tracks directly-reassigned fields and their pre-change values, plus
    in-place mutations on list/dict fields. model_json_patch() turns all of
    that into RFC 6902 ops. O(changed entities × tree depth), not O(tree size):
    dirty entities self-register via a shared root registry instead of being
    found by a full tree scan.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    _data: Any = PrivateAttr(default_factory=lambda: None)
    _parent_links: Any = PrivateAttr(default_factory=list)  # list[(weakref, field_name)]
    _dirty_registry: Any = PrivateAttr(default=None)
    _self_changed_fields: Any = PrivateAttr(default_factory=set)
    _original: Any = PrivateAttr(default_factory=dict)
    _stream_subscribers: Any = PrivateAttr(default=None)
    _tasks: Any = PrivateAttr(default_factory=set)

    @classmethod
    def __pydantic_init_subclass__(cls, **kw):
        super().__pydantic_init_subclass__(**kw)
        adapters = {}
        item_adapters = {}
        container_fields = set()
        entity_container_fields = set()
        entity_fields = set()
        opaque_fields = set()
        opaque_item_fields = set()
        for name, info in cls.model_fields.items():
            if _container_kind(info.annotation) is not None:
                container_fields.add(name)
                if _entity_container_item_class(info.annotation) is not None:
                    entity_container_fields.add(name)
                item_annotation = _container_item_annotation(info.annotation)
                if item_annotation is not None:
                    item_adapters[name] = _type_adapter(item_annotation)
                    if _contains_any(item_annotation):
                        opaque_item_fields.add(name)
            elif _entity_class(info.annotation) is not None:
                entity_fields.add(name)
            adapters[name] = _type_adapter(info.annotation)
            if _contains_any(info.annotation):
                opaque_fields.add(name)
        cls.__json_patch_adapters__ = adapters
        cls.__json_patch_item_adapters__ = item_adapters
        cls.__container_fields__ = container_fields
        cls.__entity_container_fields__ = entity_container_fields
        cls.__entity_fields__ = entity_fields
        cls.__opaque_fields__ = opaque_fields
        cls.__opaque_item_fields__ = opaque_item_fields

    def model_post_init(self, __context: Any) -> None:
        cls = type(self)
        for name in cls.__container_fields__:
            self.__dict__[name] = _wrap(self.__dict__.get(name), self, name)
        for name in cls.model_fields:
            raw = self.__dict__.get(name)
            if isinstance(raw, Observable):
                raw._bind_parent(self, name)

    def model_set_changed(self, field: str, *, original: Any = _NO_ORIGINAL) -> None:
        """Mark field as changed. Idempotent: only the first call per reset window
        records original -- later calls re-confirm dirtiness without clobbering it."""
        if field not in self.__class__.model_fields:
            raise AttributeError(f"Field {field!r} not available in this model")
        if field not in self._self_changed_fields:
            self._self_changed_fields.add(field)
            self._original[field] = self.__dict__.get(field) if original is _NO_ORIGINAL else original
        self._register_dirty()

    def model_reset_changed(self) -> None:
        self._self_changed_fields = set()
        self._original = {}

    def model_json_patch(self) -> list[dict[str, Any]]:
        """RFC 6902 ops for every change in this entity's subtree since the last
        model_reset_changed_recursive(). Call that after consuming the patch."""
        ops: list[dict[str, Any]] = []
        registry = self._dirty_registry
        if not registry:
            return ops
        for ref in list(registry.values()):
            entity = ref()
            if entity is None:
                continue
            for segments, subsumed in _paths_from(self, entity, all_paths=True):
                if subsumed:
                    continue
                ops.extend(_prefix_patch(entity._own_field_patch_ops(), "".join(segments)))
        return ops

    async def model_reconcile(self, data: dict[str, Any]) -> None:
        """Walk the observable tree calling reconcile() on each node.

        Mirrors change-tracking field classification:
        - __entity_fields__:           recurse into single Observable children
        - __entity_container_fields__: recurse per item (by index / by key)
        - runtime fallback:            handles fields typed as non-Observable interfaces
                                       whose live values ARE Observable at runtime
                                       (e.g. Session.container: IProjectContainer)
        """
        if not isinstance(data, dict):
            return
        await self.reconcile(data)
        cls = type(self)
        for field in cls.__entity_fields__:
            field_data = data.get(field)
            if not isinstance(field_data, dict):
                continue
            child = self.__dict__.get(field)
            if isinstance(child, Observable) and _type_matches(child, field_data):
                await child.model_reconcile(field_data)
        for field in cls.__entity_container_fields__:
            field_data = data.get(field)
            if field_data is None:
                continue
            container = self.__dict__.get(field)
            if isinstance(container, list) and isinstance(field_data, list):
                for i, item in enumerate(container):
                    if i < len(field_data) and isinstance(item, Observable) and _type_matches(item, field_data[i]):
                        await item.model_reconcile(field_data[i])
            elif isinstance(container, dict) and isinstance(field_data, dict):
                for key, item in container.items():
                    item_data = field_data.get(key) if isinstance(key, str) else field_data.get(str(key))
                    if isinstance(item_data, dict) and isinstance(item, Observable) and _type_matches(item, item_data):
                        await item.model_reconcile(item_data)
        for field in cls.model_fields:
            if field in cls.__entity_fields__ or field in cls.__entity_container_fields__:
                continue
            field_data = data.get(field)
            if not isinstance(field_data, dict):
                continue
            value = self.__dict__.get(field)
            if isinstance(value, Observable) and _type_matches(value, field_data):
                await value.model_reconcile(field_data)

    def model_reset_changed_recursive(self) -> None:
        """Clear tracking state for every entity model_json_patch() just reported on.
        Cheap: uses the same dirty registry, not a full tree walk."""
        registry = self._dirty_registry
        if not registry:
            return
        for key, ref in list(registry.items()):
            entity = ref()
            if entity is None:
                del registry[key]
                continue
            if _paths_from(self, entity):
                # Clear regardless of subsumption -- subsumed entities would otherwise
                # leak in the registry and never resolve on future calls.
                entity.model_reset_changed()
                del registry[key]

    def __setattr__(self, name, value):
        is_field = name not in self.__private_attributes__ and name in self.__class__.model_fields
        old_value = self.__dict__.get(name) if is_field else None
        if is_field and name not in self._self_changed_fields:
            self._original[name] = old_value
            self._self_changed_fields.add(name)
        super().__setattr__(name, value)
        if is_field:
            self._register_dirty()
            self._publish_reassignment(name, old_value, value)
            if name in type(self).__entity_fields__:
                # Entity replaced: old entity leaves this parent, new one joins.
                if isinstance(old_value, Observable) and old_value is not value:
                    old_value._remove_parent(self, name)
                if isinstance(value, Observable):
                    value._bind_parent(self, name)
            elif name in type(self).__entity_container_fields__:
                # Container replaced: remove parent link from items that didn't
                # survive into the new container (identity, not equality).
                # Binding of surviving/new items is handled by _TrackedList/Dict init below.
                if isinstance(old_value, (list, tuple)):
                    new_ids = {id(v) for v in value} if isinstance(value, (list, tuple)) else set()
                    for item in old_value:
                        if isinstance(item, Observable) and id(item) not in new_ids:
                            item._remove_parent(self, name)
                elif isinstance(old_value, dict):
                    new_ids = {id(v) for v in value.values()} if isinstance(value, dict) else set()
                    for item in old_value.values():
                        if isinstance(item, Observable) and id(item) not in new_ids:
                            item._remove_parent(self, name)
            elif isinstance(old_value, Observable) or isinstance(value, Observable):
                # Runtime fallback: interface-typed fields (e.g. Optional[IProjectContainer])
                # whose live value IS Observable — bind/unbind parent links so change
                # events propagate to the stream even though the annotation isn't Observable.
                if isinstance(old_value, Observable) and old_value is not value:
                    old_value._remove_parent(self, name)
                if isinstance(value, Observable):
                    value._bind_parent(self, name)
            if name in type(self).__container_fields__:
                self.__dict__[name] = _wrap(self.__dict__.get(name), self, name)

    def create_task(self, coro, *, name: str | None = None) -> asyncio.Task:
        """Start an owned background task (cancelled with the entity)."""
        task = asyncio.create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def cancel_tasks(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def is_valid(self) -> bool:
        return True

    async def stream_changes(self, fields: list[str] | None = None) -> AsyncIterator[list[dict[str, Any]]]:
        """Async-yield batches of RFC 6902 ops for every change in this entity's
        subtree, live. Each batch groups ops enqueued by the same synchronous
        mutation. Apply batches atomically so no intermediate state is visible.

        Pass fields to receive only batches containing at least one op whose
        path starts with one of those field names.
        """
        queue: asyncio.Queue = asyncio.Queue()
        if self._stream_subscribers is None:
            self._stream_subscribers = {}
        self._stream_subscribers[queue] = weakref.ref(self)
        prefixes = (
            tuple(f"/{_json_pointer_escape(f)}" for f in fields)
            if fields is not None else None
        )
        try:
            while True:
                op = await queue.get()
                batch = [op]
                while not queue.empty():
                    batch.append(queue.get_nowait())
                if prefixes is not None:
                    batch = [o for o in batch if o["path"].startswith(prefixes)]
                if batch:
                    yield batch
        finally:
            if self._stream_subscribers is not None:
                self._stream_subscribers.pop(queue, None)

    def drain_stream_ops(self) -> list[dict[str, Any]]:
        """Non-blocking: return and remove every op in every live stream_changes()
        subscriber's queue. Mutations enqueue via put_nowait() synchronously, so
        calling this immediately after a mutation captures every op it caused.

        Used by BrowserSession.flush_pending_changes() to guarantee state patches
        are delivered before the RPC response that caused them."""
        subscribers = self._stream_subscribers
        if not subscribers:
            return []
        drained: list[dict[str, Any]] = []
        for queue in list(subscribers.keys()):
            while True:
                try:
                    drained.append(queue.get_nowait())
                except asyncio.QueueEmpty:
                    break
        return drained

    async def reconcile(self, data: dict[str, Any]) -> None:
        """Override to restore this node's state from its payload slice. No-op by default."""
        pass

    def _roots(self) -> list:
        return [node for node, parents in _walk_parents(self) if not parents]

    def _bind_parent(self, owner: "Observable", field: str) -> None:
        for ref, f in self._parent_links:
            if ref() is owner and f == field:
                return
        self._parent_links.append((weakref.ref(owner), field))

    def _remove_parent(self, owner: "Observable", field: str) -> None:
        self._parent_links = [
            (ref, f) for ref, f in self._parent_links
            if not (ref() is owner and f == field)
        ]
        if not any(ref() is not None for ref, _ in self._parent_links):
            try:
                asyncio.get_running_loop().create_task(self._on_detached())
            except RuntimeError:
                pass

    async def _on_detached(self) -> None:
        await self.cancel_tasks()
        cls = type(self)
        for field in cls.__entity_container_fields__:
            container = self.__dict__.get(field)
            if isinstance(container, list):
                for item in list(container):
                    if isinstance(item, Observable):
                        await self._propagate_detach(item, field)
            elif isinstance(container, dict):
                for item in list(container.values()):
                    if isinstance(item, Observable):
                        await self._propagate_detach(item, field)
        # Covers both entity_fields and interface-typed fields holding Observable at runtime
        for field in cls.model_fields:
            if field in cls.__entity_container_fields__:
                continue
            child = self.__dict__.get(field)
            if isinstance(child, Observable):
                await self._propagate_detach(child, field)

    async def _propagate_detach(self, child: "Observable", field: str) -> None:
        child._parent_links = [
            (ref, f) for ref, f in child._parent_links
            if not (ref() is self and f == field)
        ]
        if not any(ref() is not None for ref, _ in child._parent_links):
            await child._on_detached()

    def _register_dirty(self) -> None:
        for root in self._roots():
            if root._dirty_registry is None:
                root._dirty_registry = {}
            root._dirty_registry[id(self)] = weakref.ref(self)

    def _has_stream_subscribers_upward(self) -> bool:
        return any(node._stream_subscribers for node, _ in _walk_parents(self))

    @model_serializer(mode="wrap")
    def _serialize_with_tag(self, handler) -> dict[str, Any]:
        """Stamp every dump with the class name so the frontend can wrap it in
        the right Store (see @/app_store/rpc/entity.ts). Runs for nested entities
        too -- pydantic invokes each submodel's own serializer while dumping its parent."""
        data = handler(self)
        for field in type(self).__opaque_fields__:
            if field in data:
                data[field] = _strip_entity_tag(data[field])
        data[ENTITY_TAG_KEY] = type(self).__name__
        return data

    def _dump_field(self, field: str, value: Any) -> Any:
        """dump_python(mode="json") for a whole field, with entity-tag stripping
        for opaque fields so caller data can't spoof ENTITY_TAG_KEY."""
        dumped = type(self).__json_patch_adapters__[field].dump_python(value, mode="json")
        if field in type(self).__opaque_fields__:
            dumped = _strip_entity_tag(dumped)
        return dumped

    def _dump_item(self, field: str, value: Any) -> Any:
        """Same as _dump_field but for a single item of a list/dict field."""
        item_adapter = type(self).__json_patch_item_adapters__.get(field)
        dumped = item_adapter.dump_python(value, mode="json") if item_adapter is not None else value
        if field in type(self).__opaque_item_fields__:
            dumped = _strip_entity_tag(dumped)
        return dumped

    def _publish_reassignment(self, field: str, old_value: Any, new_value: Any) -> None:
        if not self._has_stream_subscribers_upward():
            return
        if field in type(self).__entity_container_fields__ and isinstance(old_value, (list, dict)) and isinstance(new_value, (list, dict)):
            field_ops = _structural_container_ops(old_value, new_value)
        elif field in type(self).__entity_fields__:
            # A direct entity swap (e.g. Session.container flipping classes) can't
            # be diffed structurally -- field names may be shared but semantically
            # incompatible. Always replace the whole value.
            field_ops = [{"op": "replace", "path": "", "value": self._dump_field(field, new_value)}]
        else:
            field_ops = jsonpatch.make_patch(
                self._dump_field(field, old_value),
                self._dump_field(field, new_value),
            ).patch
        for op in _prefix_patch(field_ops, f"/{_json_pointer_escape(field)}"):
            _publish_op(self, op)

    def _publish_field_op(self, field: str, entry: dict[str, Any]) -> None:
        """Publish one container mutation op to stream subscribers."""
        if not self._has_stream_subscribers_upward():
            return
        op = {"op": entry["op"], "path": f"/{_json_pointer_escape(field)}{entry['path']}"}
        if "_raw" in entry:
            op["value"] = self._dump_item(field, entry["_raw"])
        _publish_op(self, op)

    def _publish_field_diff(self, field: str, before: Any, after: Any) -> None:
        """For unloggable container ops (sort/reverse/clear/slice) -- compute and
        publish ops immediately via a plain before/after diff."""
        if not self._has_stream_subscribers_upward():
            return
        if field in type(self).__entity_container_fields__:
            field_ops = _structural_container_ops(before, after)
        else:
            field_ops = jsonpatch.make_patch(
                self._dump_field(field, before),
                self._dump_field(field, after),
            ).patch
        for op in _prefix_patch(field_ops, f"/{_json_pointer_escape(field)}"):
            _publish_op(self, op)

    def _own_field_patch_ops(self) -> list[dict[str, Any]]:
        """RFC 6902 ops for this instance's own directly-changed fields (no recursion)."""
        ops: list[dict[str, Any]] = []
        entity_container_fields = self.__class__.__entity_container_fields__
        for field in self._self_changed_fields:
            original = self._original.get(field, _NO_ORIGINAL)
            if original is _NO_ORIGINAL:
                continue
            current = getattr(self, field)
            if field in entity_container_fields:
                field_ops = _structural_container_ops(original, current)
            elif field in self.__class__.__entity_fields__:
                field_ops = [{"op": "replace", "path": "", "value": self._dump_field(field, current)}]
            else:
                field_ops = jsonpatch.make_patch(
                    self._dump_field(field, original),
                    self._dump_field(field, current),
                ).patch
            ops.extend(_prefix_patch(field_ops, f"/{_json_pointer_escape(field)}"))
        return ops


class ObservableRoot(Observable):
    """Root-level Observable whose lifecycle is managed explicitly.

    Tasks are NOT auto-cancelled when parent links are removed — the caller
    must call cancel_tasks() when done with this object.
    """

    async def _on_detached(self) -> None:
        pass


_ObservableMixin = Observable  # backward-compat alias


def is_observable(cls: type) -> bool:
    """True if cls is an Observable subclass.
    Used by frontend store codegen to distinguish entities from plain nested models."""
    return isinstance(cls, type) and issubclass(cls, Observable)
