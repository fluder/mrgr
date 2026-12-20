"""Import-time instrumentation: trace the modules a rules file names, with no markers in their code.

install(include, exclude) puts a finder first on sys.meta_path. Every module it covers is compiled from
its source with one more decorator on each function and method definition: the INNERMOST one, so what
the module itself does with the function at import time (@router.register, tables, default arguments,
circular `from m import f`) already gets the traced function. The file on disk is untouched and
line numbers stay the same. Instrumented modules are compiled from source at every start (no bytecode
cache: it can't mix with the normal one, and each start counts what it instruments). Same pattern as
pytest's assertion rewriting and typeguard's import hook.

Rules (dotted names): "pkg.mod" is exactly that module, "pkg.**" is the package and all its submodules.
An exclude may also name something inside a module: "pkg.mod.Class", "pkg.mod.Class.method",
"pkg.mod.func". Exclude wins.

Not instrumented: functions nested in functions, lambdas, generators and async generators (a span would
end at the first item), dunders, properties/setters/cached properties, @overload and @abstractmethod
stubs, pydantic validators/serializers (`model_*`, @field_validator ...), Protocol classes, and every
function that already has an explicit trace decorator (it keeps its own name/attributes: no double span).
"""
import ast
import importlib.abc
import importlib.machinery
import logging
import os
import sys
from typing import Any, Iterable, Optional, Sequence

logger = logging.getLogger(__name__)

_INJECTED = "__mrgr_traced__"

_SKIP_DECORATORS = {
    # descriptors / stubs: not a call of the function body
    "property", "setter", "getter", "deleter", "cached_property", "overload", "abstractmethod",
    # pydantic hooks
    "field_validator", "model_validator", "field_serializer", "model_serializer", "computed_field",
    "validator", "root_validator",
}


def _decorator_name(node: ast.expr) -> str:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ""


def _is_generator(func: ast.AST) -> bool:
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            return True
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue  # their yields are their own
        stack.extend(ast.iter_child_nodes(node))
    return False


class Rules:
    def __init__(self, include: Sequence[str], exclude: Sequence[str]):
        self.include = list(include)
        self.exclude = list(exclude)
        self.used: set[str] = set()

    def covers(self, module: str) -> bool:
        inc = [p for p in self.include if self._match(p, module)]
        if not inc:
            return False
        self.used.update(inc)
        exc = [p for p in self.exclude if self._match(p, module)]
        if exc:
            self.used.update(exc)
            return False
        return True

    def excluded_names(self, module: str) -> dict[str, str]:
        """Qualnames excluded inside `module` -> the rule."""
        prefix = module + "."
        names = {}
        for p in self.exclude:
            if not p.startswith(prefix) or p.endswith(".**"):
                continue
            rest = p[len(prefix):].split(".")
            if _module_file(f"{module}.{rest[0]}") is not None:
                continue  # names a submodule (or something in it), not this module
            names[p[len(prefix):]] = p
        return names

    @staticmethod
    def _match(pattern: str, module: str) -> bool:
        if pattern.endswith(".**"):
            base = pattern[:-3]
            return module == base or module.startswith(base + ".")
        return module == pattern


class _Rewriter:
    def __init__(self, excluded: dict[str, str], decorator_names: set[str]):
        self.excluded = excluded
        self.matched: set[str] = set()
        self.decorator_names = decorator_names  # explicit trace decorators: such a function is left alone
        self.classes = 0
        self.functions = 0

    def body(self, stmts: list[ast.stmt], scope: str, in_class: bool) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.function(stmt, scope, in_class)
            elif isinstance(stmt, ast.ClassDef):
                self.klass(stmt, scope)
            elif isinstance(stmt, (ast.If, ast.Try, ast.With, ast.AsyncWith)) or type(stmt).__name__ == "TryStar":
                # definitions under `if TYPE_CHECKING:` / try-except-ImportError / with: same scope
                for field in ("body", "orelse", "finalbody"):
                    self.body(getattr(stmt, field, []) or [], scope, in_class)
                for handler in getattr(stmt, "handlers", []) or []:
                    self.body(handler.body, scope, in_class)

    def klass(self, node: ast.ClassDef, scope: str) -> None:
        qualname = f"{scope}{node.name}"
        if self._excluded(qualname):
            return
        if any(_decorator_name(b) == "Protocol" for b in node.bases):
            return
        before = self.functions
        self.body(node.body, qualname + ".", in_class=True)
        if self.functions > before:
            self.classes += 1

    def function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: str, in_class: bool) -> None:
        name = node.name
        if self._excluded(f"{scope}{name}"):
            return
        if name.startswith("__") and name.endswith("__"):
            return
        if in_class and name.startswith("model_"):
            return  # pydantic's namespace
        names = {_decorator_name(d) for d in node.decorator_list}
        if names & (_SKIP_DECORATORS | self.decorator_names):
            return
        if _is_generator(node):
            return
        deco = ast.Name(id=_INJECTED, ctx=ast.Load())
        ast.copy_location(deco, node)
        deco.end_lineno, deco.end_col_offset = node.lineno, node.col_offset
        node.decorator_list.append(deco)  # innermost: applied first
        self.functions += 1

    def _excluded(self, qualname: str) -> bool:
        if qualname in self.excluded:
            self.matched.add(qualname)
            return True
        return False


class _Stats:
    def __init__(self) -> None:
        self.modules: list[str] = []
        self.classes = 0
        self.functions = 0


