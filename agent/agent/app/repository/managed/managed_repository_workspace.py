from __future__ import annotations

import asyncio
import os
import time
import uuid
from functools import wraps
from typing import TYPE_CHECKING, Optional

from common import Observable, mask_url_credentials
from pydantic import Field, PrivateAttr

from agent.infra.engines.sandbox.local.local import LocalSandboxEngine
from agent.infra.engines.code_search import get_code_search_engine
from agent.shared.interfaces.kv_storage_engine import IKVHold
from agent.shared.interfaces.managed_repository_engine import (
    IManagedRepositoryWorkspaceDescriptor,
    IManagedRepositoryDescriptor,
)
from agent.shared.interfaces.repository_workspace import IRepositoryWorkspace
from agent.shared.types.repository import (
    ChangeMarker,
    FileConflicts,
    OverlayFile,
    RepositoryChange,
    RepositoryDiff,
    ReviewSubmitResult,
)
from agent.app.file_entry import FileEntry
from agent.log import git as logger

from ...sandbox import Sandbox
from ...sandbox_session import SandboxSession
from ...code_search.code_search_context import CodeSearchContext
from .state import PROCESS, WorkspaceStateData, workspace_key
from .managed_repository_change_set import ManagedRepositoryChangeSet
from .state import refuse_while_submitting
from .managed_repository_commit import ManagedRepositoryCommit
from .managed_repository_worktree import ManagedRepositoryWorktree
from agent.infra.logging import status_log
from agent.utils.debounce import Debouncer, SingleFlight
from agent.shared.exposure import ui_exposed, cli_exposed

# Callbacks (url, session_id, ReviewSubmitResult) run after every submitted review (team PoC).
review_listeners: list = []
# Callbacks (url, session_id) -> unix seconds of the last delivery of its task (0: none known).
delivery_times: list = []

if TYPE_CHECKING:
    from .managed_repository import ManagedRepository

_DEBOUNCE_SECONDS = 0.3
_PERIODIC_REFRESH_SECONDS = 20
_FETCH_INTERVAL_SECONDS = 120


def refresh_after(fn):
    """Refresh the workspace's changes after the method runs (also when it raised)."""
    @wraps(fn)
    async def wrapper(self, *args, **kwargs):
        try:
            await fn(self, *args, **kwargs)
        finally:
            await self.refresh()
        return self.changes
    return wrapper


