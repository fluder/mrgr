"""Descriptor of one jj-managed repository: the graph, its branch workspaces (which open the
agents' worktrees)."""
from __future__ import annotations

import asyncio
import contextlib
import os
import shlex
import subprocess
from typing import Awaitable, Callable, Optional

from agent.log import git as logger
from agent.shared.interfaces.managed_repository_engine import IManagedRepositoryDescriptor, IRepositoryExchange
from agent.shared.types.repository import ChangeType, RemoteCheckError, RepositoryFile

from .cli import JJError, JJManager, commit, change, bookmark, remote_bookmark, toml, working_copy
from .cache import LRUCache
from .exchange import display_address, ssh_command
from .queue import run_on

from .base import (
    _INDEX_PREFIX,
    _LEGACY_HANDED_PREFIX,
    _OWN_PREFIXES,
    _slug,
)
from .workspace import JJManagedRepositoryWorkspaceDescriptor

_TRIAL_CACHE_SIZE = 64
_BROKEN_CACHE_SIZE = 4096
_FILES_CACHE_SIZE = 8
_BEHIND_CACHE_SIZE = 64


def _git_dir(root: str) -> str:
    store = os.path.join(root, ".jj", "repo", "store")
    try:
        with open(os.path.join(store, "git_target")) as f:
            target = f.read().strip()
        return os.path.normpath(os.path.join(store, target))
    except OSError:
        return os.path.join(store, "git")


def _key_path(command: str) -> Optional[str]:
    """The private key an ssh command uses."""
    tokens = shlex.split(command)
    for i, tok in enumerate(tokens):
        if tok == "-i":
            return tokens[i + 1] if i + 1 < len(tokens) else None
        if tok.startswith("-i") and len(tok) > 2:
            return tok[2:]
    return None


def read_remote(root: str) -> tuple[Optional[str], Optional[str]]:
    """(address of origin as it is stored, path of the private key) from the git config of the
    repository at root, which need not be open. Raises when it can't be read."""
    done = subprocess.run(
        ["git", "config", "--file", os.path.join(_git_dir(root), "config"), "-z",
         "--get-regexp", r"^(remote\.origin\.url|core\.sshcommand)$"],
        capture_output=True, stdin=subprocess.DEVNULL, timeout=10)
    if done.returncode not in (0, 1) or done.stderr or not os.path.isfile(os.path.join(_git_dir(root), "config")):
        raise RuntimeError(f"the git config of {root} can't be read")
    found = dict(e.split("\n", 1) for e in done.stdout.decode(errors="replace").split("\0") if "\n" in e)
    return found.get("remote.origin.url") or None, _key_path(found.get("core.sshcommand", ""))


