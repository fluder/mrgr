"""Migrate a managed repository's storage folder from the old layout (task worktrees inside
their holder's member folder, a session's records in keys of their own) to the current one.

The agent runs it on start, before any repository is opened (migrate_all(): every storage
folder under LOCAL_STORAGE_FOLDER holding a repository). By hand, with the agent stopped:

    python -m agent.migrations.managed_repository_layout <storage folder> [--apply] [--force]

(without --apply: only prints what it would do; --force: also when the folder is marked done).

What changed:
 1. state.json. Older versions also kept
        active_tasks   member session -> its task (the team keeps it: ProjectMember.active_task)
        member_roots   member session -> branch (a member folder is a plain folder now)
        reviews        draft decisions of even older versions (unused)
        ops, provisions, branch_ops   running operations (a worktree's own state now; any left
                       was cut short by a restart: older versions cleared them on start too)
    and a task worktree's entry held its folder (path). These go; a task keeps hidden, withdrawn.
 2. Task worktree folders. A task's folder sat in its holder's member folder,
    sessions/<slug>/<member session>/task-<task>; now it is sessions/<slug>/<worktree id>, as any
    session's. Each moves there whole (ignored files too) and stays the same jj workspace, same
    working copy: its .jj/repo pointer and the repository's record of the workspace's folder
    (.jj/repo/workspace_store/index) are rewritten. Folders older versions left behind holding
    only a note (MOVED.txt, DROPPED.txt) are removed.
 3. A session's records in keys of their own (returned/, review/, dropped/, delivered/<session>)
    go into its worktree's state (worktree/<session>).

Each step checks what is done already and the state is saved last: a run cut short runs again
and finishes. A folder done (or found with nothing to migrate) gets a marker, MARKER holding
VERSION: later runs skip it without looking. A run that can't read the repository's jj
workspaces changes nothing and leaves no marker (the next start tries again).
"""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Iterator, Optional

from pydantic import RootModel

from agent.shared.interfaces.kv_storage_engine import IKVStorageEngine
from agent.app.repository.managed.state import KEY, RepositoryStateData, WorktreeStateData, worktree_key
from agent.utils.git import git_branch_slug
from agent.log import git as logger

OLD_STATE_KEYS = ("active_tasks", "member_roots", "reviews", "ops", "provisions", "branch_ops")
LEGACY_RECORDS = ("returned", "review", "dropped", "delivered")
NOTES = ("MOVED.txt", "DROPPED.txt")  # placeholder notes older versions left in a task folder
_PREFIX = "s-"  # a session's jj workspace: s-<session id>
MARKER = ".layout"  # <storage folder>/.layout: the layout version the folder is migrated to
VERSION = 2


# -- the plan --------------------------------------------------------------------------------------

@dataclass
class Move:
    """A worktree folder to put in its place (src == dst: in place, its jj records to fix)."""
    session_id: str
    src: str
    dst: str
    clear_dst: bool = False  # dst holds a placeholder: removed first
    register: str = ""       # a task worktree no session lists: registered on this branch


@dataclass
class Plan:
    root: str
    moves: list[Move] = field(default_factory=list)
    placeholders: list[str] = field(default_factory=list)
    records: list[str] = field(default_factory=list)  # sessions with records in older keys
    notes: list[str] = field(default_factory=list)    # left alone: needs a look
    state: Optional[dict] = None                      # the new state (None: unchanged)
    blocked: str = ""                                 # why nothing can be done now ("": can)

    def lines(self) -> list[str]:
        rel = lambda p: os.path.relpath(p, self.root)  # noqa: E731
        out = [f"move {m.session_id}: {rel(m.src)} -> {rel(m.dst)}" + (" (replaces a placeholder)" if m.clear_dst else "")
               + (f", registered on {m.register}" if m.register else "")
               if m.src != m.dst else f"fix jj records of {m.session_id}: {rel(m.dst)}" for m in self.moves]
        out += [f"remove placeholder {rel(p)}" for p in self.placeholders]
        out += [f"move records of {s} into worktree/{s}" for s in self.records]
        out += [f"note: {n}" for n in self.notes]
        if self.state is not None:
            out.append("rewrite state.json")
        if self.blocked:
            out.append(f"blocked: {self.blocked}, nothing is changed")
        return out


