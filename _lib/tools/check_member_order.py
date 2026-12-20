#!/usr/bin/env python3
"""Class member order check (Python), stdlib only.

Order inside a class:
  1. __init__
  2. public methods / properties (dunder methods count as public)
  3. private ones (name starts with `_`, not a dunder)
Inside each section, members whose names start with the same word
(get_foo_bar -> "get") must be contiguous when there are two or more of
them. Groups keep first-appearance order. Fields, nested classes and other
statements are not checked and never move. Definitions with the same name
(property getter/setter, overloads) form one unit and move together.

Skip a class: put `member-order: ignore` in a comment on the line with the
`class` keyword (or in the comment line right above it).

Usage: python3 _lib/tools/check_member_order.py [--fix] [paths...]
  default paths: agent, backend, notifications, _lib
Exit code 1 when violations remain.
"""

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_TARGETS = ["agent", "backend", "notifications", "_lib"]
SKIP_DIRS = {"__pycache__", "node_modules", ".git", ".venv", "venv", "build", "dist"}
IGNORE_MARK = "member-order: ignore"

SECTION_CTOR = 0
SECTION_PUBLIC = 1
SECTION_PRIVATE = 2
SECTION_NAMES = ["constructor", "public", "private"]


def list_files(target, out):
    if os.path.isfile(target):
        out.append(target)
        return
    for name in sorted(os.listdir(target)):
        if name in SKIP_DIRS or name.endswith(".egg-info"):
            continue
        full = os.path.join(target, name)
        if os.path.isdir(full):
            list_files(full, out)
        elif name.endswith(".py"):
            out.append(full)


def is_movable(node):
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))


def section_of(name):
    if name == "__init__":
        return SECTION_CTOR
    if name.startswith("_") and not (name.startswith("__") and name.endswith("__")):
        return SECTION_PRIVATE
    return SECTION_PUBLIC


def prefix_of(name):
    if name.startswith("__") and name.endswith("__"):
        return None
    word = name.lstrip("_").split("_")[0]
    return word or None


def first_line(node):
    """1-based first line of a statement, decorators included."""
    lines = [d.lineno for d in getattr(node, "decorator_list", [])]
    return min(lines + [node.lineno])


def class_has_ignore(lines, cls):
    line = lines[cls.lineno - 1]
    if IGNORE_MARK in line:
        return True
    above = first_line(cls) - 2
    if above >= 0:
        prev = lines[above].strip()
        if prev.startswith("#") and IGNORE_MARK in prev:
            return True
    return False


def analyse(cls):
    """Analyse one class; returns a dict or None when there is nothing to check."""
    members = cls.body
    mov_idx = [i for i, m in enumerate(members) if is_movable(m)]
    if len(mov_idx) < 2:
        return None

    units = []
    by_name = {}
    for k, mi in enumerate(mov_idx):
        name = members[mi].name
        u = by_name.get(name)
        if u is None:
            u = {"name": name, "section": section_of(name), "prefix": prefix_of(name),
                 "first": k, "members": []}
            by_name[name] = u
            units.append(u)
        u["members"].append(mi)

    group_count = {}
    for u in units:
        if u["prefix"] is not None:
            g = (u["section"], u["prefix"])
            group_count[g] = group_count.get(g, 0) + 1
    group_first = {}
    for u in units:
        g = (u["section"], u["prefix"])
        if u["prefix"] is not None and group_count[g] >= 2 and g not in group_first:
            group_first[g] = u["first"]
    for u in units:
        g = (u["section"], u["prefix"])
        u["group"] = g if g in group_first else None
        u["sort_key"] = (u["section"], group_first[g] if u["group"] else u["first"], u["first"])

    new_order = [mi for u in sorted(units, key=lambda u: u["sort_key"]) for mi in u["members"]]
    same = new_order == mov_idx

    violations = []
    if not same:
        max_section = -1
        for u in units:
            if u["section"] < max_section:
                violations.append((first_line(members[u["members"][0]]),
                                   f"{SECTION_NAMES[u['section']]} member '{u['name']}' comes after "
                                   f"a {SECTION_NAMES[max_section]} member"))
            max_section = max(max_section, u["section"])
        by_section = {}
        for u in units:
            by_section.setdefault(u["section"], []).append(u)
        for lst in by_section.values():
            closed = set()
            current = None
            for u in lst:
                g = u["group"]
                if g != current:
                    if current:
                        closed.add(current)
                    current = g
                    if g and g in closed:
                        violations.append((first_line(members[u["members"][0]]),
                                           f"'{u['name']}' is separated from the other "
                                           f"'{u['prefix']}_...' members"))
        if not violations:
            violations.append((cls.lineno, "members are not in the expected order"))
    return {"members": members, "mov_idx": mov_idx, "new_order": new_order,
            "units": by_name, "violations": violations, "same": same}


