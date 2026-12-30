"""Workspace descriptor of a jj-managed repository (the user's branch folder, jj workspace
b-<slug>); it opens the agents' worktrees that follow the branch."""
from __future__ import annotations

from typing import TYPE_CHECKING, Awaitable, Callable, Optional, TypeVar

from agent.log import git as logger
from agent.shared.interfaces.managed_repository_engine import (
    IManagedRepositoryWorkspaceDescriptor,
    IManagedRepositoryWorktreeDescriptor,
)
from agent.shared.types.repository import (
    BranchStatus,
    ChangeEntry,
    ChangeMarker,
    ChangeType,
    CommitInfo,
    CommitResult,
    ConflictMarkersError,
    ConflictRegion,
    IdentityRequiredError,
    MergeRequiredError,
    RepositoryChange,
    RepositoryDiff,
)
from agent.utils.git import parse_conflict_regions

from . import cli
from .cli import (
    JJError,
    OpPin,
    commit,
    change,
    bookmark,
    remote_bookmark,
    working_copy,
    any_of,
)

from .queue import WriteQueue
from .base import (
    _INDEX_PREFIX,
    _slug,
    _to_commit,
    _to_commit_info,
    _read_disk,
    _writes,
    _live_only,
    _Base,
)
from .worktree import JJManagedRepositoryWorktreeDescriptor, commits_revset


T = TypeVar("T")

if TYPE_CHECKING:
    from .repository import JJManagedRepositoryDescriptor


