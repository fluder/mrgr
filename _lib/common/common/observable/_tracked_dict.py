import weakref
from typing import Any


def _json_pointer_escape(token: str) -> str:
    return token.replace("~", "~0").replace("/", "~1")


class _TrackedDict(dict):
    def __init__(self, *args, owner, field, **kw):
        super().__init__(*args, **kw)
        self._owner_ref = weakref.ref(owner)
        self._field = field
        from . import Observable  # lazy: avoids circular dep at module load time
        self._observable_cls = Observable if isinstance(owner, Observable) else None
        if self._observable_cls is not None:
            for item in self.values():
                if isinstance(item, self._observable_cls):
                    item._bind_parent(owner, field)

    def update(self, *args, **kw):
        incoming = dict(*args, **kw)
        self._flag()
        existing_keys = set(self.keys())
        old_items = {k: self[k] for k in incoming if k in self}
        super().update(incoming)
        self._bind(*incoming.values())
        self._unbind(*old_items.values())
        for k, v in incoming.items():
            op = "replace" if k in existing_keys else "add"
            self._log({"op": op, "path": f"/{_json_pointer_escape(str(k))}", "_raw": v})

    def pop(self, *args):
        self._flag()
        key = args[0] if args else None
        existed = key is not None and key in self
        before = dict(self)
        old_item = self.get(key) if existed else None
        result = super().pop(*args)
        if existed:
            if old_item is not None:
                self._unbind(old_item)
            self._log({"op": "remove", "path": f"/{_json_pointer_escape(str(key))}"})
        else:
            self._invalidate(before)
        return result

    def popitem(self):
        self._flag()
        key, value = super().popitem()
        self._unbind(value)
        self._log({"op": "remove", "path": f"/{_json_pointer_escape(str(key))}"})
        return key, value

    def clear(self):
        self._flag()
        before = dict(self)
        items = list(self.values())
        super().clear()
        self._unbind(*items)
        self._invalidate(before)

    def setdefault(self, key, default=None):
        self._flag()
        existed = key in self
        result = super().setdefault(key, default)
        self._bind(result)
        if not existed:
            self._log({"op": "add", "path": f"/{_json_pointer_escape(str(key))}", "_raw": result})
        return result

    def __setitem__(self, key, value):
        self._flag()
        existed = key in self
        old_item = self.get(key) if existed else None
        super().__setitem__(key, value)
        self._bind(value)
        if existed and old_item is not None:
            self._unbind(old_item)
        op = "replace" if existed else "add"
        self._log({"op": op, "path": f"/{_json_pointer_escape(str(key))}", "_raw": value})

    def __delitem__(self, key):
        self._flag()
        old_item = self.get(key)
        super().__delitem__(key)
        if old_item is not None:
            self._unbind(old_item)
        self._log({"op": "remove", "path": f"/{_json_pointer_escape(str(key))}"})

    def __ior__(self, other):
        other = dict(other)
        self._flag()
        existing_keys = set(self.keys())
        old_items = {k: self[k] for k in other if k in self}
        result = super().__ior__(other)
        self._bind(*other.values())
        self._unbind(*old_items.values())
        for k, v in other.items():
            op = "replace" if k in existing_keys else "add"
            self._log({"op": op, "path": f"/{_json_pointer_escape(str(k))}", "_raw": v})
        return result

    def __reduce__(self):
        return (dict, (dict(self),))

    def _flag(self):
        owner = self._owner_ref()
        if owner is None:
            return
        if self._field in owner._self_changed_fields:
            return
        owner.model_set_changed(self._field, original=dict(self))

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
                if isinstance(item, self._observable_cls) and not any(v is item for v in self.values()):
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
        owner._publish_field_diff(self._field, before, dict(self))
