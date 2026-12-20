import dataclasses
import enum
import importlib
import inspect
import re
import types
import typing
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel

import common

from agent.shared.exposure import UI, exposed

PRIMITIVE_TS_TYPES = {
    str: "string",
    int: "number",
    float: "number",
    bool: "boolean",
    bytes: "string",
    datetime: "string",
}


@dataclass
class FieldSpec:
    name: str
    ts_type: str
    optional: bool
    store_ts_type: str = ""  # same shape as ts_type, but with every "XData"
    # reference substituted for "XStore" -- filled in by collect_specs() once
    # every model in the graph is known. Entity wrapping itself happens at
    # runtime now (wrapEntity, keyed off ENTITY_TAG_KEY -- see
    # @/app_store/rpc/entity.ts), so this field exists purely to give the
    # generated Store class's members an accurate compile-time type.
    is_dict_of_entities: bool = False  # True when the field is dict[str, SomeEntity];
    # the constructor must wrap each value individually so each gets a stable
    # chain path anchored to its own key rather than the dict root.


@dataclass
class MethodParam:
    name: str
    ts_type: str
    optional: bool  # the *type* admits null (e.g. Optional[str])
    has_default: bool  # the param has a Python default -- callers may omit it
    ts_optional: bool = False  # emit with `?`; set only when this and every
    # later param are omittable, since TS forbids a required param after an optional one


@dataclass
class MethodSpec:
    name: str
    params: list[MethodParam]  # full signature, in declaration order
    positional: list[str]  # param names passed as RpcCallStep.args
    keyword: list[str]  # param names passed as RpcCallStep.kwargs


@dataclass
class ImportSpec:
    name: str
    kind: str


@dataclass
class ModelSpec:
    name: str
    kind: str  # "model" (an @observable entity -- gets a Store class) | "value" (a plain
    # nested BaseModel -- gets a data interface only, see common.is_observable) | "enum" |
    # "error" (an RpcError subclass -- gets a typed Error class, see error_subclasses)
    source_module: str
    fields: list[FieldSpec] = field(default_factory=list)
    methods: list[MethodSpec] = field(default_factory=list)
    enum_values: list[str] = field(default_factory=list)
    imports: list[ImportSpec] = field(default_factory=list)
    # The model's key field (`__rpc_key__`): its items in a list are addressed by it in RPC
    # chains ("@<key>", see api/handlers/rpc.py _resolve_chain) instead of by index.
    rpc_key: str = ""


def load_class(dotted: str) -> type:
    """Resolve "module.path:ClassName" (the format `--class` expects) to the class object."""
    module_path, sep, class_name = dotted.partition(":")
    if not sep:
        raise ValueError(f"Expected 'module.path:ClassName', got {dotted!r}")
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


def _is_error(cls: type) -> bool:
    """True for an RpcError subclass -- a pydantic object that is also an exception."""
    return isinstance(cls, type) and issubclass(cls, BaseException) and hasattr(cls, "__pydantic_fields__")


def _field_items(cls: type) -> list[tuple[str, object]]:
    """(name, annotation) for each field, for BaseModel and pydantic-dataclass alike."""
    fields = getattr(cls, "model_fields", None) or getattr(cls, "__pydantic_fields__", {})
    return [(name, info.annotation) for name, info in fields.items()]