class _Loader(importlib.machinery.SourceFileLoader):
    hook: "TracingImportHook"

    def source_to_code(self, data: Any, path: Any, *, _optimize: int = -1) -> Any:  # type: ignore[override]
        return self.hook.compile(self.name, data, path)

    def get_code(self, fullname: str) -> Any:
        # Always compiled from source, never from or into __pycache__: instrumented bytecode can't mix with
        # the normal cache, and every start counts and checks what it instruments (the rules may change).
        path = self.get_filename(fullname)
        return self.source_to_code(self.get_data(path), path)


class TracingImportHook(importlib.abc.MetaPathFinder):
    def __init__(self, rules: Rules, decorator: tuple[str, str], explicit: Iterable[str]):
        self.rules = rules
        self.decorator = decorator
        self.explicit = set(explicit)
        self.stats = _Stats()
        self.reports: list[str] = []
        self.flushed = False

    def find_spec(self, fullname: str, path: Any = None, target: Any = None) -> Optional[importlib.machinery.ModuleSpec]:
        if not self.rules.covers(fullname):
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(fullname, path, target)
            if spec is None:
                continue
            if type(spec.loader) is not importlib.machinery.SourceFileLoader or not spec.origin:
                self._report(f"tracing: {fullname} not instrumented (no plain source loader: {spec.loader!r})")
                return spec
            loader = _Loader(fullname, spec.origin)
            loader.hook = self
            spec.loader = loader
            return spec
        return None

    def compile(self, module: str, data: Any, path: str) -> Any:
        tree = ast.parse(data, filename=path)
        excluded = self.rules.excluded_names(module)
        rewriter = _Rewriter(excluded, self.explicit)
        rewriter.body(tree.body, "", in_class=False)
        for qualname, rule in excluded.items():
            if qualname not in rewriter.matched:
                self._report(f"tracing: exclude rule {rule!r} matched nothing")
            else:
                self.rules.used.add(rule)
        if rewriter.functions:
            # `from <decorator module> import <name> as __mrgr_traced__` after docstring/__future__ imports
            at = 0
            for i, stmt in enumerate(tree.body):
                if i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) \
                        and isinstance(stmt.value.value, str):
                    at = 1
                elif isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__":
                    at = i + 1
            mod, name = self.decorator
            imp = ast.ImportFrom(module=mod, names=[ast.alias(name=name, asname=_INJECTED)], level=0)
            ast.copy_location(imp, tree.body[at] if at < len(tree.body) else tree.body[-1])
            imp.end_lineno, imp.end_col_offset = imp.lineno, imp.col_offset
            ast.fix_missing_locations(imp)
            tree.body.insert(at, imp)
        self.stats.modules.append(module)
        self.stats.classes += rewriter.classes
        self.stats.functions += rewriter.functions
        if self.flushed:
            logger.debug("tracing: instrumented %s (%d functions)", module, rewriter.functions)
        return compile(tree, path, "exec", dont_inherit=True)

    def log_summary(self) -> None:
        """Log what is instrumented so far and the rule problems found (call once logging is set up)."""
        s = self.stats
        logger.info("tracing: instrumented %d modules / %d classes / %d functions (later imports add more)",
                    len(s.modules), s.classes, s.functions)
        for pattern in self.rules.include:
            if pattern not in self.rules.used and not _module_exists(pattern):
                self._report(f"tracing: include rule {pattern!r} matched no module")
        for pattern in self.rules.exclude:
            if pattern not in self.rules.used and not _exclude_target_exists(pattern):
                self._report(f"tracing: exclude rule {pattern!r} matched nothing")
        for text in self.reports:
            logger.warning(text)
        self.reports.clear()
        self.flushed = True

    def _report(self, text: str) -> None:
        if text in self.reports:
            return
        if self.flushed:
            logger.warning(text)
        else:
            self.reports.append(text)


def _module_file(name: str) -> Optional[str]:
    """Source path of module `name` found on disk without importing anything new."""
    parts = name.split(".")
    top = sys.modules.get(parts[0])
    paths = list(getattr(top, "__path__", []) or []) if top else []
    if not paths:
        return None
    for i, part in enumerate(parts[1:], start=1):
        found = None
        for base in paths:
            pkg = os.path.join(base, part)
            if os.path.isfile(os.path.join(pkg, "__init__.py")):
                found = pkg
                break
            if i == len(parts) - 1 and os.path.isfile(pkg + ".py"):
                return pkg + ".py"
        if found is None:
            return None
        paths = [found]
    return os.path.join(paths[0], "__init__.py")


def _module_exists(pattern: str) -> bool:
    return _module_file(pattern.removesuffix(".**")) is not None


def _exclude_target_exists(pattern: str) -> bool:
    """A not-yet-matched exclude is fine when its module is not imported yet but exists (decided at import)."""
    name = pattern.removesuffix(".**")
    parts = name.split(".")
    for i in range(len(parts), 0, -1):
        mod = ".".join(parts[:i])
        if _module_file(mod) is not None:
            return i == len(parts) or mod not in sys.modules
    return False


_hook: Optional[TracingImportHook] = None


def install(include: Sequence[str], exclude: Sequence[str] = (), *,
            decorator: tuple[str, str] = ("common.tracing", "traced"),
            explicit: Iterable[str] = ("traced",)) -> TracingImportHook:
    """Instrument the modules `include` names (minus `exclude`) from now on. Call before they are imported:
    a covered module that is already imported stays as it is (reported by log_summary)."""
    global _hook
    if _hook is not None:
        return _hook
    _hook = TracingImportHook(Rules(include, exclude), decorator, explicit)
    for name in list(sys.modules):
        if _hook.rules.covers(name):
            _hook._report(f"tracing: {name} was imported before the tracing hook: not instrumented")
    sys.meta_path.insert(0, _hook)
    return _hook


def log_summary() -> None:
    if _hook is not None:
        _hook.log_summary()