def needs_migration(root: str, state: dict) -> bool:
    """Anything of the old layout left: state keys, a task's folder path, records in older keys."""
    if any(k in state for k in OLD_STATE_KEYS):
        return True
    if any(isinstance(t, dict) and "path" in t for t in (state.get("task_worktrees") or {}).values()):
        return True
    return any(_has_entries(os.path.join(root, d)) for d in LEGACY_RECORDS)


def plan(root: str, state: dict, store: Optional[IKVStorageEngine] = None) -> Plan:
    """What the migration does on root (nothing is changed). state: the stored state, as a dict."""
    p = Plan(root)
    sessions: dict[str, str] = dict(state.get("sessions") or {})
    tasks: dict[str, dict] = {k: v for k, v in (state.get("task_worktrees") or {}).items() if isinstance(v, dict)}
    branches = {git_branch_slug(b): b for b in [*(state.get("member_roots") or {}).values(), *sessions.values()] if b}
    default_branch = state.get("branch") or ""
    try:
        ws_store = WorkspaceStore(os.path.join(root, "repo", ".jj", "repo"))
        live_names = live_workspaces(os.path.join(root, "repo"))
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        p.blocked = f"jj workspaces unreadable ({e})"
        return p

    # Folders holding a jj workspace: sessions/<slug>/<x> (a session's, or a task's now) and
    # sessions/<slug>/<member>/<x> (a task's in its holder's member folder, before).
    by_name: dict[str, list[str]] = {}
    for folder, depth in _candidates(root):
        if os.path.isdir(os.path.join(folder, ".jj")):
            by_name.setdefault(workspace_name(folder), []).append(folder)
        elif depth == 2 and os.path.basename(folder).startswith("task-") and _is_placeholder(folder):
            p.placeholders.append(folder)
    for name, folders in sorted(by_name.items()):
        sid = name[len(_PREFIX):] if name.startswith(_PREFIX) else ""
        if not sid:
            p.notes.append(f"{', '.join(folders)}: not a session's jj workspace ({name or 'unreadable'}), left")
            continue
        if sid not in sessions and sid not in tasks:
            p.notes.append(f"{', '.join(folders)}: workspace of {sid}, no session or task lists it, left")
            continue
        recorded = ws_store.roots.get(name)
        if recorded is None or name not in live_names:
            # Left: provision() would take its .jj for a working copy; elsewhere a new one is made.
            p.notes.append(f"{', '.join(folders)}: workspace {name} is gone from the repository (a dead folder), left")
            continue
        live = [f for f in folders if _same(f, recorded)]
        if len(folders) > 1 and not live:
            p.notes.append(f"{', '.join(folders)}: all hold workspace {name}, none is where jj has it ({recorded}), left")
            continue
        src = (live or folders)[0]
        for other in folders:
            if other != src:
                p.notes.append(f"{other}: a stale copy of workspace {name} (it lives in {src}), left")
        if not _points_here(src, root):
            p.notes.append(f"{src}: its .jj/repo doesn't point at this repository, left")
            continue
        branch = sessions.get(sid) or branches.get(_slug_of(root, src) or "") or default_branch
        if not branch:
            p.notes.append(f"{src}: no branch known for {sid}, left")
            continue
        dst = os.path.join(root, "sessions", git_branch_slug(branch), sid)
        move = Move(sid, src, dst, register=branch if sid not in sessions else "")
        if src != dst:
            if os.path.lexists(dst):
                if os.path.isdir(dst) and not os.path.islink(dst) and _is_placeholder(dst):
                    move.clear_dst = True
                else:
                    p.notes.append(f"{src}: {dst} exists already, left")
                    continue
        elif _pointer_ok(dst, root) and _same(dst, recorded) and not move.register:
            continue  # in place, nothing to fix
        p.moves.append(move)

    if store is not None:
        p.records = [s for s in dict.fromkeys([*sessions, *tasks])
                     if any(store.exists(f"{k}/{s}") for k in LEGACY_RECORDS)]
    if any(k in state for k in OLD_STATE_KEYS) or any("path" in t for t in tasks.values()) or any(m.register for m in p.moves):
        p.state = new_state(state, {m.session_id: m.register for m in p.moves if m.register})
        if (state.get("ops") or {}) or (state.get("branch_ops") or {}):
            p.notes.append(f"operations cut short are dropped: {json.dumps({**(state.get('ops') or {}), **(state.get('branch_ops') or {})})}")
        if any((r or {}).get("decisions") for r in (state.get("reviews") or {}).values() if isinstance(r, dict)):
            p.notes.append("legacy review decisions are dropped (the old layout did not use them either)")
    return p