class ManagedRepositoryWorkspace(Observable, IRepositoryWorkspace):
    """The user's side of one branch of a managed repository: the only object of it in the
    process (core.py), shared by every repository object that shows the branch, holding its own
    state key (state.py) while one does.

    The user's writes (stage, unstage, revert, commit, pull) and a changeset landing on the
    branch take no lock: each is one engine write on a trial, kept whole or refused when the
    folder changed meanwhile.

      * `changes`   — the user's own edits (and agent work landed as uncommitted): staged / unstaged
      * `change_sets` — one changeset per agent session (ManagedRepositoryChangeSet): for each
        session of the branch with an active changeset (commits in its worktree),
        those commits, with their conflict status against this
        branch, their aggregated files and the changes returned for rework (delivered: shown in
        the Review), with the user's draft decisions on them; and the handed-in changes of team tasks
        that are not delivered (in progress or taken back; delivered False: read-only, shown as overlays). A changeset lands as a whole or goes back
        as a whole (ManagedRepositoryChangeSet.land() / return_()). Dropping a change is no part of
        either: it is removed right away (ManagedRepositoryChangeSet.drop()), so a changeset is always what the session holds
    """

    name: str
    worktrees: dict[str, ManagedRepositoryWorktree] = Field(default_factory=dict)
    changes: list[RepositoryChange] = Field(default_factory=list)
    change_sets: dict[str, ManagedRepositoryChangeSet] = Field(default_factory=dict)
    conflicts: list[FileConflicts] = Field(default_factory=list)
    pending_merge: bool = False  # jj never suspends a merge; kept for the shared Review UI
    can_commit: bool = False
    changes_known: bool = False  # False until the first load of the changes ended
    ahead: int = 0
    behind: int = 0
    engine: str = "jj"
    code_search: CodeSearchContext

    _sandbox: Sandbox = PrivateAttr()
    _desc: IManagedRepositoryWorkspaceDescriptor = PrivateAttr()
    _repo_descriptor: IManagedRepositoryDescriptor = PrivateAttr()
    _repository: "ManagedRepository" = PrivateAttr()
    _held_state: Optional[IKVHold] = PrivateAttr(default=None)  # its state key, held for its life
    _initial_load: Optional[asyncio.Task] = PrivateAttr(default=None)
    _session: SandboxSession = PrivateAttr()
    # Refresh once file events settle (also called by the repository and the team after changes).
    _refresh_debouncer: Debouncer = PrivateAttr()
    # Every refresh (direct callers, the UI, the debouncer) goes through it: one run at a time.
    _refresh_flight: SingleFlight = PrivateAttr()
    _fetch_wanted: bool = PrivateAttr(default=False)
    _last_fetch: float = PrivateAttr(default=0.0)
    # Aggregated files of a changeset by its tip commit id (read again only when the tip moves).
    _files_cache: dict[str, list[RepositoryChange]] = PrivateAttr(default_factory=dict)

    def __init__(self, repository: "ManagedRepository", branch: str, ws: IManagedRepositoryWorkspaceDescriptor) -> None:
        super().__init__(name=branch, code_search=CodeSearchContext(get_code_search_engine(ws.path)))
        status_log.track(self, "managed_workspace")
        self._sandbox = Sandbox(engine=LocalSandboxEngine(ws.path), kind="container")
        self._desc = ws
        self._repo_descriptor = repository.desc
        self._repository = repository
        session = SandboxSession(id=str(uuid.uuid4()), engine=self._sandbox._engine)
        session._cwd = ws.path
        self._session = session
        self._refresh_flight = SingleFlight(self._refresh_once, spawn=self.create_task)
        self._refresh_debouncer = Debouncer(self.refresh, _DEBOUNCE_SECONDS, spawn=self.create_task)
        self.create_task(self._file_monitoring_loop())
        self.create_task(self._periodic_refresh_loop())

    @classmethod
    async def open(cls, repository: "ManagedRepository", branch: str) -> "ManagedRepositoryWorkspace":
        """Made by the core only (one per branch): holds its state key, then starts watching."""
        ws = await repository.workspace_descriptor(branch)
        held = await repository.store.hold(workspace_key(branch), WorkspaceStateData)
        try:
            held.value.branch, held.value.process, held.value.since = branch, PROCESS, time.time()
            await held.save()
            workspace = cls(repository, branch, ws)
        except BaseException:
            await held.release()
            raise
        workspace._held_state = held
        return workspace

    # -- sandbox and worktrees ---------------------------------------------------------------------

    @ui_exposed
    @cli_exposed
    def get_sandbox(self) -> Sandbox:
        """A new sandbox on the branch folder, for one owner (the workspace is shared by every
        connection): the sandbox sessions created on it end with it."""
        return Sandbox(engine=self._sandbox._engine, kind="container")

    @ui_exposed
    async def get_or_create_worktree(self, session_id: str) -> ManagedRepositoryWorktree:
        if session_id in self.worktrees:
            return self.worktrees[session_id]
        worktree = await self._repository.provisioned_worktree(self.name, session_id)
        if session_id not in self.worktrees:
            self.worktrees = {**self.worktrees, session_id: worktree}
        return worktree

    @ui_exposed
    @refresh_after
    async def stage(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]:
        await self._desc.stage(paths)

    @ui_exposed
    @refresh_after
    async def unstage(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]:
        await self._desc.unstage(paths)

    @ui_exposed
    @refresh_after
    async def revert(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]:
        await self._desc.revert(paths)

    @ui_exposed
    @refresh_after
    async def reset(self) -> list[RepositoryChange]:
        await self._desc.revert(None)

    @ui_exposed
    @refresh_after
    async def commit(self, message: str) -> list[RepositoryChange]:
        await self._desc.commit(message)

    @ui_exposed
    async def abort_merge(self) -> None:
        # Nothing to abort: conflicts are marks on changes, never a suspended state.
        await self.refresh()

    @ui_exposed
    async def diff(self, path: str, a: str = "HEAD", staged: bool = False) -> RepositoryDiff:
        d = await self._desc.diff_file(path, staged=staged)
        if not a:
            d.original = ""
        return d

    @ui_exposed
    async def diff_change(self, change_id: str, path: str) -> RepositoryDiff:
        sets = list(self.change_sets.values())  # delivered or not: the diff is read-only
        cs = next((s for s in sets if change_id in s.commits), None)
        if cs is None:
            for s in sets:
                if not s.loaded:
                    await s.load()
            cs = next((s for s in sets if change_id in s.commits), None)
        if cs is None:
            raise ValueError(f"no handed-in change {change_id!r} on this branch")
        desc = await self._repository.worktree_descriptor(self._desc, cs.session_id)
        return await desc.diff_file(path, commit_id=change_id, compare_with_base=False)

    # Review "All" view: one combined diff per changeset instead of one per change: the session
    # worktree's commits from its base up to its last handed-in change (its files: `files`).
    @ui_exposed
    async def diff_task(self, session_id: str, path: str) -> RepositoryDiff:
        cs = self.change_sets.get(session_id)
        if cs is not None and not cs.loaded:
            await cs.load()
        if cs is None or not cs.tip:
            return RepositoryDiff(path=path, original="", modified="")
        desc = await self._repository.worktree_descriptor(self._desc, session_id)
        return await desc.diff_file(path, commit_id=cs.last.change_id)

    # Overlays: a changeset (session_id, change_id "") or one handed-in change of it, shown
    # read-only instead of the branch. A changeset that is not delivered stays readable (it
    # follows the task's later hand-ins). Gone (landed, returned, dropped) = in neither list.
    @ui_exposed
    async def overlay_dir(self, session_id: str, change_id: str = "", rel_dir: str = "") -> list[FileEntry]:
        """Direct children of a folder ("" = root) as they are in the overlay: tracked files only
        (no ignored files, no empty folders); files deleted in the overlay are absent."""
        tip = (await self._overlay_end(session_id, change_id)).commit_id
        return [FileEntry(path=f.path, is_dir=f.is_dir, modified_at=0.0)
                for f in await self._repo_descriptor.list_commit_files(tip, rel_dir)]

    @ui_exposed
    async def overlay_file(self, session_id: str, change_id: str, path: str,
                           max_size: int | None = None, bytes: bool = False) -> OverlayFile:
        """A file in the overlay (modified) and at its diff base (original): the changeset's
        base, or the change before the change. Contents are base64 when `bytes` is set; a
        version over `max_size` bytes raises ValueError."""
        upto = (await self._overlay_end(session_id, change_id)).change_id
        desc = await self._repository.worktree_descriptor(self._desc, session_id)
        d = await desc.diff_file(path, commit_id=upto, compare_with_base=not change_id,
                                 max_size=max_size, bytes=bytes)
        return OverlayFile(path=path, original=d.original, modified=d.modified,
                           original_exists=bool(d.original_exists), modified_exists=bool(d.modified_exists))

    @ui_exposed
    async def push(self, remote: str = "origin") -> Optional[int]:
        try:
            return await self._desc.push(remote)  # holds the branch's write queue
        finally:
            await self.refresh(fetch=True)

    @ui_exposed
    async def pull(self, remote: str = "origin", allow_merge: bool = False) -> Optional[int]:
        # Always "merges": local work is moved on top of the remote, conflicts are marks.
        # Agent sessions and their pending changes are not touched (rebased lazily).
        try:
            return await self._desc.pull(remote)
        finally:
            await self.refresh()

    @ui_exposed
    async def refresh(self, fetch: bool = False) -> None:
        """Refresh the workspace's changes (fetch the remote first when fetch or the fetch interval elapsed).
        Returns after a refresh that started after the call: one runs at a time, callers during a
        run share the next one."""
        if fetch:
            self._fetch_wanted = True
        await self._refresh_flight()

    async def loaded_changeset(self, session_id: str) -> Optional[ManagedRepositoryChangeSet]:
        """The changeset of session_id, loaded (or None if the session has no changeset here)."""
        cs = self.change_sets.get(session_id)
        if cs is None:
            return None
        if not cs.loaded:
            await cs.load()
        return cs

    async def _on_detached(self) -> None:
        if any(ref() is not None for ref, _ in self._parent_links):
            return  # shown again meanwhile (a singleton: another repository object took it)
        # Watchers run as tasks on _session (a PrivateAttr the auto-detach traversal
        # never reaches): cancel them so they don't leak on branch switch.
        await super()._on_detached()
        if self._session is not None:
            await self._session.cancel_tasks()
        if self._repository._workspaces.get(self.name) is self:
            self._repository._workspaces.pop(self.name)
        if self._held_state is not None:
            await self._held_state.release()
            self._held_state = None

    def _start_loading(self, fetch: bool, on_loaded=None) -> None:
        """The first load of its changes, in the background (once: the singleton is shown by
        every repository object of its branch)."""
        if self._initial_load is not None:
            return

        async def load() -> None:
            try:
                await self.refresh(fetch=fetch)
                if on_loaded is not None:
                    await on_loaded()
            except asyncio.CancelledError:
                raise
            except Exception:
                # The periodic and file-event refreshes retry; don't keep the UI waiting meanwhile.
                logger.exception("managed_repository: loading the changes of %s failed", self.name)
                self.changes_known = True
        self._initial_load = self.create_task(load())

    def _drop_worktree(self, session_id: str) -> None:
        """The session's worktree object is gone (core.evict_worktree())."""
        if session_id in self.worktrees:
            self.worktrees = {k: v for k, v in self.worktrees.items() if k != session_id}

    async def _refresh_once(self) -> None:
        """One refresh run (only through _refresh_flight)."""
        wanted, self._fetch_wanted = self._fetch_wanted, False
        if wanted or time.monotonic() - self._last_fetch > _FETCH_INTERVAL_SECONDS:
            self._last_fetch = time.monotonic()
            try:
                if wanted or await self._may_have_remote():
                    # No write queue: a branch bookmark it conflicts is repaired by fetch().
                    await self._repo_descriptor.fetch()
            except Exception as e:
                # On one line: jj says the reason after its first line.
                logger.debug("fetch failed, using stale refs: %s", " ".join(mask_url_credentials(str(e)).split()))
        view = await self._desc.get_snapshot_view()
        changed_files = await view.list_changed_files()
        self.conflicts = [FileConflicts(path=c.path, regions=await view.list_conflict_regions(c.path))
                          for c in changed_files if any(e.marker == ChangeMarker.CONFLICTED for e in c.entries)]
        resolved = {c.path for c in self.conflicts if not c.regions}
        for change in changed_files:
            if change.path in resolved:
                for e in change.entries:
                    if e.marker == ChangeMarker.CONFLICTED:
                        e.marker = ChangeMarker.RESOLVED
        self.changes = changed_files
        branch_files = {c.path for c in changed_files}

        sessions = {*((s, True) for s in self._repository.branch_sessions(self.name)),
                    *((s, False) for s in self._repository.state().undelivered(self.name))}
        order = {session_id: i for i, session_id in enumerate(self.change_sets)}
        result: dict[str, ManagedRepositoryChangeSet] = {}
        opened: list[ManagedRepositoryChangeSet] = []
        for session_id, delivered in sorted(sessions, key=lambda s: (order.get(s[0], len(order)), s[0])):
            try:
                cs = (await self._repository.worktree(session_id)).changeset
            except Exception:
                logger.warning("opening the worktree of session %s failed", session_id, exc_info=True)
                continue
            cs._workspace = self
            cs.delivered = delivered
            cs.handed_in_at = self._review_time(session_id)  # with delivered: it shows up in its place
            opened.append(cs)
        # The commits of the collapsed changesets in one read (most sessions have none).
        try:
            basic = await view.list_session_commits([cs.session_id for cs in opened if not cs.loaded])
        except Exception:
            logger.warning("reading the changesets of %s together failed: one by one", self.name, exc_info=True)
            basic = {}
        for cs in opened:
            session_id = cs.session_id
            try:
                if cs.loaded:
                    await cs.load_extended(view, branch_files=branch_files)
                else:
                    await cs.load_basic(view, commits=basic.get(session_id))
            except Exception:
                logger.warning("loading the changeset of session %s failed", session_id, exc_info=True)
            if cs.count or cs.returned:
                result[session_id] = cs
        self.change_sets = result
        tips = {cs.tip for cs in self.change_sets.values() if cs.tip}
        self._files_cache = {k: v for k, v in self._files_cache.items() if k in tips}
        self.can_commit = any(e.marker == ChangeMarker.STAGED for c in self.changes for e in c.entries)
        status = await view.status()
        self.ahead, self.behind = status.ahead, status.behind
        self.changes_known = True

    def _refresh_in_background(self) -> None:
        """A refresh now, not awaited (after a Review action replied). Single-flight like every
        refresh; a failure is logged and the next refresh (file events, periodic) repairs."""
        async def run() -> None:
            try:
                await self.refresh()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("refreshing %s after a review action failed", self.name, exc_info=True)
        self.create_task(run())

    def _schedule_refresh_soon(self) -> None:
        """A refresh in the background (after a change made elsewhere: a worktree's operation)."""
        self._refresh_debouncer()

    async def _file_monitoring_loop(self) -> None:
        await self._session.watch_directories(["."], recursive=True)
        try:
            async for _batch in self._session.directories["."].stream_changes(fields=["watch_revision"]):
                self._refresh_debouncer()
        except asyncio.CancelledError:
            raise

    async def _may_have_remote(self) -> bool:
        """False only when the repository surely has no remote. An unreadable one counts as having
        one: its fetch fails and says why."""
        found = await asyncio.to_thread(self._repository.engine.read_remote,
                                        os.path.join(self._repository.root, "repo"))
        return found is None or found[0] is not None

    async def _periodic_refresh_loop(self) -> None:
        while True:
            await asyncio.sleep(_PERIODIC_REFRESH_SECONDS)
            self._refresh_debouncer()

    def _announce(self, session_id: str, result: ReviewSubmitResult) -> None:
        """Team PoC: the team of this repository hears about reviews of its tasks' deliveries."""
        url = self._repository.url
        for listener in list(review_listeners):
            try:
                self.create_task(listener(url, session_id, result))
            except Exception:
                logger.debug("review listener failed", exc_info=True)

    def _review_time(self, session_id: str) -> float:
        """The time the Review orders a changeset by: its task's last delivery, else its last hand-in."""
        url = self._repository.url
        return (max((read(url, session_id) for read in delivery_times), default=0.0)
                or self._repository.peek_worktree(session_id).handed_in_at)

    def _update_review_times(self) -> None:
        for session_id, cs in self.change_sets.items():
            cs.handed_in_at = self._review_time(session_id)

    # -- private: descriptors and overlays ---------------------------------------------------------

    async def _overlay_end(self, session_id: str, change_id: str) -> ManagedRepositoryCommit:
        """The handed-in change an overlay ends at: change_id itself, or (no change_id) the
        changeset's last one. """
        cs = self.change_sets.get(session_id)
        if cs is not None and not cs.loaded:
            await cs.load()
        if cs is None or not cs.commits:
            raise ValueError("overlay is gone")
        if not change_id:
            return cs.last
        last = cs.commits.get(change_id)
        if last is None:
            raise ValueError("overlay is gone")
        return last