class JJManagedRepositoryWorkspaceDescriptor(_Base, IManagedRepositoryWorkspaceDescriptor):
    def __init__(self, repo: "JJManagedRepositoryDescriptor", branch: str, path: str,
                 previous: Optional["JJManagedRepositoryWorkspaceDescriptor"] = None) -> None:
        self.repo = repo
        self.branch = branch
        self.path = path
        self.created = False  # its folder and index were checked / made (repo.get_branch())
        # This workspace's write queue (see queue.py): its own, or (folder moved) the one of the
        # descriptor it replaces. Views and trials of it share it.
        self.queue = previous.queue if previous else WriteQueue((1, branch))
        # Its worktree descriptors, one per session; views and trials of this workspace open
        # pinned copies of them. Each session's write queue is made once and kept (a session
        # whose folder moved keeps it): its descriptors use it.
        self._live = self
        self._worktrees: dict[str, JJManagedRepositoryWorktreeDescriptor] = {}
        self._session_queues: dict[str, WriteQueue] = previous._session_queues if previous else {}
        slug = _slug(branch)
        self.B = bookmark(branch)  # the bookmark: what is pushed / tracks the remote
        self.S = bookmark(_INDEX_PREFIX + slug)
        self.W = working_copy(f"b-{slug}")
        # The branch's real base is the index's parent. The bookmark can run ahead of it:
        # a fetch fast-forwards a tracked bookmark to the remote without moving local work.
        self.BASE = f"{self.S}-"

    async def get_snapshot_view(self) -> "JJManagedRepositoryWorkspaceDescriptor":
        """This branch as it is now, frozen: the folder is recorded, then every read of the view
        (and of the sessions it opens, get_session()) is at that operation, whatever is written
        meanwhile. Writes are refused. Files read from disk (unstaged content, conflict regions)
        are still read live. A view of a view is itself."""
        if self.pin is not None:
            return self
        await self._snapshot()
        return self._pinned(OpPin(await self.repo.jj.op_head()))

    async def get_session(self, session_id: str, path: str) -> JJManagedRepositoryWorktreeDescriptor:
        """A session's worktree on this branch as it is: nothing is created (see provision()).
        The same descriptor (and write queue) for a session every time; on a view or trial of
        the workspace, a view or trial of it."""
        live = self._live._worktrees.get(session_id)
        if live is None or live.path != path:  # new, or its folder moved (the queue stays)
            live = JJManagedRepositoryWorktreeDescriptor(self._live, session_id, path, self._session_queue(session_id))
            self._live._worktrees[session_id] = live
        if self.pin is None:
            return live
        pinned = live._pinned(self.pin)
        pinned.workspace = self
        return pinned

    async def tip_id(self) -> str:
        return await self.jj.id(self.W)

    async def list_changed_files(self) -> list[RepositoryChange]:
        await self._snapshot()
        staged = await self.jj.diff_summary(self.BASE, self.S)
        unstaged = await self.jj.diff_summary(self.S, self.W)
        conflicted = set(await self.jj.conflicts(self.W))
        by_path: dict[str, RepositoryChange] = {}
        for ch in cli.to_changes(staged, ChangeMarker.STAGED, self.path) + cli.to_changes(unstaged, ChangeMarker.UNSTAGED, self.path):
            if ch.path in by_path:
                by_path[ch.path].entries = [*by_path[ch.path].entries, *ch.entries]
                by_path[ch.path].last_modified = max(by_path[ch.path].last_modified, ch.last_modified)
            else:
                by_path[ch.path] = ch
        for p in conflicted:
            entry = ChangeEntry(marker=ChangeMarker.CONFLICTED, type=ChangeType.MODIFIED)
            if p in by_path:
                by_path[p].entries = [e for e in by_path[p].entries if e.marker == ChangeMarker.STAGED] + [entry]
            else:
                by_path[p] = RepositoryChange(path=p, entries=[entry])
        return sorted(by_path.values(), key=lambda c: c.path)

    async def list_conflict_files(self) -> list[str]:
        await self._snapshot()
        return await self.jj.conflicts(self.W)

    async def list_conflict_regions(self, path: str) -> list[ConflictRegion]:
        text = await _read_disk(self.path, path)
        return [ConflictRegion(**r) for r in parse_conflict_regions(text)]

    async def list_session_commits(self, session_ids: list[str]) -> dict[str, list[CommitInfo]]:
        """One `jj log` for all of them (instead of one per session)."""
        found: dict[str, list[CommitInfo]] = {s: [] for s in session_ids}
        tagged = await self.jj.tagged_commits({s: commits_revset(s) for s in dict.fromkeys(session_ids)})
        for c, sessions in reversed(tagged):  # newest first: oldest first per session, as list_commits()
            for s in sessions:
                found[s].append(_to_commit_info(c))
        return found

    async def diff_file(self, path: str, staged: bool = False) -> RepositoryDiff:
        original = await self._file_at(self.BASE, path)
        modified = await self._file_at(self.S, path) if staged else await _read_disk(self.path, path)
        return RepositoryDiff(path=path, original=original, modified=modified)

    @_writes
    async def stage(self, paths: Optional[list[str]] = None) -> None:
        # Read the disk first: the checks below see only what jj has snapshotted.
        await self._snapshot()
        conflicted = await self.jj.conflicts(self.W)
        if paths is None:
            # "Stage all" leaves conflicted files alone: a conflict in the index can't be committed.
            paths = [p for _, p in await self.jj.diff_summary(self.S, self.W) if p not in conflicted]
            if not paths:
                return
        else:
            blocked = [p for p in paths if p in conflicted]
            if blocked:
                raise ConflictMarkersError(files=blocked)
        if not await self.jj.diff_summary(self.S, self.W, paths):
            return
        # Move the changes to paths from the working copy into the index; the working copy is
        # kept even when emptied.
        await self._squash_into_index(paths)

    @_writes
    async def unstage(self, paths: Optional[list[str]] = None) -> None:
        await self._snapshot()
        if not await self.jj.diff_summary(self.BASE, self.S, paths):
            return
        await self.jj.squash(self.S, self.W, paths, keep_emptied=True, use_destination_message=True, wc=True)

    @_writes
    async def revert(self, paths: Optional[list[str]] = None) -> None:
        await self._snapshot()
        if not await self.jj.diff_summary(self.BASE, self.W, paths):
            return
        await self._squash_into_index(paths)
        await self.jj.restore(self.BASE, self.S, paths, wc=True)

    @_writes
    async def commit(self, message: str, allow_empty: bool = False) -> CommitResult:
        if not await self.repo.has_identity():
            raise IdentityRequiredError()
        await self._snapshot()
        if not allow_empty and not await self.jj.diff_summary(self.BASE, self.S):
            raise ValueError("nothing staged to commit")
        conflicted = await self.jj.conflicts(self.S)
        if conflicted:
            raise ConflictMarkersError(files=conflicted)
        await self.jj.reset_author(self.S, wc=True)
        await self.jj.describe(self.S, message, wc=True)
        await self.jj.bookmark_set(self.branch, self.S, wc=True)
        new_index = await self.jj.new(insert_after=self.S, edit=False, wc=True)
        if not new_index:
            raise RuntimeError("jj did not report the new index commit")
        await self.jj.bookmark_set(_INDEX_PREFIX + _slug(self.branch), new_index, wc=True)
        c = (await self.jj.commits(self.B))[0]
        return CommitResult(commit_id=c.commit_id, commit=_to_commit(c), conflicts=False)

    # Generic over any commits of the repo (the app layer decides which).
    @_writes
    async def land(self, worktree: IManagedRepositoryWorktreeDescriptor, upto: str, mode: str = "uncommitted",
                   squash_message: Optional[str] = None) -> None:
        """Put copies of the worktree's commits base .. upto, in order, on the branch: mode
        "uncommitted" -> into the working copy as unstaged edits; "commits" -> as branch commits
        under the index (author = the user, each keeps its description; with squash_message:
        one commit with that description). The originals are left
        as they are. Raises ValueError when upto is not a commit of the worktree,
        ConflictMarkersError (nothing changed) when a copy conflicts."""
        if mode not in ("uncommitted", "commits"):
            raise ValueError("mode must be uncommitted or commits")
        commits = await worktree.list_commits()
        end = next((i for i, c in enumerate(commits) if c.change_id == upto), None)
        if end is None:
            raise ValueError(f"{upto!r} is not a commit of the worktree")
        commits = commits[:end + 1]
        commit_ids = [c.commit_id for c in commits]
        messages = [c.description or "agent change" for c in commits]
        if mode == "commits" and not await self.repo.has_identity():
            raise IdentityRequiredError()
        await self._snapshot()
        # On a trial: a copy that conflicts leaves nothing behind.
        t = await self._trial()
        if mode == "commits":
            copies = []
            for c in commit_ids:
                # Right under the index: they become branch commits; the user's staged and
                # unstaged edits stay on top of them.
                made = await t.jj.duplicate([commit(c)], before=self.S)
                if not made:
                    raise RuntimeError(f"jj did not report the copy of {c}")
                copies.append(made[0].change_id)  # change id: stays valid while metaedit/describe rewrite it
            await t._refuse_conflicts(any_of([*(change(x) for x in copies), self.S, self.W]))
            if squash_message is not None and len(copies) > 1:
                # Into the first copy: it holds the whole changeset (its tree = the last copy's).
                await t.jj.squash(any_of(change(x) for x in copies[1:]), change(copies[0]),
                                  use_destination_message=True)
                copies = copies[:1]
            if squash_message is not None:
                messages = [squash_message]
            for i, copy in enumerate(copies):
                await t.jj.reset_author(change(copy))
                await t.jj.describe(change(copy), messages[i])
            await t.jj.bookmark_set(self.branch, self.BASE)
        else:
            copies, tip = [], self.W
            for c in commit_ids:
                copy = (await t._duplicate([c], tip))[0]
                copies.append(copy)
                tip = commit(copy)
            await t._refuse_conflicts(any_of(commit(x) for x in copies))
            await t.jj.squash(any_of(commit(x) for x in copies), self.W, use_destination_message=True)
        await t.integrate()

    async def status(self, remote: str = "origin") -> BranchStatus:
        try:
            if await self._remote_exists(remote):
                r = remote_bookmark(self.branch, remote)
                return BranchStatus(branch=self.branch, ahead=await self._count(f"{r}..{self.BASE}"),
                                    behind=await self._count(f"{self.BASE}..{r}"))
            return BranchStatus(branch=self.branch, ahead=await self._count(f"(remote_bookmarks() | root())..{self.BASE}"))
        except JJError as e:
            logger.debug("jj branch status failed: %s", e)
            return BranchStatus(branch=self.branch)

    @_live_only
    async def push(self, remote: str = "origin") -> Optional[int]:
        await self._require_remote("push to")
        await self._record_folders()
        exists = await self._remote_exists(remote)
        if exists:
            behind = await self._count(f"{remote_bookmark(self.branch, remote)} ~ ::{self.BASE}")
            if behind:
                # Never rewrite the remote: local commits must sit on top of it first.
                raise MergeRequiredError(behind=behind)
        if not await self._count(f"{self.BASE} ~ root()"):
            # Empty repository: nothing committed yet (pushing the root commit would delete the remote branch).
            raise RuntimeError("nothing to push: commit something first")
        known = remote_bookmark(self.branch, remote) if exists else "(remote_bookmarks() | root())"
        outgoing = await self._count_moved(f"{known}..{self.BASE}")
        # Only the user's commits (up to the index's parent) are exported.
        await self.jj.bookmark_set(self.branch, self.BASE, wc=True)
        await self.repo._repair_branch_bookmark(self.branch)  # a fetch may have moved it meanwhile
        await self.repo.exchange.push(self.repo, self.path, self.branch, remote)
        # A new branch without commits of its own was still pushed: no number, not "nothing".
        return outgoing if exists else outgoing or None

    @_live_only
    async def pull(self, remote: str = "origin") -> Optional[int]:
        await self._require_remote("pull from")
        await self._record_folders()
        await self.repo.fetch(remote)
        if not await self._remote_exists(remote):
            return 0
        incoming = await self._count_moved(f"{self.BASE}..{remote_bookmark(self.branch, remote)}")
        # Move all local work (unpushed user commits, index, working copy)
        # on top of the remote branch; conflicts stay as marks on the moved commits.
        await self.jj.rebase(branch=self.W, onto=remote_bookmark(self.branch, remote), wc=True)
        await self.jj.bookmark_set(self.branch, f"{self.S}-", wc=True)
        await self.repo._repair_branch_bookmark(self.branch)  # a fetch may have moved it meanwhile
        return incoming

    async def _after_integrate(self) -> None:
        await self.repo._repair_branch_bookmark(self.branch)

    def _session_queue(self, session_id: str) -> WriteQueue:
        queues = self._live._session_queues
        if session_id not in queues:
            queues[session_id] = WriteQueue((0, session_id))
        return queues[session_id]

    async def _squash_into_index(self, paths: Optional[list[str]]) -> None:
        if await self.jj.diff_summary(self.S, self.W, paths):
            await self.jj.squash(self.W, self.S, paths, keep_emptied=True, use_destination_message=True, wc=True)

    async def _refuse_conflicts(self, revset: str) -> None:
        conflicted = await self.jj.ids(f"({revset}) & conflicts()")
        files: list[str] = []
        for rev in conflicted:
            files += [p for p in await self.jj.conflicts(commit(rev)) if p not in files]
        if conflicted:
            raise ConflictMarkersError(files=files)

    async def _require_remote(self, action: str) -> None:
        if not (await self.repo._git("remote")).strip():
            raise RuntimeError(f"This project has no remote repository yet, so there is nothing to {action}. "
                               "Your files and commits stay in the project.")

    async def _remote_exists(self, remote: str) -> bool:
        return await self.jj.exists(f"present({remote_bookmark(self.branch, remote)})")

    async def _count(self, revset: str) -> int:
        return await self.jj.count(revset)

    async def _count_moved(self, revset: str) -> Optional[int]:
        """The count a pull or push reports; None when it fails: it must not fail them."""
        try:
            return await self._count(revset)
        except JJError as e:
            logger.debug("jj count of a pull or push failed: %s", e)
            return None


