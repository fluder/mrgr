"""The managed repository: the entry point for opening it and the shared singleton that holds
all its state across browser sessions and CLI connections (one per storage folder in the process).

Layout under the project's storage folder:
    repo/                          the managed repo (internal; never edited directly)
    branches/<slug>/               the user's working copy of a branch
    sessions/<slug>/<session_id>/  an agent session's or team task's isolated workspace
    state.json                     last selected branch, sessions, team tasks (state.py)
    worktree/<session_id>.json     a worktree's status, the user's operation on it, and its
                                   changeset's records: returned changes, the user's draft
                                   decisions, dropped changes (state.py)
    workspace/<slug>.json          a branch workspace's own state
"""
from __future__ import annotations

import asyncio
import os
import weakref
from typing import TYPE_CHECKING, Callable, Iterable, Optional, TypeVar

from agent.shared.interfaces.kv_storage_engine import BusyError, IKVStorageEngine
from agent.shared.interfaces.managed_repository_engine import (
    IManagedRepositoryWorkspaceDescriptor,
    IManagedRepositoryDescriptor,
    IManagedRepositoryEngine,
    IManagedRepositoryWorktreeDescriptor,
)
from agent.utils.git import git_branch_slug
from agent.log import git as logger

from .state import (IDLE, KEY, USER_OPS, RepositoryStateData, WorktreeStateData,
                    storage_engine, worktree_key)

if TYPE_CHECKING:
    from .managed_repository_session import ManagedRepositorySession
    from .managed_repository_workspace import ManagedRepositoryWorkspace
    from .managed_repository_worktree import ManagedRepositoryWorktree

T = TypeVar("T")