class JJManagedRepositoryDescriptor(IManagedRepositoryDescriptor):
    def __init__(self, root: str, exchange: IRepositoryExchange) -> None:
        self.root = root
        self.exchange = exchange
        self.jj = JJManager(root)  # repository-wide commands (graph only, no working copy)
        # Shared by every branch and session descriptor of this repo (a project open /
        # branch select makes a new one). trial_cache: session list_commits(with_conflicts)
        # results, ("chain", session, branch working-copy commit, chain commits) -> {change id: files}.
        # broken_cache: _broken_files results, commit id -> files.
        # files_cache: tracked files of an overlay commit as a folder index, commit id -> index.
        self.trial_cache: LRUCache[tuple, dict[str, list[str]]] = LRUCache(_TRIAL_CACHE_SIZE)
        self.broken_cache: LRUCache[str, list[str]] = LRUCache(_BROKEN_CACHE_SIZE)
        self.files_cache: LRUCache[str, dict[str, list[tuple[str, bool]]]] = LRUCache(_FILES_CACHE_SIZE)
        # behind_cache: files a worktree is behind its branch by, (base commit id, branch
        # working-copy commit id) -> diff_summary().
        self.behind_cache: LRUCache[tuple[str, str], list[tuple[ChangeType, str]]] = LRUCache(_BEHIND_CACHE_SIZE)
        # One descriptor per branch workspace (it owns the workspace's write queue, and its
        # worktrees theirs).
        self._workspaces: dict[str, JJManagedRepositoryWorkspaceDescriptor] = {}
        self._fetches: dict[str, asyncio.Future] = {}  # remote -> the fetch running now
        self._creating: set[str] = set()  # branches create_branch() is creating now
        self._remote_lock = asyncio.Lock()  # one change of the remote at a time
        self._origin_lock = asyncio.Lock()  # origin is replaced, or a branch folder is made from it
        self._remote_changes: set[asyncio.Future] = set()  # running ones (kept: the loop holds tasks weakly)

    async def fetch(self, remote: str = "origin") -> None:
        """Takes no write queue (a slow network call). A tracked branch bookmark the fetch moves
        while a local write moved it too (or did before) ends up conflicted: repaired right after,
        for every branch whose queue is free (a busy one is repaired by its write). One fetch per
        remote at a time (two would fight over git refs): a caller arriving meanwhile shares it."""
        running = self._fetches.get(remote)
        if running is None:
            running = self._fetches[remote] = asyncio.ensure_future(self._fetch(remote))
            running.add_done_callback(lambda f: self._fetches.pop(remote, None) if self._fetches.get(remote) is f else None)
        await asyncio.shield(running)

    async def list_branches(self) -> list[str]:
        names = []
        for n in await self.jj.bookmarks(all_remotes=True):
            if n.startswith(_OWN_PREFIXES) or n == "HEAD" or n in names:
                continue
            names.append(n)
        return names

    async def list_commit_files(self, commit_id: str, folder: str = "") -> list[RepositoryFile]:
        """Direct children of a folder ("" = root) in a commit, sorted by name."""
        folder = folder.strip("/")
        folder = "" if folder == "." else folder
        return [RepositoryFile(path=f"{folder}/{name}" if folder else name, is_dir=is_dir)
                for name, is_dir in (await self._folder_index(commit_id)).get(folder, [])]

    async def default_branch(self) -> str:
        return await self.exchange.default_branch(self)

    async def get_branch(self, branch: str, path: str) -> JJManagedRepositoryWorkspaceDescriptor:
        ws = self._workspaces.get(branch)
        if ws is None or ws.path != path:  # new, or its folder moved (the queue stays)
            ws = self._workspaces[branch] = JJManagedRepositoryWorkspaceDescriptor(self, branch, path, previous=ws)
        if not ws.created or not os.path.isdir(os.path.join(path, ".jj")):
            async def create() -> None:
                async with self._origin_lock:
                    await self._create_branch_folder(ws)
            await ws.queue.run(create)
        return ws

    async def get_ssh_key(self) -> Optional[str]:
        try:
            out = await self._git("config", "--get", "core.sshCommand")
        except RuntimeError:
            return None
        return _key_path(out.strip())

    async def get_remote(self) -> Optional[str]:
        try:
            url, _ = await asyncio.to_thread(read_remote, self.root)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            return None
        return display_address(url) if url else None

    async def file_at(self, commit_id: str, path: str) -> tuple[str, bool]:
        """(content, exists) of a file in a commit; a missing file is ("", False). A failed
        read (timeout, jj error) raises: its "" would not be the real content."""
        index = await self._folder_index(commit_id)
        folder, _, name = path.rpartition("/")
        if (name, False) not in index.get(folder, []):
            return "", False
        return await self.jj.file_show(commit(commit_id), path), True

    async def create_branch(self, name: str, from_branch: str) -> None:
        # A name being created by another call is taken (checked and set without a pause).
        if name in self._creating:
            raise ValueError(f"branch {name!r} already exists")
        self._creating.add(name)
        try:
            if await self._local_bookmark_exists(name):
                raise ValueError(f"branch {name!r} already exists")
            # From the source branch's real base (its index parent) when it has a workspace.
            index = bookmark(_INDEX_PREFIX + _slug(from_branch))
            await self.jj.bookmark_create(name, f"coalesce(present({index})-, {bookmark(from_branch)})")
        finally:
            self._creating.discard(name)

    async def op_id(self) -> str:
        return await self.jj.op_head()

    async def has_identity(self) -> bool:
        return bool(await self._config_get("user.name")) and bool(await self._config_get("user.email"))

    async def set_identity(self, name: str, email: str) -> None:
        await self.jj.config_set("user.name", name)
        await self.jj.config_set("user.email", email)

    async def use_ssh_key(self, key_path: str) -> None:
        await self._git("config", "core.sshCommand", ssh_command(key_path))

    async def set_remote(self, url: str, key_path: Optional[str]) -> None:
        await self._change_remote(lambda: self._set_remote(url.strip(), key_path))

    async def remove_remote(self) -> None:
        async def remove() -> None:
            old_url, key_path = await asyncio.to_thread(read_remote, self.root)
            if old_url:
                await self._write_remote(None, key_path, None)
        await self._change_remote(remove)

    async def _fetch(self, remote: str) -> None:
        await self.exchange.fetch(self, remote)
        for name in await self.jj.conflicted_bookmarks():
            # Only on an idle queue: a busy one's job repairs it (see the workspace's writes).
            ws = self._workspaces.get(name)
            if ws is None:
                await self._repair_branch_bookmark(name)  # no descriptor: nothing writes to it
            else:
                await ws.queue.run_if_idle(lambda n=name: self._repair_branch_bookmark(n))

    async def _change_remote(self, change: Callable[[], Awaitable[None]]) -> None:
        async def run() -> None:
            async with self._remote_lock:
                await change()
        running = asyncio.ensure_future(run())
        self._remote_changes.add(running)
        running.add_done_callback(self._remote_changes.discard)
        await asyncio.shield(running)  # a page that is closed meanwhile doesn't stop it half way

    async def _set_remote(self, url: str, key_path: Optional[str]) -> None:
        old_url, _ = await asyncio.to_thread(read_remote, self.root)
        if not url or (old_url and url in (old_url, display_address(old_url))):
            if old_url:  # the history of the present remote is not in question, only the key
                await self.exchange.check(self, old_url, key_path, history=False)
            await self._write_ssh_key(key_path)
            return
        if os.path.isdir(url):
            url = os.path.abspath(url)
        head = await self.exchange.check(self, url, key_path)
        await self._write_remote(url, key_path, head)

    async def _write_remote(self, url: Optional[str], key_path: Optional[str], head: Optional[str]) -> None:
        """Replace origin (url None: remove it) and the key. Runs on the queues of all branches (no
        push or pull meanwhile) and in the place of a fetch (one that arrives waits for it)."""
        async def write() -> None:
            while running := self._fetches.get("origin"):
                await asyncio.wait([running])
            place = self._fetches["origin"] = asyncio.get_running_loop().create_future()
            try:
                async with self._origin_lock:
                    await self._replace_origin(url, key_path, head)
            finally:
                if self._fetches.get("origin") is place:
                    del self._fetches["origin"]
                place.set_result(None)
        await run_on([ws.queue for ws in self._workspaces.values()], write)

    async def _replace_origin(self, url: Optional[str], key_path: Optional[str], head: Optional[str]) -> None:
        old_url, old_key = await asyncio.to_thread(read_remote, self.root)
        old_head = await self.default_branch()
        op = await self.jj.op_head()
        ours = {name: ids for name, remote, ids in await self.jj.bookmark_targets()
                if not remote and not name.startswith(_OWN_PREFIXES)}
        try:
            await self._write_ssh_key(key_path)
            await self._write_origin(old_url, url, head or old_head)
            if url:
                await self._fetch("origin")
                targets = await self.jj.bookmark_targets()
                there = {name for name, remote, _ in targets if remote == "origin"}
                for name, remote, _ in targets:
                    if not remote and name in there:  # the new remote's branches start untracked
                        await self.jj.bookmark_track(remote_bookmark(name, "origin"))
                for name in await self.jj.conflicted_bookmarks():
                    await self._repair_branch_bookmark(name)
                for name in await self.jj.conflicted_bookmarks():  # never opened: no index to go by
                    if len(ours.get(name, [])) == 1:
                        await self.jj.bookmark_set(name, commit(ours[name][0]))
        except BaseException as e:
            try:
                await self._put_branches_back(ours)
                await self._write_ssh_key(old_key)
                await self._write_origin((await asyncio.to_thread(read_remote, self.root))[0], old_url, old_head)
                await self.jj.restore_remote_bookmarks(op)
            except Exception as again:
                with contextlib.suppress(Exception):  # without it, setting the remote again does all of it
                    await self.jj.git_remote_remove("origin")
                logger.error("jj: putting the remote of %s back failed: %s", self.root, type(again).__name__)
                raise RuntimeError("Saving failed, and the old remote could not be put back. Set the remote again.") from None
            if not isinstance(e, Exception):
                raise
            logger.warning("jj: changing the remote of %s failed, the old one is back: %s", self.root, type(e).__name__)
            raise RemoteCheckError(reason="other", message="The remote could not be saved. Nothing was changed.") from None

    async def _put_branches_back(self, ours: dict[str, list[str]]) -> None:
        """Local branches the new remote's fetch or tracking moved go back; one moved by anything else stays."""
        now = await self.jj.bookmark_targets()
        there = {name: ids for name, remote, ids in now if remote == "origin"}
        for name, remote, ids in now:
            was = ours.get(name, [])
            if not remote and len(was) == 1 and ids != was and set(ids) <= {*was, *there.get(name, [])}:
                await self.jj.bookmark_set(name, commit(was[0]))

    async def _write_origin(self, old_url: Optional[str], url: Optional[str], head: str) -> None:
        # remove + add, not set-url: a fetch after set-url deletes the local branches the new remote lacks.
        if old_url:
            await self.jj.git_remote_remove("origin")
        if url:
            # jj's errors quote its arguments: it gets the address without the login, git the real one.
            await self.jj.git_remote_add("origin", display_address(url))
            await self._git("config", "remote.origin.url", url)
        await self.jj.config_set('revset-aliases."trunk()"', toml(f"present({remote_bookmark(head, 'origin')})"))

    async def _write_ssh_key(self, key_path: Optional[str]) -> None:
        if key_path:
            await self.use_ssh_key(key_path)
        elif await self.get_ssh_key():
            await self._git("config", "--unset-all", "core.sshCommand")

    async def _repair_branch_bookmark(self, branch: str) -> None:
        """A conflicted branch bookmark is put back where commit / pull / push keep it: the
        index's parent (only for a branch with an index). Ahead / behind are counted from the
        remote bookmark: nothing visible changes. Run inside a job on the branch's queue."""
        index = _INDEX_PREFIX + _slug(branch)
        if branch in await self.jj.conflicted_bookmarks() and await self._local_bookmark_exists(index):
            logger.info("jj: branch bookmark %s was conflicted (moved by a fetch and a local write): reset to its index's parent", branch)
            await self.jj.bookmark_set(branch, f"{bookmark(index)}-")

    async def _create_branch_folder(self, ws: JJManagedRepositoryWorkspaceDescriptor) -> None:
        """The branch's folder and index, where missing (a job on the branch's queue)."""
        branch, path = ws.branch, ws.path
        slug = _slug(branch)
        index = _INDEX_PREFIX + slug
        if not os.path.isdir(os.path.join(path, ".jj")):
            await self._ensure_local_bookmark(branch)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            try:
                await self.jj.workspace_forget(f"b-{slug}")
            except JJError:
                pass
            await self.jj.workspace_add(f"b-{slug}", bookmark(branch), path, cwd=self.root)
        if not await self._local_bookmark_exists(index):
            # Index sits between the branch and everything pending on it.
            workspace_jj = JJManager(path)
            created = await workspace_jj.new(insert_before=working_copy(f"b-{slug}"), edit=False, wc=True)
            if not created:
                raise RuntimeError("jj did not report the new index commit")
            await workspace_jj.bookmark_create(index, change(created), wc=True)
        ws.created = True

    async def _folder_index(self, commit_id: str) -> dict[str, list[tuple[str, bool]]]:
        """Tracked files of a commit as a folder index ("" = root -> its direct children
        (name, is_dir)). One `jj file list` per commit, memoized by commit id."""
        index = self.files_cache.get(commit_id)
        if index is not None:
            return index
        children: dict[str, dict[str, bool]] = {"": {}}
        for path in await self.jj.file_list(commit(commit_id)):
            if not path:
                continue
            parts = path.split("/")
            folder = ""
            for i, name in enumerate(parts):
                is_dir = i < len(parts) - 1
                children.setdefault(folder, {})[name] = is_dir or children.get(folder, {}).get(name, False)
                folder = f"{folder}/{name}" if folder else name
        index = {folder: sorted(entries.items()) for folder, entries in children.items()}
        self.files_cache.put(commit_id, index)
        return index

    async def _drop_legacy_bookmarks(self) -> None:
        """Repos written before hand-in state left the repository kept a bookmark
        mrgr-handed-<session> per session: delete them (nothing reads them)."""
        legacy = [n for n in await self.jj.bookmarks() if n.startswith(_LEGACY_HANDED_PREFIX)]
        if legacy:
            await self.jj.bookmark_delete(*legacy)

    def _git_dir(self) -> str:
        return _git_dir(self.root)

    async def _git(self, *args: str) -> str:
        proc = await asyncio.create_subprocess_exec(
            "git", f"--git-dir={self._git_dir()}", *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL,
        )
        out, err = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(err.decode(errors="replace").strip())
        return out.decode(errors="replace")

    async def _local_bookmark_exists(self, name: str) -> bool:
        return name in await self.jj.bookmarks([name])

    async def _ensure_local_bookmark(self, branch: str) -> None:
        if await self._local_bookmark_exists(branch):
            return
        if not await self.jj.bookmarks(all_remotes=True):
            # Empty remote (nothing to track yet): start the branch at the root commit;
            # the first push creates it on the remote.
            await self.jj.bookmark_create(branch, "root()")
            return
        try:
            await self.jj.bookmark_track(f"{branch}@origin")
        except JJError as e:
            raise ValueError(f"branch {branch!r} not found locally or in remote") from e
        if not await self._local_bookmark_exists(branch):
            raise ValueError(f"branch {branch!r} not found locally or in remote")

    async def _config_get(self, key: str) -> str:
        try:
            return await self.jj.config_get(key)
        except JJError:
            return ""