def definition_time_names(node):
    """Names a statement reads while the class body runs."""
    if is_movable(node):
        roots = list(node.decorator_list) + node.args.defaults + [d for d in node.args.kw_defaults if d]
        args = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
        args += [a for a in (node.args.vararg, node.args.kwarg) if a]
        roots += [a.annotation for a in args if a.annotation]
        if node.returns:
            roots.append(node.returns)
    else:
        roots = [node]
    names = set()
    for r in roots:
        for n in ast.walk(r):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                names.add(n.id)
    return names


def fix_class(lines, cls, info):
    """Returns (new lines, None) or (None, error)."""
    members, mov_idx, new_order = info["members"], info["mov_idx"], info["new_order"]
    slot_order = list(range(len(members)))
    for slot, mi in zip(mov_idx, new_order):
        slot_order[slot] = mi
    pos = {mi: p for p, mi in enumerate(slot_order)}

    # safety: a name used while the class body runs must still be defined before its use
    unit_pos = {name: min(pos[mi] for mi in u["members"]) for name, u in info["units"].items()}
    for i, m in enumerate(members):
        for name in definition_time_names(m):
            if name in unit_pos and not (is_movable(m) and m.name == name) and unit_pos[name] > pos[i]:
                return None, f"'{name}' is used while the class body runs; not moved"

    # one statement per line, otherwise blocks cannot be cut by lines
    for a, b in zip(members, members[1:]):
        if b.lineno <= a.end_lineno or first_line(b) <= a.end_lineno:
            return None, "several statements share a line; not moved"

    # blocks: [lead, start, end) line ranges (0-based); lead..start = blank lines that stay with the slot
    first = first_line(members[0]) - 1
    while first - 1 > cls.lineno - 1 and lines[first - 1].strip().startswith("#"):
        first -= 1
    block_start = [first] + [m.end_lineno for m in members[:-1]]
    block_end = [m.end_lineno for m in members]
    leads, bodies = [], []
    for s, e in zip(block_start, block_end):
        c = s
        while c < e and not lines[c].strip():
            c += 1
        leads.append(lines[s:c])
        bodies.append(lines[c:e])
    out = []
    for slot, mi in enumerate(slot_order):
        out += leads[slot] + bodies[mi]
    return lines[:block_start[0]] + out + lines[block_end[-1]:], None


def check_source(path, source, fix):
    reports = []
    current = source
    unfixable = set()
    for _ in range(500):
        tree = ast.parse(current, filename=path)
        lines = current.splitlines(keepends=True)
        found = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef) or class_has_ignore(lines, node):
                continue
            info = analyse(node)
            if info and not info["same"]:
                found.append((node, info))
        # inner classes first, so a fix never works on stale outer line numbers
        found.sort(key=lambda f: -f[0].lineno)
        if not found:
            return reports, current
        if not fix:
            for _, info in found:
                reports += [(path, line, msg) for line, msg in info["violations"]]
            return reports, current
        todo = [f for f in found if f[0].lineno not in unfixable]
        if not todo:
            for _, info in found:
                reports += [(path, line, msg) for line, msg in info["violations"]]
            return reports, current
        cls, info = todo[0]
        new_lines, error = fix_class(lines, cls, info)
        if error or "".join(new_lines) == current:
            unfixable.add(cls.lineno)
            if error:
                reports.append((path, cls.lineno, f"cannot auto-fix: {error}"))
            continue
        current = "".join(new_lines)
    raise RuntimeError(f"too many fix rounds in {path}")


def main():
    args = sys.argv[1:]
    fix = "--fix" in args
    targets = [a for a in args if not a.startswith("--")] or [os.path.join(ROOT, t) for t in DEFAULT_TARGETS]
    files = []
    for t in targets:
        list_files(os.path.abspath(t), files)
    bad = 0
    changed = 0
    for path in files:
        with open(path, encoding="utf-8") as f:
            source = f.read()
        if "class " not in source:
            continue
        reports, out = check_source(path, source, fix)
        if fix and out != source:
            with open(path, "w", encoding="utf-8") as f:
                f.write(out)
            changed += 1
        for file, line, msg in reports:
            bad += 1
            print(f"{os.path.relpath(file)}:{line}: {msg}")
    if fix:
        print(f"fixed files: {changed}")
    if bad:
        print(f"{bad} member order problem(s)")
        sys.exit(1)


if __name__ == "__main__":
    main()