def error_subclasses(base: type) -> list[type]:
    """Every concrete RpcError subclass of `base` (excluding the base), name-sorted
    for stable output. Subclass modules must be imported before calling."""
    out: list[type] = []
    seen: set[type] = set()
    stack = list(base.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        stack.extend(cls.__subclasses__())
        out.append(cls)
    return sorted(out, key=lambda c: c.__name__)


def collect_specs(root_classes: list[type]) -> list[ModelSpec]:
    """Walk each root class's pydantic fields, recursively discovering every
    referenced @observable/BaseModel class and Enum, and return one ModelSpec
    per discovered type in first-discovered order (roots first).
    """
    specs: dict[str, ModelSpec] = {}
    order: list[str] = []

    def visit(cls: type) -> str:
        name = cls.__name__
        if name in specs:
            return name
        if isinstance(cls, type) and issubclass(cls, enum.Enum):
            specs[name] = ModelSpec(
                name=name,
                kind="enum",
                source_module=cls.__module__,
                enum_values=[str(member.value) for member in cls],
            )
            order.append(name)
            return name

        if _is_error(cls):
            kind = "error"
        elif common.is_observable(cls):
            kind = "model"
        else:
            kind = "value"
        spec = ModelSpec(name=name, kind=kind, source_module=cls.__module__)
        if kind == "model":
            spec.rpc_key = getattr(cls, "__rpc_key__", "") or ""
            if spec.rpc_key and spec.rpc_key not in getattr(cls, "model_fields", {}):
                raise ValueError(f"{name}.__rpc_key__ = {spec.rpc_key!r} is not one of its fields")
        specs[name] = spec  # placeholder registered before recursing, guards against cycles
        order.append(name)

        refs: list[str] = []
        for field_name, annotation in _field_items(cls):
            ts_type, optional, field_refs = _resolve_annotation(annotation, visit)
            is_dict_of_entities = _is_dict_of_entities(annotation)
            spec.fields.append(FieldSpec(name=field_name, ts_type=ts_type, optional=optional, is_dict_of_entities=is_dict_of_entities))
            refs.extend(field_refs)

        # Methods only make sense for entities: calling one goes over RPC via
        # the instance's _chainPath, which only a Store (backed by an
        # @observable, individually addressable at runtime) has. A "value"
        # spec is a plain data interface with no Store and no chain path.
        if kind == "model":
            for method_name, member in _own_functions(cls):
                sig = inspect.signature(member)
                params: list[MethodParam] = []
                positional: list[str] = []
                keyword: list[str] = []
                for param_name, param in sig.parameters.items():
                    if param_name == "self" or param.kind is inspect.Parameter.VAR_POSITIONAL or param.kind is inspect.Parameter.VAR_KEYWORD:
                        continue
                    if param_name.startswith("_"):
                        continue  # the server's own (rpc.py refuses it from a caller)
                    if param.annotation is inspect.Parameter.empty:
                        ts_type, optional, param_refs = "any", False, []
                    else:
                        ts_type, optional, param_refs = _resolve_annotation(param.annotation, visit)
                    has_default = param.default is not inspect.Parameter.empty
                    params.append(MethodParam(name=param_name, ts_type=ts_type, optional=optional, has_default=has_default))
                    refs.extend(param_refs)
                    (keyword if param.kind is inspect.Parameter.KEYWORD_ONLY else positional).append(param_name)
                # A param may be `?` in TS only if it and all params after it are
                # omittable -- TS rejects a required param following an optional one.
                all_omittable_after = True
                for p in reversed(params):
                    p.ts_optional = p.has_default and all_omittable_after
                    all_omittable_after = all_omittable_after and p.has_default
                spec.methods.append(MethodSpec(name=method_name, params=params, positional=positional, keyword=keyword))

        seen = set()
        for ref in refs:
            if ref == name or ref in seen:
                continue
            seen.add(ref)
            spec.imports.append(ImportSpec(name=ref, kind=specs[ref].kind))
        return name

    for cls in root_classes:
        visit(cls)

    model_names = [name for name in order if specs[name].kind == "model"]
    if model_names:
        data_ref = re.compile(r"\b(" + "|".join(re.escape(n) for n in model_names) + r")Data\b")
        for name in model_names:
            for f in specs[name].fields:
                f.store_ts_type = data_ref.sub(r"\1Store", f.ts_type)

    return [specs[name] for name in order]


def _resolve_annotation(annotation, visit) -> tuple[str, bool, list[str]]:
    """Return (ts_type, optional, referenced_class_names) for a single pydantic
    field annotation. `visit` registers a BaseModel/Enum class for codegen and
    returns its name.
    """
    if annotation is None or annotation is type(None):
        return "null", False, []

    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)

    if origin is typing.Union or origin is types.UnionType:
        non_none = [a for a in args if a is not type(None)]
        optional = len(non_none) != len(args)
        parts: list[str] = []
        refs: list[str] = []
        for member in non_none:
            ts_type, _, member_refs = _resolve_annotation(member, visit)
            if ts_type not in parts:
                parts.append(ts_type)
            for ref in member_refs:
                if ref not in refs:
                    refs.append(ref)
        return " | ".join(parts) or "unknown", optional, refs

    if origin in (list, typing.List, set, typing.Set, frozenset):
        item_ts, _, refs = _resolve_annotation(args[0], visit) if args else ("unknown", False, [])
        return f"{item_ts}[]", False, refs

    if origin in (dict, typing.Dict):
        if len(args) == 2:
            value_ts, _, refs = _resolve_annotation(args[1], visit)
        else:
            value_ts, refs = "unknown", []
        return f"Record<string, {value_ts}>", False, refs

    if origin is not None:
        return "any", False, []

    if annotation is dict:
        return "Record<string, unknown>", False, []
    if annotation is list:
        return "unknown[]", False, []

    if annotation in PRIMITIVE_TS_TYPES:
        return PRIMITIVE_TS_TYPES[annotation], False, []

    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        name = visit(annotation)
        return name, False, [name]

    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        name = visit(annotation)
        return f"{name}Data", False, [name]

    # Interface/ABC used as a field type (e.g. IProjectContainer): expand to a
    # union of its @observable implementors so each gets a Store and the field
    # is typed as the real variants. Runtime wrapEntity dispatches on
    # _entity_class_name, which is always a concrete implementor.
    if isinstance(annotation, type):
        impls = _observable_implementors(annotation)
        if impls:
            parts: list[str] = []
            refs: list[str] = []
            for impl in impls:
                name = visit(impl)
                parts.append(f"{name}Data")
                refs.append(name)
            return " | ".join(parts), False, refs

    return "any", False, []


