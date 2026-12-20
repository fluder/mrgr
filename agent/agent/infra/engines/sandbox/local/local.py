"""Implementation of ISandboxEngine backed by the local filesystem."""
from __future__ import annotations

import asyncio
import os
import shutil
from typing import AsyncGenerator

import watchfiles

from agent.infra.logging import status_log

from agent.shared.interfaces.sandbox_engine import ISandboxEngine
from agent.utils import safe_abs_path, scan_dir_entries

from agent.log import watch as logger

# Directories pruned from recursive watches. Linux inotify has no native
# recursion: watchfiles registers one kernel watch per directory, so recursively
# watching a tree with node_modules can exhaust fs.inotify.max_user_watches on
# its own. watchfiles' DefaultFilter only drops *events* from these dirs — it
# still watches every one — so we prune at registration time, the way an editor's
# files.watcherExclude does. Kept roughly in sync with DefaultFilter.ignore_dirs.
_WATCH_EXCLUDE_DIRS = frozenset({
    ".git", ".jj", ".hg", ".svn", "node_modules",
    ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox", ".hypothesis", ".idea",
    "dist", "build", ".next", ".nuxt", ".svelte-kit", "target",
})


def _collect_watch_dirs(root: str) -> list[str]:
    """Every directory under *root* (inclusive), skipping excluded subtrees."""
    dirs: list[str] = []
    for dirpath, dirnames, _ in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _WATCH_EXCLUDE_DIRS]
        dirs.append(dirpath)
    return dirs


def _has_new_dir(changes: set) -> bool:
    """True if a (non-excluded) directory was just created — we must re-walk to
    watch it, since non-recursive watches don't auto-extend to new subdirs."""
    return any(c is watchfiles.Change.added and os.path.isdir(p) for c, p in changes)