class ManagedRepository:
    _instances: dict[str, "ManagedRepository"] = {}

    def __init__(self, root: str, url: str, engine: IManagedRepositoryEngine,
                 handle: IManagedRepositoryDescriptor) -> None:
        self.root = root
        self.url = url
        self.engine = engine
        self.desc = handle
        self.store: IKVStorageEngine = storage_engine(root)
        self._worktrees: dict[str, "ManagedRepositoryWorktree"] = {}
        self._workspaces: dict[str, "ManagedRepositoryWorkspace"] = {}
        self._creating: dict[str, asyncio.Task] = {}
        self._started = False
        # The open sessions by id(): they all show the remote, the key and the branches.
        self._sessions: "weakref.WeakValueDictionary[int, ManagedRepositorySession]" = weakref.WeakValueDictionary()

    @classmethod
    async def prepare_empty(cls, url: str, engine: IManagedRepositoryEngine, create: bool = False) -> None:
        """Make sure the repository of an empty project is there before anything of the project is
        loaded: made when create, else a missing one raises and leaves no folder behind."""
        from agent.infra.engines.sandbox import get_local_storage_sandbox_engine
        await engine.open(get_local_storage_sandbox_engine(url, "repo").cwd, url, create=create)

    @classmethod
    async def open(
        cls, url: str, engine: IManagedRepositoryEngine,
        branch: Optional[str] = None, ssh_key: Optional[str] = None,
    ) -> "ManagedRepositorySession":
        """Open the managed repository for url (importing it on first use) and return a session
        on it. ssh_key: name from the keys catalog, used only on a first import."""
        from .managed_repository_session import ManagedRepositorySession
        from agent.infra.engines.sandbox import get_local_storage_sandbox_engine
        root = get_local_storage_sandbox_engine(url, "").cwd.rstrip("/")
        repo_root = os.path.join(root, "repo")
        os.makedirs(root, exist_ok=True)
        key_path = None
        if ssh_key:
            from agent.app import ssh_keys_catalog as ssh_keys_module
            try:
                key_path = await ssh_keys_module.ssh_keys_catalog.get_key_path(ssh_key)
            except (ValueError, FileNotFoundError) as e:
                logger.warning("managed_repository: ssh key %r not usable: %s", ssh_key, e)
        handle = await engine.open(repo_root, url, key_path)
        key = os.path.realpath(root)
        repo = cls._instances.get(key)
        if repo is None:
            repo = cls._instances[key] = cls(root, url, engine, handle)
        if not repo._started:
            repo._started = True
            await repo.recover()
        branches = await repo.list_branches()
        session = ManagedRepositorySession(repo, branches)
        if branch is None:
            branch = repo.state().branch
        if not branch or branch not in branches:
            branch = await repo.default_branch()
        repo._sessions[id(session)] = session
        await repo.show_remote()
        workspace = await repo.workspace(branch)
        session.workspace = workspace
        session.sandbox = workspace.get_sandbox()
        if repo.state().branch != branch:
            await repo.edit_state(lambda s: setattr(s, "branch", branch))

        async def loaded() -> None:
            if workspace.name not in session.branches:
                session.branches = await repo.list_branches()
        workspace._start_loading(fetch=False, on_loaded=loaded)
        return session

    @staticmethod
    async def remotes(urls: list[str], engine: IManagedRepositoryEngine) -> dict[str, dict[str, Optional[str]]]:
        """The present remote (for display) and the name of the key of the projects imported from
        urls, without opening them. One that has no repository here, or an unreadable one, is left out."""
        from agent.infra.engines.sandbox import get_local_storage_sandbox_engine

        def read() -> dict[str, dict[str, Optional[str]]]:
            result = {}
            for url in dict.fromkeys(urls):
                found = engine.read_remote(get_local_storage_sandbox_engine(url, "repo").cwd)
                if found is not None:
                    remote_url, key_path = found
                    result[url] = {"remote_url": remote_url, "active_key": os.path.basename(key_path) if key_path else None}
            return result
        return await asyncio.to_thread(read)

    @staticmethod
    async def has_local_work(url: str, engine: IManagedRepositoryEngine) -> bool:
        """Whether the project of url was here before with changes that are not on its remote."""
        from agent.infra.engines.sandbox import get_local_storage_sandbox_engine
        return await engine.has_local_work(get_local_storage_sandbox_engine(url, "repo").cwd)

    async def list_branches(self) -> list[str]:
        return await self.desc.list_branches()

    async def default_branch(self) -> str:
        return await self.desc.default_branch()

    async def create_branch(self, name: str, source: str) -> None:
        await self.desc.create_branch(name, source)

    async def create_task_worktree(self, branch: str, wt_id: str) -> "ManagedRepositoryWorktree":
        """The task's worktree in its branch folder (provisioned; hidden from the Review until delivered)."""
        await self.edit_state(lambda s: s.set_task(wt_id))
        return await self.provisioned_worktree(branch, wt_id)

    async def use_ssh_key(self, key_path: str) -> None:
        await self.desc.use_ssh_key(key_path)

    async def set_remote(self, url: str, key_path: Optional[str]) -> None:
        try:
            await self.desc.set_remote(url, key_path)
        finally:  # also after an error: the pages show what is there
            await self._remote_changed()

    async def remove_remote(self) -> None:
        try:
            await self.desc.remove_remote()
        finally:
            await self._remote_changed()

    async def show_remote(self) -> None:
        """The remote and the key as they are now, in every open session."""
        remote_url, key_path = await self.desc.get_remote(), await self.desc.get_ssh_key()
        for session in list(self._sessions.values()):
            session.remote_url = remote_url
            session.active_key = os.path.basename(key_path) if key_path else None

    def state(self) -> RepositoryStateData:
        """The index as last saved (no lock)."""
        return self.store.peek(KEY, RepositoryStateData)

    async def edit_state(self, fn: Callable[[RepositoryStateData], T]) -> T:
        """fn(state) in a short lock of the index."""
        async with self.store.lock({KEY: RepositoryStateData}) as tx:
            return fn(tx[KEY])

    def branch_sessions(self, branch: str) -> list[str]:
        """Sessions of branch (open, and closed ones still listed). Team task worktrees appear
        only once delivered."""
        state = self.state()
        hidden = state.hidden_tasks()
        return [s for s, b in state.sessions.items() if b == branch and s not in hidden]

    def branch_path(self, branch: str) -> str:
        return os.path.join(self.root, "branches", git_branch_slug(branch))

    def peek_worktree(self, session_id: str) -> WorktreeStateData:
        """A worktree's own state: its object's when it is loaded, else as last saved."""
        loaded = self._worktrees.get(session_id)
        if loaded is not None:
            return loaded.state
        return self.store.peek(worktree_key(session_id), WorktreeStateData)

    def session_path(self, branch: str, session_id: str) -> str:
        return os.path.join(self.root, "sessions", git_branch_slug(branch), session_id)

    def check_task_folder(self, path: str) -> None:
        """A task worktree is a folder its holder's agent writes: its .jj/repo pointer must still
        point at this repository before mrgr runs jj in it."""
        pointer = os.path.join(path, ".jj", "repo")
        if not os.path.exists(pointer):
            return
        expected = os.path.realpath(os.path.join(self.root, "repo", ".jj", "repo"))
        try:
            if os.path.isdir(pointer) and not os.path.islink(pointer):
                raise ValueError("task worktree holds its own repository")
            with open(pointer) as f:
                target = f.read().strip()
            if os.path.realpath(os.path.join(os.path.dirname(pointer), target)) != expected:
                raise ValueError("task worktree points at another repository")
        except OSError as e:
            raise ValueError(f"task worktree metadata unreadable: {e}") from e

    async def workspace_descriptor(self, branch: str) -> IManagedRepositoryWorkspaceDescriptor:
        return await self.desc.get_branch(branch, self.branch_path(branch))

    async def workspace(self, branch: str) -> "ManagedRepositoryWorkspace":
        """The workspace of branch."""
        from .managed_repository_workspace import ManagedRepositoryWorkspace

        if ws := self._workspaces.get(branch):
            return ws
        key = "workspace:" + branch
        task = self._creating.get(key)
        if task is None:
            async def make() -> "ManagedRepositoryWorkspace":
                ws = await ManagedRepositoryWorkspace.open(self, branch)
                self._workspaces[branch] = ws
                self._creating.pop(key, None)
                return ws
            task = asyncio.ensure_future(make())
            self._creating[key] = task
        return await task

    async def worktree_descriptor(self, workspace_desc: IManagedRepositoryWorkspaceDescriptor,
                                 session_id: str) -> IManagedRepositoryWorktreeDescriptor:
        """The worktree descriptor of a session (open or closed) of the branch, without
        provisioning anything: what the review reads a delivered session's commits, diffs and
        conflicts from."""
        loaded = self._worktrees.get(session_id)
        if loaded is not None and loaded.branch == workspace_desc.branch:
            if workspace_desc.snapshot_op is None and not workspace_desc.is_trial:
                return loaded._desc
            return await workspace_desc.get_session(session_id, loaded._desc.path)
        return await workspace_desc.get_session(session_id, self.session_path(workspace_desc.branch, session_id))

    async def worktree(self, session_id: str, branch: Optional[str] = None) -> "ManagedRepositoryWorktree":
        """The session's worktree object (the only one in this process). branch: hint for a
        session not yet registered. Does not provision its folder."""
        from .managed_repository_worktree import ManagedRepositoryWorktree

        wt = self._worktrees.get(session_id)
        if wt is not None:
            return wt
        key = "worktree:" + session_id
        task = self._creating.get(key)
        if task is None:
            async def make() -> "ManagedRepositoryWorktree":
                on = self.state().session_branch(session_id) or branch
                if on is None:
                    raise ValueError(f"agent session {session_id!r} has no worktree")
                worktree = await ManagedRepositoryWorktree.open(self, on, session_id)
                self._worktrees[session_id] = worktree
                self._creating.pop(key, None)
                return worktree
            task = asyncio.ensure_future(make())
            self._creating[key] = task
        return await task

    async def provisioned_worktree(self, branch: str, session_id: str) -> "ManagedRepositoryWorktree":
        """The session's worktree with its folder (provisioned on first use), registered on
        branch. Refused while the user's operation runs on it."""
        state = self.state()
        if state.session_branch(session_id) != branch or session_id in state.closed:
            def register(s: RepositoryStateData) -> None:
                s.sessions[session_id] = branch
                s.closed = [c for c in s.closed if c != session_id]
            await self.edit_state(register)
        worktree = await self.worktree(session_id, branch)
        await worktree._provision()
        return worktree

    async def evict_worktree(self, session_id: str, delete: bool = False) -> None:
        """Drop the session's worktree object (its key released; delete: its state too)."""
        worktree = self._worktrees.pop(session_id, None)
        if worktree is not None:
            await worktree._close(delete)
        for ws in self._workspaces.values():
            ws._drop_worktree(session_id)

    async def remove_worktree(self, session_id: str, drop_task: bool = False) -> None:
        """Remove the session's folder (its work not handed in goes with it); the session stays
        listed as closed while handed-in changes wait, gc_worktrees() forgets it then.
        drop_task: also its team task entry."""
        state = self.state()
        if session_id not in state.sessions:
            return
        worktree = await self.worktree(session_id)
        await worktree._remove(drop_task)
        ws = self._workspaces.get(worktree.branch)
        if ws is not None:
            ws._schedule_refresh_soon()

    async def gc_worktrees(self, live_sessions: Iterable[str]) -> list[str]:
        """Forget the worktrees nobody needs any more: no agent session of them exists (not in
        live_sessions), nothing of them waits for review, no work in their folder, no operation
        on them. Team task worktrees live as long as their task. Returns the sessions forgotten."""
        live = set(live_sessions)
        state = self.state()
        gone: list[str] = []
        for session_id, branch in list(state.sessions.items()):
            if session_id in live or session_id in state.task_worktrees:
                continue
            if self.peek_worktree(session_id).status != IDLE:
                continue
            try:
                if self.peek_worktree(session_id).returned_changes():
                    continue
                ws = await (await self.workspace_descriptor(branch)).get_session(
                    session_id, self.session_path(branch, session_id))
                if await ws.list_commits():
                    continue
                if await ws.is_provisioned() and await ws.list_changed_files():
                    continue
                worktree = await self.worktree(session_id)
                if worktree.state.status != IDLE:
                    continue
                if await ws.is_provisioned():
                    await ws.remove()
                await ws.forget()
                worktree.state.clear_records()
                await worktree._held_state.save()
                await self.edit_state(lambda s: s.forget(session_id))
                await self.evict_worktree(session_id, delete=True)
                gone.append(session_id)
            except BusyError:
                logger.debug("managed repository gc: worktree %s is held elsewhere", session_id)
            except Exception:
                logger.warning("managed repository gc: worktree %s failed", session_id, exc_info=True)
        if gone:
            logger.info("managed repository gc: forgot %d worktree(s): %s", len(gone),
                        ", ".join(s[:8] for s in gone))
            for branch in {state.sessions[s] for s in gone}:
                ws = self._workspaces.get(branch)
                if ws is not None:
                    ws._schedule_refresh_soon()
        return gone

    def task_folder(self, wt_id: str) -> str:
        # Before its first use registers it: on the branch task_worktree() provisions it on.
        branch = self.state().session_branch(wt_id) or self.state().branch or ""
        return self.session_path(branch, wt_id)

    async def task_worktree(self, wt_id: str, task: str, author: str, hand_in: bool = True) -> "ManagedRepositoryWorktree":
        """The worktree of a team task as its holder's doer works in it: its hand-ins carry the
        task and author trailers. hand_in=False: its work is never handed in (a member's generic task)."""
        branch = self.state().session_branch(wt_id) or self.state().branch
        worktree = await self.provisioned_worktree(branch, wt_id)
        worktree._trailers = f"Mrgr-Task: {task}\nMrgr-Author: {author}"
        worktree._no_hand_in = not hand_in
        return worktree

    async def discard_task_worktree(self, wt_id: str) -> None:
        """Remove the task's worktree and its whole line of changes for good (handed in or not).
        Refused while a doer works in it or the user's operation runs on it."""
        state = self.state()
        if wt_id not in state.sessions and wt_id not in state.task_worktrees:
            return
        if wt_id not in state.sessions:
            await self.edit_state(lambda s: s.task_worktrees.pop(wt_id, None))
            return
        worktree = await self.worktree(wt_id)
        await worktree._discard(True)
        await self.evict_worktree(wt_id, delete=True)
        if workspace := self._workspaces.get(worktree.branch):
            if cs := await workspace.loaded_changeset(wt_id):
                await cs.forget_review()
            workspace._schedule_refresh_soon()

    async def set_task_visible(self, wt_id: str, visible: bool) -> None:
        """Delivered (visible in the Review) or taken back (hidden, marked withdrawn: its
        changeset can still be shown as an overlay). Refused while the user acts on its changeset
        in the Review (a land, return or drop) or on its worktree."""
        state = self.peek_worktree(wt_id)
        if state.status in USER_OPS:
            raise state.refuse(wt_id)

        def edit(s: RepositoryStateData) -> None:
            if wt_id in s.task_worktrees:
                s.set_task(wt_id, hidden=not visible, withdrawn=not visible)
        await self.edit_state(edit)
        branch = self.state().session_branch(wt_id)
        if branch:
            ws = self._workspaces.get(branch)
            if ws is not None:
                ws._schedule_refresh_soon()

    @classmethod
    def update_review_times(cls, url: str) -> None:
        """Read the times the Review orders by again, in the open workspaces of url (its team was loaded)."""
        for repo in cls._instances.values():
            if repo.url == url:
                for workspace in repo._workspaces.values():
                    workspace._update_review_times()

    async def register_member(self, branch: str, member_session_id: str) -> str:
        """A team member's folder (its talker's working directory), created: a plain folder, no
        task worktree in it. Returns its path."""
        path = os.path.join(self.root, "sessions", git_branch_slug(branch), member_session_id)
        os.makedirs(path, exist_ok=True)
        return path

    async def recover(self) -> None:
        """First use in this process: finish the user's operations a crash cut short, then end the
        reworks of returned changes that were in progress (in the background). No agent of an
        earlier process runs any more: what was returned to it stays in its folder, the Review
        stops waiting for it (ManagedRepositoryWorktree._clear_returned)."""
        sessions = list(self.state().sessions)
        pending = [s for s in sessions if self.peek_worktree(s).status in USER_OPS]
        returned = [s for s in sessions if self.peek_worktree(s).returned]
        if not pending and not returned:
            return

        async def resume() -> None:
            for session_id in pending:
                try:
                    await (await self.worktree(session_id)).recover()
                except Exception:
                    logger.warning("managed repository: resuming the operation of session %s failed",
                                   session_id, exc_info=True)
            # After the resumed operations: a resumed return records what it returned before the restart.
            for session_id in dict.fromkeys([*returned, *pending]):
                if not self.peek_worktree(session_id).returned:
                    continue
                try:
                    await (await self.worktree(session_id))._clear_returned(stale_only=True)
                except Exception:
                    logger.warning("managed repository: ending the rework of session %s failed",
                                   session_id, exc_info=True)
        asyncio.get_running_loop().create_task(resume())

    async def _remote_changed(self) -> None:
        await self.show_remote()
        for workspace in list(self._workspaces.values()):
            workspace._refresh_in_background()  # ahead / behind
        branches = await self.list_branches()
        for session in list(self._sessions.values()):
            session.branches = list(branches)