def new_state(state: dict, register: dict[str, str]) -> dict:
    """The state without the old keys; task entries without their path; register: sessions to add."""
    out = {k: v for k, v in state.items() if k not in OLD_STATE_KEYS}
    out["task_worktrees"] = {
        wt: {**{k: v for k, v in t.items() if k != "path"},
             "hidden": bool(t.get("hidden", True)), "withdrawn": bool(t.get("withdrawn"))}
        for wt, t in (state.get("task_worktrees") or {}).items() if isinstance(t, dict)}
    out["sessions"] = {**(state.get("sessions") or {}), **register}
    return out


# -- applying it -----------------------------------------------------------------------------------

def move_folders(p: Plan) -> None:
    """The plan's folder moves and placeholder removals (synchronous: file system only)."""
    ws_store = WorkspaceStore(os.path.join(p.root, "repo", ".jj", "repo")) if p.moves else None
    for m in p.moves:
        if m.src != m.dst:
            os.makedirs(os.path.dirname(m.dst), exist_ok=True)
            if m.clear_dst:
                shutil.rmtree(m.dst)
            os.rename(m.src, m.dst)
            logger.info("managed repository migration: moved %s to %s", m.src, m.dst)
        if not _pointer_ok(m.dst, p.root):
            write_pointer(m.dst, p.root)
        ws_store.set_root(_PREFIX + m.session_id, m.dst)
    for folder in p.placeholders:
        if _is_placeholder(folder):
            shutil.rmtree(folder, ignore_errors=True)


class _Entries(RootModel[list[dict]]):
    root: list[dict] = []


async def carry_records(store: IKVStorageEngine, session_id: str) -> None:
    """The session's records in older keys, into its worktree's state; those keys deleted."""
    legacy = {f"{k}/{session_id}": _Entries for k in LEGACY_RECORDS}
    key = worktree_key(session_id)
    async with store.lock({key: WorktreeStateData, **legacy}) as tx:
        state: WorktreeStateData = tx[key]
        old = {k.split("/", 1)[0]: [e for e in tx[k].root if isinstance(e, dict) and e.get("change_id")]
               for k in legacy}
        state.add_returned([i for i in old["returned"] if i.get("session_id")])
        if not state.drafts:
            state.drafts = [d for d in tx[f"review/{session_id}"].root if isinstance(d, dict)]
        state.add_dropped([*(e for e in old["delivered"] if e.get("state") == "dropped"), *old["dropped"]])
        for k in legacy:
            tx.delete(k)


async def migrate(root: str, store: IKVStorageEngine, dry_run: bool = False, force: bool = False) -> Optional[Plan]:
    """Migrate the storage folder root (its storage engine: store) when it holds anything of the
    old layout. Returns what was done (None: nothing to do, or marked done already; force: look
    anyway). Marks the folder done unless dry_run or blocked."""
    if not force and is_migrated(root):
        return None
    state = store.peek(KEY, RepositoryStateData).model_dump()
    if not needs_migration(root, state):
        if not dry_run:
            mark_migrated(root)
        return None
    p = await asyncio.to_thread(plan, root, state, store)
    for line in p.lines():
        logger.info("managed repository migration%s: %s", " (dry run)" if dry_run else "", line)
    if dry_run:
        return p
    if p.blocked:
        logger.warning("managed repository migration: %s not migrated: %s", root, p.blocked)
        return p
    await asyncio.to_thread(move_folders, p)
    for session_id in p.records:
        await carry_records(store, session_id)
    if p.state is not None:
        async with store.lock({KEY: RepositoryStateData}) as tx:
            tx[KEY] = RepositoryStateData.model_validate(p.state)
    mark_migrated(root)
    logger.info("managed repository migration: %s done", root)
    return p


def is_migrated(root: str) -> bool:
    """The folder is marked migrated to VERSION (or later)."""
    try:
        with open(os.path.join(root, MARKER)) as f:
            return int(f.read().strip() or 0) >= VERSION
    except (OSError, ValueError):
        return False


def mark_migrated(root: str) -> None:
    _write_atomic(os.path.join(root, MARKER), f"{VERSION}\n".encode())


def storage_folders(base: str) -> list[str]:
    """The storage folders under base (LOCAL_STORAGE_FOLDER) holding a managed repository."""
    return [d for d in _dirs(base) if os.path.isdir(os.path.join(d, "repo"))]