class LocalSandboxEngine(ISandboxEngine):
    def __init__(self, cwd: str) -> None:
        self.cwd = cwd

    async def read_file(self, path: str, max_size: int | None = None, bytes: bool = False) -> str | bytes:
        def _read() -> str | bytes:
            abs_path = safe_abs_path(self.cwd, path)
            if bytes:
                f = open(abs_path, "rb")
            else:
                f = open(abs_path, "r", encoding="utf-8", errors="replace")
            with f:
                data = f.read(-1 if max_size is None else max_size)
                if max_size is not None:
                    size = os.fstat(f.fileno()).st_size
                    if size > max_size:
                        raise ValueError(f"File too large: {path} ({size} bytes, max {max_size})")
                return data
        return await asyncio.to_thread(_read)

    async def write_file(self, path: str, content: str) -> None:
        def _write() -> None:
            abs_path = safe_abs_path(self.cwd, path)
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, "w", encoding="utf-8") as f:
                f.write(content)
        await asyncio.to_thread(_write)

    async def remove_file(self, path: str) -> None:
        await asyncio.to_thread(os.remove, safe_abs_path(self.cwd, path))

    async def remove_dir(self, path: str) -> None:
        def _remove() -> None:
            abs_path = safe_abs_path(self.cwd, path)
            root = os.path.normpath(self.cwd)
            if abs_path == root:
                raise PermissionError("cannot delete the root folder")
            # A symlinked folder (or a path through one) could point outside the root:
            # refuse it; the link itself is a file in the tree and is deleted as a file.
            if os.path.islink(abs_path):
                raise ValueError(f"{path!r} is a link, not a folder")
            self._check_real_inside(abs_path, path)
            if not os.path.isdir(abs_path):
                raise NotADirectoryError(f"{path!r} is not a folder")
            # rmtree unlinks symlinks inside the tree, it never follows them.
            shutil.rmtree(abs_path)
        await asyncio.to_thread(_remove)

    async def move_path(self, src: str, dst: str) -> None:
        def _move() -> None:
            abs_src = safe_abs_path(self.cwd, src)
            abs_dst = safe_abs_path(self.cwd, dst)
            root = os.path.normpath(self.cwd)
            if abs_src == root or abs_dst == root:
                raise PermissionError("cannot rename the root folder")
            if abs_src == abs_dst:
                return
            if os.path.dirname(abs_src) != os.path.dirname(abs_dst):
                raise ValueError(f"rename must stay in the same folder: {src!r} -> {dst!r}")
            # The folder holding both names must not resolve (through a symlink) outside the root;
            # src itself may be a link: os.rename renames the link, not its target.
            parent = os.path.dirname(abs_src)
            if parent != os.path.normpath(self.cwd):
                self._check_real_inside(parent, src)
            if not os.path.lexists(abs_src):
                raise FileNotFoundError(f"{src!r} does not exist")
            if os.path.lexists(abs_dst):
                raise FileExistsError(f"{dst!r} already exists")
            os.rename(abs_src, abs_dst)
        await asyncio.to_thread(_move)

    async def make_dir(self, path: str) -> None:
        def _make() -> None:
            abs_path = safe_abs_path(self.cwd, path)
            if abs_path == os.path.normpath(self.cwd):
                raise FileExistsError("the root folder already exists")
            if os.path.lexists(abs_path):
                raise FileExistsError(f"{path!r} already exists")
            # realpath resolves the existing part of the path: refuse a parent that is a
            # symlink leading outside the root.
            self._check_real_inside(abs_path, path)
            os.makedirs(abs_path)
        await asyncio.to_thread(_make)

    async def list_dir(self, path: str = "") -> list[dict]:
        return await asyncio.to_thread(scan_dir_entries, self.cwd, path)

    async def watch_path(self, path: str, *, recursive: bool = False) -> AsyncGenerator[None, None]:
        abs_path = safe_abs_path(self.cwd, path)
        kind = "tree" if recursive else "path"
        status_log.watchers[kind] += 1  # live watch loops (status line); ends when the generator is closed
        try:
            while True:
                try:
                    if recursive:
                        # inotify can't recurse; enumerate the pruned tree ourselves and
                        # watch each dir non-recursively so excluded subtrees (node_modules,
                        # .git, ...) never get a watch and can't blow the inotify limit.
                        targets = await asyncio.to_thread(_collect_watch_dirs, abs_path)
                        if not targets:
                            raise FileNotFoundError(abs_path)
                        async for changes in watchfiles.awatch(*targets, recursive=False, debounce=1600):
                            yield
                            # A new source directory appeared — restart to add a watch for it.
                            if _has_new_dir(changes):
                                break
                    else:
                        if os.path.isfile(abs_path):
                            # Watch the parent directory instead of the file inode so that
                            # git's atomic rename (checkout/merge/stash) appears as IN_MOVED_TO
                            # on the directory rather than IN_DELETE_SELF on the file, keeping
                            # the watch alive across inode replacements.
                            watch_target = os.path.dirname(abs_path)
                            watch_filter = lambda _, p: p == abs_path  # noqa: E731
                        else:
                            # Directory: watch it directly for changes to its contents.
                            watch_target = abs_path
                            watch_filter = None
                        async for _ in watchfiles.awatch(
                            watch_target,
                            recursive=False,
                            debounce=150,
                            watch_filter=watch_filter,
                        ):
                            yield
                except asyncio.CancelledError:
                    raise
                except FileNotFoundError:
                    logger.warning("watch_path: path not found, stopping watch: %s", abs_path)
                    return
                except Exception:
                    logger.exception("watch_path: failed watching %s, retrying in 1s", abs_path)
                    status_log.watchers["failing"] += 1
                    try:
                        await asyncio.sleep(1)
                    finally:
                        status_log.watchers["failing"] -= 1
        finally:
            status_log.watchers[kind] -= 1

    def _check_real_inside(self, abs_path: str, path: str) -> None:
        """Raise PermissionError if `abs_path`, with symlinks resolved, is not under the root."""
        real_root = os.path.realpath(self.cwd)
        if not os.path.realpath(abs_path).startswith(real_root + os.sep):
            raise PermissionError(f"path {path!r} is outside {self.cwd!r}")
