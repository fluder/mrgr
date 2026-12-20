import weakref


class _TrackedList(list):
    def __init__(self, *args, owner, field, **kw):
        super().__init__(*args, **kw)
        self._owner_ref = weakref.ref(owner)
        self._field = field
        from . import Observable  # lazy: avoids circular dep at module load time
        self._observable_cls = Observable if isinstance(owner, Observable) else None
        if self._observable_cls is not None:
            for item in self:
                if isinstance(item, self._observable_cls):
                    item._bind_parent(owner, field)

    def append(self, item):
        self._flag()
        super().append(item)
        self._bind(item)
        self._log({"op": "add", "path": "/-", "_raw": item})

    def extend(self, items):
        items = list(items)
        self._flag()
        super().extend(items)
        self._bind(*items)
        for item in items:
            self._log({"op": "add", "path": "/-", "_raw": item})

    def insert(self, index, item):
        self._flag()
        super().insert(index, item)
        self._bind(item)
        self._log({"op": "add", "path": f"/{index}", "_raw": item})

    def remove(self, item):
        self._flag()
        # list.index() matches by == (pydantic models compare by field value),
        # so with duplicate-content entities this could resolve to the wrong
        # position -- rare enough in practice not to special-case.
        index = self.index(item)
        super().remove(item)
        self._unbind(item)
        self._log({"op": "remove", "path": f"/{index}"})

    def pop(self, *args):
        self._flag()
        index = args[0] if args else -1
        index = index if index >= 0 else len(self) + index
        item = self[index]
        result = super().pop(*args)
        self._unbind(item)
        self._log({"op": "remove", "path": f"/{index}"})
        return result

    def clear(self):
        self._flag()
        before = list(self)
        super().clear()
        self._unbind(*before)
        self._invalidate(before)

    def sort(self, *args, **kw):
        self._flag()
        before = list(self)
        super().sort(*args, **kw)
        self._invalidate(before)  # reordering isn't representable as a short op list

    def reverse(self):
        self._flag()
        before = list(self)
        super().reverse()
        self._invalidate(before)

    def __setitem__(self, key, value):
        self._flag()
        if isinstance(key, slice):
            before = list(self)
            removed = list(self[key])
            super().__setitem__(key, value)
            self._bind(*self[key])
            self._unbind(*removed)
            self._invalidate(before)
        else:
            old_item = self[key]
            super().__setitem__(key, value)
            self._bind(value)
            self._unbind(old_item)
            index = key if key >= 0 else len(self) + key
            self._log({"op": "replace", "path": f"/{index}", "_raw": value})

    def __delitem__(self, key):
        self._flag()
        if isinstance(key, slice):
            before = list(self)
            removed = list(self[key])
            super().__delitem__(key)
            self._unbind(*removed)
            self._invalidate(before)
        else:
            index = key if key >= 0 else len(self) + key
            item = self[key]
            super().__delitem__(key)
            self._unbind(item)
            self._log({"op": "remove", "path": f"/{index}"})

    def __iadd__(self, other):
        other = list(other)
        self._flag()
        result = super().__iadd__(other)
        self._bind(*other)
        for item in other:
            self._log({"op": "add", "path": "/-", "_raw": item})
        return result

    def __reduce__(self):
        # Drop the (unpicklable) weakref -- the descriptor rewraps on next access.
        return (list, (list(self),))

    def _flag(self):
        owner = self._owner_ref()
        if owner is None:
            return
        if self._field in owner._self_changed_fields:
            return
        owner.model_set_changed(self._field, original=list(self))

    def _bind(self, *items):
        owner = self._owner_ref()
        if owner is not None and self._observable_cls is not None:
            for item in items:
                if isinstance(item, self._observable_cls):
                    item._bind_parent(owner, self._field)

    def _unbind(self, *items):
        owner = self._owner_ref()
        if owner is not None and self._observable_cls is not None:
            for item in items:
                if isinstance(item, self._observable_cls) and not any(x is item for x in self):
                    item._remove_parent(owner, self._field)

    def _log(self, entry: dict) -> None:
        owner = self._owner_ref()
        if owner is None:
            return
        owner._publish_field_op(self._field, entry)

    def _invalidate(self, before):
        owner = self._owner_ref()
        if owner is None:
            return
        owner._publish_field_diff(self._field, before, list(self))