async def migrate_all(base: Optional[str] = None) -> None:
    """Migrate every managed repository's storage folder under base (default: the agent's
    LOCAL_STORAGE_FOLDER); run on the agent's start, before any repository is opened. A folder
    marked done is skipped; one that fails is logged and left for the next start."""
    from agent import settings
    from agent.app.repository.managed.state import storage_engine
    for root in storage_folders(base or settings.LOCAL_STORAGE_FOLDER):
        if is_migrated(root):
            continue
        try:
            async with _exclusive(root):  # another agent process starting meanwhile waits
                await migrate(root, storage_engine(root))
        except Exception:
            logger.exception("managed repository migration: %s failed, left for the next start", root)


class _exclusive:
    """An flock on <root>/.layout.lock, taken in a thread (it may wait for another process)."""

    def __init__(self, root: str) -> None:
        self.path = os.path.join(root, MARKER + ".lock")
        self.fd = -1

    async def __aenter__(self) -> None:
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        await asyncio.to_thread(fcntl.flock, self.fd, fcntl.LOCK_EX)

    async def __aexit__(self, *exc) -> None:
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)


# -- jj's records ----------------------------------------------------------------------------------

def workspace_name(folder: str) -> str:
    """The jj workspace a folder holds (from its .jj/working_copy/checkout); "" when unreadable."""
    try:
        with open(os.path.join(folder, ".jj", "working_copy", "checkout"), "rb") as f:
            data = f.read()
        return next((v.decode() for num, wt, v in _fields(data) if num == 3 and wt == 2), "")
    except (OSError, ValueError, IndexError, UnicodeDecodeError):
        return ""


def live_workspaces(repo: str) -> set[str]:
    """The repository's workspaces (forgotten ones stay in the workspace store: not these)."""
    from agent import settings
    env = {**os.environ, "PATH": "/usr/local/bin:" + os.environ.get("PATH", "/usr/bin:/bin")}
    out = subprocess.run([settings.JJ_BINARY, "--no-pager", "--color=never", "--ignore-working-copy", "-R", repo,
                          "workspace", "list", "-T", 'name ++ "\\n"'],
                         capture_output=True, text=True, check=True, timeout=60, env=env, cwd=repo).stdout
    return {line.strip() for line in out.splitlines() if line.strip()}


def write_pointer(folder: str, root: str) -> None:
    """The folder's .jj/repo: the repository's path, relative (as jj writes it)."""
    dot_jj = os.path.join(folder, ".jj")
    target = os.path.relpath(os.path.join(root, "repo", ".jj", "repo"), dot_jj)
    _write_atomic(os.path.join(dot_jj, "repo"), target.encode())


class WorkspaceStore:
    """The repository's record of its workspaces' folders (jj's simple_workspace_store: a
    protobuf, {repeated {1: name, 2: folder relative to .jj/repo}} as field 1)."""

    def __init__(self, repo_dir: str) -> None:
        self.repo_dir = repo_dir
        self.dir = os.path.join(repo_dir, "workspace_store")
        with open(os.path.join(self.dir, "type")) as f:
            kind = f.read().strip()
        if kind != "simple_workspace_store":
            raise ValueError(f"unknown workspace store {kind!r}")
        self.roots: dict[str, str] = {}
        for num, wt, entry in self._entries():
            if num == 1 and wt == 2:
                found = {n: v.decode() for n, w, v in _fields(entry) if w == 2}
                if 1 in found and 2 in found:
                    self.roots[found[1]] = os.path.normpath(os.path.join(repo_dir, found[2]))

    def set_root(self, name: str, folder: str) -> None:
        if name not in self.roots or _same(self.roots[name], folder):
            return
        rel = os.path.relpath(folder, self.repo_dir).encode()
        out = b""
        for num, wt, entry in self._entries():
            if num == 1 and wt == 2:
                fields = list(_fields(entry))
                if any(n == 1 and w == 2 and v.decode() == name for n, w, v in fields):
                    entry = b"".join(_field(n, w, rel if n == 2 and w == 2 else v) for n, w, v in fields)
            out += _field(num, wt, entry)
        _write_atomic(os.path.join(self.dir, "index"), out)
        self.roots[name] = os.path.normpath(folder)

    def _entries(self) -> list:
        try:
            with open(os.path.join(self.dir, "index"), "rb") as f:
                return list(_fields(f.read()))
        except FileNotFoundError:
            return []