def _observable_implementors(iface: type) -> list[type]:
    """Concrete @observable classes implementing `iface`, recursively. Sorted by
    name so codegen output is stable across runs."""
    out: list[type] = []
    seen: set[type] = set()
    stack = list(iface.__subclasses__())
    while stack:
        cls = stack.pop()
        if cls in seen:
            continue
        seen.add(cls)
        stack.extend(cls.__subclasses__())
        if isinstance(cls, type) and issubclass(cls, BaseModel) and common.is_observable(cls):
            out.append(cls)
    return sorted(out, key=lambda c: c.__name__)


def _is_dict_of_entities(annotation) -> bool:
    """Return True if `annotation` is dict[str, SomeObservableModel]."""
    origin = typing.get_origin(annotation)
    if origin not in (dict, typing.Dict):
        return False
    args = typing.get_args(annotation)
    if len(args) != 2:
        return False
    val_type = args[1]
    return isinstance(val_type, type) and issubclass(val_type, BaseModel) and common.is_observable(val_type)


def _own_functions(cls: type, *, exposed_only: bool = True) -> list[tuple[str, object]]:
    """The methods of `cls` the frontend may call (@ui_exposed, agent.shared.exposure; all
    candidates with exposed_only=False): public, directly user-defined methods -- i.e. functions whose
    own `__module__` is the module `cls` itself is defined in. That excludes
    BaseModel/`_ObservableMixin`'s methods (defined in pydantic/common) *and*
    pydantic's per-class synthesized methods like `model_post_init`, which
    pydantic's metaclass injects directly into `cls.__dict__` but stamps with
    `pydantic._internal...` as their own `__module__`. Also excludes
    classmethods, staticmethods, properties (not `isfunction`) and
    private/dunder names.

    `model_post_init` is excluded even when a model overrides it directly (so its
    `__module__` matches `cls`'s own) -- it's a pydantic lifecycle hook invoked by the
    constructor, not a callable API.
    """
    seen: set[str] = set()
    methods: list[tuple[str, object]] = []
    for klass in cls.__mro__:
        for member_name, member in vars(klass).items():
            if member_name in seen or member_name.startswith("_") or not inspect.isfunction(member):
                continue
            if member_name == "model_post_init":
                continue
            if not member.__module__.startswith("agent."):
                continue
            seen.add(member_name)
            if exposed_only and not exposed(member, UI):
                continue
            methods.append((member_name, member))
    return methods