def _varint(b: bytes, i: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        c = b[i]
        i += 1
        value |= (c & 0x7F) << shift
        shift += 7
        if not c & 0x80:
            return value, i


def _enc_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        c, n = n & 0x7F, n >> 7
        out.append(c | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _fields(b: bytes) -> Iterator[tuple[int, int, bytes]]:
    """A protobuf message's fields: (number, wire type, payload; a varint's raw bytes)."""
    i = 0
    while i < len(b):
        key, i = _varint(b, i)
        num, wt = key >> 3, key & 7
        if wt == 2:
            n, i = _varint(b, i)
            yield num, wt, b[i:i + n]
            i += n
        elif wt == 0:
            _, j = _varint(b, i)
            yield num, wt, b[i:j]
            i = j
        elif wt in (1, 5):
            n = 8 if wt == 1 else 4
            yield num, wt, b[i:i + n]
            i += n
        else:
            raise ValueError(f"protobuf wire type {wt}")


def _field(num: int, wt: int, payload: bytes) -> bytes:
    return _enc_varint(num << 3 | wt) + (_enc_varint(len(payload)) if wt == 2 else b"") + payload


# -- helpers -----------------------------------------------------------------------------------------

def _dirs(path: str) -> list[str]:
    try:
        return sorted(e.path for e in os.scandir(path) if e.is_dir(follow_symlinks=False))
    except OSError:
        return []


def _has_entries(path: str) -> bool:
    try:
        return any(True for _ in os.scandir(path))
    except OSError:
        return False


def _candidates(root: str) -> Iterator[tuple[str, int]]:
    for slug in _dirs(os.path.join(root, "sessions")):
        for folder in _dirs(slug):
            yield folder, 1
            if not os.path.isdir(os.path.join(folder, ".jj")):
                for inner in _dirs(folder):
                    yield inner, 2


def _slug_of(root: str, folder: str) -> Optional[str]:
    rel = os.path.relpath(folder, os.path.join(root, "sessions")).split(os.sep)
    return rel[0] if len(rel) > 1 and rel[0] != ".." else None


def _is_placeholder(folder: str) -> bool:
    """Holds nothing but placeholder notes (or nothing at all)."""
    try:
        return set(os.listdir(folder)) <= set(NOTES)
    except OSError:
        return False


def _same(a: str, b: str) -> bool:
    return os.path.normpath(a) == os.path.normpath(b)


def _pointer_target(folder: str) -> str:
    pointer = os.path.join(folder, ".jj", "repo")
    if os.path.isdir(pointer):
        raise ValueError("holds its own repository")
    with open(pointer) as f:
        return os.path.normpath(os.path.join(os.path.dirname(pointer), f.read().strip()))


def _pointer_ok(folder: str, root: str) -> bool:
    try:
        return os.path.realpath(_pointer_target(folder)) == os.path.realpath(os.path.join(root, "repo", ".jj", "repo"))
    except (OSError, ValueError):
        return False


def _points_here(folder: str, root: str) -> bool:
    """The folder's .jj/repo points at this repository; or, relative, at a repo/.jj/repo from
    another depth (a run cut short moved the folder before rewriting it)."""
    if _pointer_ok(folder, root):
        return True
    try:
        with open(os.path.join(folder, ".jj", "repo")) as f:
            target = f.read().strip()
    except OSError:
        return False
    parts = target.split("/")
    return not os.path.isabs(target) and parts[-3:] == ["repo", ".jj", "repo"] and set(parts[:-3]) == {".."}


def _write_atomic(path: str, data: bytes) -> None:
    tmp = path + ".migrating"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate a managed repository's storage folder to the current layout.")
    parser.add_argument("root", help="the storage folder (<local_storage>/<hash>)")
    parser.add_argument("--apply", action="store_true", help="do it (the agent must be stopped); without: print the plan")
    parser.add_argument("--force", action="store_true", help="also when the folder is marked migrated already")
    args = parser.parse_args()
    from agent.app.repository.managed.state import storage_engine
    root = os.path.realpath(args.root)

    async def run() -> None:
        if not args.force and is_migrated(root):
            print("migrated already (--force: look anyway)")
            return
        p = await migrate(root, storage_engine(root), dry_run=not args.apply, force=args.force)
        if p is None:
            print("nothing to migrate")
            return
        print("\n".join(p.lines()) or "nothing to change")
        if not args.apply and p.state is not None:
            print(json.dumps(p.state, indent=1))
    asyncio.run(run())


if __name__ == "__main__":
    main()
