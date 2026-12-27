"""Worktree descriptor of a jj-managed repository (an agent session's jj workspace s-<session>)."""
from __future__ import annotations

import asyncio
import os
import shutil
from typing import TYPE_CHECKING, Optional

from agent.log import git as logger
from agent.shared.interfaces.managed_repository_engine import IManagedRepositoryWorktreeDescriptor
from agent.shared.types.repository import (
    ChainConflict,
    ChangeEntry,
    ChangeMarker,
    ChangeType,
    ConflictMarkersError,
    RepositoryChange,
    ResolveOpenError,
    ResolveDone,
    ResolveOpened,
    RepositoryDiff,
    SessionStatus,
    CommitInfo,
    UnknownCommitError,
)

from . import cli
from .cli import (
    JJError,
    JJManager,
    OpPin,
    commit,
    change,
    bookmark,
    working_copy,
    any_of,
)
from agent.utils import safe_abs_path

from .queue import WriteQueue
from .base import (
    _BASE_PREFIX,
    _LEGACY_HANDED_PREFIX,
    _WIP_PREFIX,
    _KEPT_PREFIX,
    _agent_config,
    _to_commit_info,
    _read_disk,
    _markers,
    _writes,
    _live_only,
    _record,
    _Base,
)

if TYPE_CHECKING:
    from .workspace import JJManagedRepositoryWorkspaceDescriptor


def commits_revset(session_id: str) -> str:
    """The commits of a session's worktree: everything descending from its base except
    the base itself, working copies (the session's own, a resolve's fix) and a resolve's
    put-aside work. Empty when the session has no base."""
    base = f"present({bookmark(_BASE_PREFIX + session_id)})"
    return (f"(({base}:: ~ {base}) ~ working_copies()) ~ present({bookmark(_WIP_PREFIX + session_id)})"
            f" ~ present({bookmark(_KEPT_PREFIX + session_id)})")


class JJManagedRepositoryWorktreeDescriptor(_Base, IManagedRepositoryWorktreeDescriptor):
    """An agent session's worktree: BASE (snapshot of the branch folder, bookmark
    mrgr-base-<sid>) → commits C1…Cn → s-<sid>@ (the working copy). BASE is parented on
    root(), so nothing done to the branch's commits ever rewrites it. Opened by its workspace
    (JJManagedRepositoryWorkspaceDescriptor.get_session()), whose folder it snapshots and follows."""

    def __init__(self, workspace: "JJManagedRepositoryWorkspaceDescriptor", session_id: str, path: str,
                 queue: Optional[WriteQueue] = None) -> None:
        self.workspace = workspace
        # This worktree's write queue (see queue.py); views and trials of it share it.
        self.queue = queue or WriteQueue((0, session_id))
        self.repo = workspace.repo
        self.branch = workspace.branch
        self.session_id = session_id
        self.path = path
        # The branch's revisions, as its workspace descriptor names them.
        self.B, self.S, self.W = workspace.B, workspace.S, workspace.W
        self.base_name = _BASE_PREFIX + session_id
        self.wip_name = _WIP_PREFIX + session_id  # exists while a resolve is open
        self.BASE = bookmark(self.base_name)
        self.COMMITS = commits_revset(session_id)
        # The last commit, or the base when there is none.
        self.TIP = f"coalesce(latest(heads({self.COMMITS})), {self.BASE})"
        self.SW = working_copy(f"s-{session_id}")
        self.cfg = _agent_config(session_id)
        self.pin = workspace.pin

    async def get_snapshot_view(self) -> "JJManagedRepositoryWorktreeDescriptor":
        """This worktree as it is now, frozen: the branch folder and this folder are recorded,
        then every read of the view (and of its workspace) is at that operation, whatever is
        written meanwhile. Writes are refused. Files read from disk (a working copy's content)
        are still read live. A view of a view is itself."""
        if self.pin is not None:
            return self
        await self._snapshot_workspace()
        if await self.is_provisioned():
            await self._snapshot()
        pin = OpPin(await self.repo.jj.op_head())
        view = self._pinned(pin)
        view.workspace = self.workspace._pinned(pin)
        return view

    async def get_trial(self, *others) -> "JJManagedRepositoryWorktreeDescriptor":
        """A trial of this worktree and its workspace: both folders are recorded (and those of
        others it will write to), then writes stay off the operation log until integrate().
        provision() and remove() are refused."""
        trial = await super().get_trial(*others)
        trial.workspace = self.workspace._pinned(trial.pin)
        return trial

    async def is_provisioned(self) -> bool:
        """The session has a working copy: its folder, known to the repository as a workspace.
        Without one (a closed session, a task whose workspace went missing) only its commits
        remain: working-copy reads answer "nothing", writes to the folder are skipped."""
        return os.path.isdir(os.path.join(self.path, ".jj")) and await self._exists()

    async def list_changed_files(self, commit_id: Optional[str] = None, compare_with_base: bool = True,
                                 commits: Optional[list[CommitInfo]] = None) -> list[RepositoryChange]:
        """Files changed in the working copy, or with commit_id: the files that commit changes,
        with line counts. compare_with_base: vs the base (net changes of the worktree's commits
        up to it), else vs its parent; commits: its commits as already read at this view (not
        read again). Raises UnknownCommitError (see _pick())."""
        if commit_id:
            changes = commits if commits is not None else await self.list_commits()
            c = self._pick(changes, commit_id)
            if compare_with_base and c is not changes[0]:
                # The net change base..c: the base's files to c's.
                stats = await self.jj.diff_stat(frm=self.BASE, to=commit(c.commit_id))
            else:  # the first commit's parent is the base
                stats = await self.jj.diff_stat(commit(c.commit_id))
            return [RepositoryChange(path=p, entries=[ChangeEntry(marker=ChangeMarker.STAGED, type=kind)],
                                     added=added, removed=removed)
                    for kind, p, added, removed in stats]
        if not await self.is_provisioned():
            return []
        await self._snapshot()
        changes = cli.to_changes(await self.jj.diff_summary(f"{self.SW}-", self.SW), ChangeMarker.UNSTAGED, self.path)
        conflicted = set(await self.jj.conflicts(self.SW))
        for ch in changes:
            if ch.path in conflicted:
                ch.entries = [ChangeEntry(marker=ChangeMarker.CONFLICTED, type=ChangeType.MODIFIED)]
        return changes

    async def list_conflict_files(self, commit_id: Optional[str] = None,
                                  commits: Optional[list[CommitInfo]] = None) -> list[str]:
        """Files conflicted in the working copy by itself (not ones it only carries from a
        conflicted commit below it). With commit_id: the files that commit carries conflicted in
        itself (a jj conflict); commits: its commits
        as already read at this view (not read again).
        Raises UnknownCommitError (see _pick())."""
        if commit_id:
            read = commits if commits is not None else await self.list_commits()
            return await self._commit_conflicts(self._pick(read, commit_id).commit_id)
        if not await self.is_provisioned():
            return []
        await self._snapshot()
        own = await self.jj.conflicts(self.SW)
        if not own:
            return []
        below = set(await self.jj.conflicts(f"{self.SW}-"))
        return [p for p in own if p not in below]

    async def list_added_marker_files(self) -> list[str]:
        if not await self.is_provisioned():
            return []
        await self._snapshot()
        return await self._added_marker_files(f"{self.SW}-", self.SW)

    async def list_commits(self, n: Optional[int] = None, with_conflicts: bool = False,
                           rebased: bool = True) -> list[CommitInfo]:
        if n is not None and n <= 0:
            return []
        if not with_conflicts:
            # Newest first, so --limit keeps the last n; returned oldest first.
            return [_to_commit_info(c) for c in reversed(await self.jj.commits(self.COMMITS, limit=n))]
        if rebased:
            await self._snapshot_workspace()
            if await self.is_provisioned():
                await self._snapshot()
        # The whole chain even for n: a trial copy needs every commit's parents.
        commits = [_to_commit_info(c) for c in reversed(await self.jj.commits(self.COMMITS))]
        if not commits:
            return []
        ids = [c.commit_id for c in commits]
        # Trial results are memoized per (workspace state, commits).
        key = ("chain", self.session_id, await self.jj.id(self.W), tuple(ids)) if rebased else None
        found = self.repo.trial_cache.get(key) if key else None
        if found is None:
            if rebased and await self._behind():
                # Behind the workspace: a trial copy of the commits onto a frozen copy of it,
                # off the operation log (nobody sees it, nothing to roll back).
                trial = await self._trial()
                revs = await trial._duplicate(ids, change(await trial._freeze_workspace()))
                pairs = await trial._conflicted_files(commits, revs)
            else:
                # Up to date, or not rebased: only conflicts the commits carry now.
                pairs = await self._conflicted_files(commits, ids)
            found = {c.change_id: files for c, files in pairs}
            if key:
                self.repo.trial_cache.put(key, found)
        for c in commits:
            c.conflict_files = list(found.get(c.change_id, []))
        return commits if n is None else commits[-n:]

    async def read_diff(self, commit_id: str, compare_with_base: bool = True,
                        commits: Optional[list[CommitInfo]] = None,
                        paths: Optional[list[str]] = None) -> list[tuple[list[tuple], str]]:
        """Raises UnknownCommitError (see _pick())."""
        changes = commits if commits is not None else await self.list_commits()
        c = self._pick(changes, commit_id)
        first = changes[0] if compare_with_base else c  # the first commit's parent is the base
        text = await self.jj.diff_git(frm=f"{commit(first.commit_id)}-", to=commit(c.commit_id), paths=paths)
        return await asyncio.to_thread(cli.split_git_diff, text)

    async def diff_file(self, path: str, commit_id: Optional[str] = None,
                        compare_with_base: bool = True, max_size: Optional[int] = None,
                        bytes: bool = False) -> RepositoryDiff:
        """Raises UnknownCommitError (see _pick())."""
        if commit_id:
            tip = commit(self._pick(await self.list_commits(), commit_id).commit_id)
            base = self.BASE if compare_with_base else f"{tip}-"
            original = await self.jj.file_read(base, path, max_size=max_size, bytes=bytes)
            modified = await self.jj.file_read(tip, path, max_size=max_size, bytes=bytes)
        else:
            original = await self.jj.file_read(f"{self.SW}-", path)
            modified = (await _read_disk(self.path, path), os.path.isfile(safe_abs_path(self.path, path)))
        return RepositoryDiff(path=path, original=original[0], modified=modified[0],
                              original_exists=original[1], modified_exists=modified[1])

    async def status(self) -> SessionStatus:
        if not await self.is_provisioned():
            return SessionStatus(branch=self.branch)  # no working copy: nothing changed, nothing to catch up
        await self._snapshot_workspace()
        await self._snapshot()
        changes = await self.jj.diff_summary(f"{self.SW}-", self.SW)
        behind = await self._behind()
        return SessionStatus(
            branch=self.branch,
            changes=len(changes),
            behind=len(behind),
            resolving=f"{opened.change_id[:12]} '{opened.title}'" if (opened := await self.resolving()) else "",
        )

    @_writes
    async def abandon_commits(self, change_ids: list[str]) -> list[CommitInfo]:
        """Abandon commits of the worktree (change ids or unique prefixes); later commits and the
        working copy are rebased onto what is left. Returns them."""
        changes = await self.list_commits()
        pick: list[CommitInfo] = []
        for cid in change_ids:
            c = self._pick(changes, cid)
            if c not in pick:
                pick.append(c)
        if not pick:
            return []
        await self._refuse_if_resolving()
        if await self.is_provisioned():
            await self._snapshot()  # edits not snapshotted yet move along with the working copy
        await self.jj.abandon(any_of(change(c.change_id) for c in pick))
        await self._update_files()
        return pick

    @_writes
    async def uncommit(self, change_ids: list[str], into: Optional["JJManagedRepositoryWorktreeDescriptor"] = None) -> None:
        """Take commits out of the worktree, their changes folded into a working copy: `into`'s
        (this worktree's or another's); its folder is updated (this one's too: rebased)."""
        if not change_ids:
            return
        changes = await self.list_commits()
        change_ids = [self._pick(changes, c).change_id for c in change_ids]
        target = into or self
        affected = [target] if target is self else [target, self]
        for wt in affected:
            await wt._refuse_if_resolving()
        # Record each folder first: edits not yet snapshotted would otherwise be left out of the
        # rewritten working copy (and vanish from the folder when it is updated).
        for wt in affected:
            if await wt.is_provisioned():
                await wt._snapshot()
        await self.jj.squash(any_of(change(c) for c in change_ids), target.SW, use_destination_message=True)
        for wt in affected:
            await wt._update_files()

    @_writes
    async def describe_change(self, change_id: str, text: str) -> CommitInfo:
        if not (text or "").strip():
            raise ValueError("empty description")
        c = self._pick(await self.list_commits(), change_id)

        async def fn(t):
            await t.jj.describe(change(c.change_id), text.strip())
        await self._rewrite(fn)
        return (await self._find([c.change_id]) or [c])[0]

    @_writes
    async def squash_change(self, change_id: str, into: str = "") -> tuple[CommitInfo, CommitInfo]:
        """Fold a commit into an earlier one (default: the one before it); the
        earlier change keeps its description. Returns (folded, target)."""
        changes = await self.list_commits()
        src = self._pick(changes, change_id)
        idx = changes.index(src)
        if into:
            dst = self._pick(changes, into)
            if changes.index(dst) >= idx:
                raise ValueError("--into must be an earlier change of the task")
        else:
            if idx == 0:
                raise ValueError("this is the first change of the task: there is nothing before it to fold it into")
            dst = changes[idx - 1]

        async def fn(t):
            await t.jj.squash(change(src.change_id), change(dst.change_id), use_destination_message=True)
        await self._rewrite(fn)
        return src, dst

    @_writes
    async def split_change(self, change_id: str, paths: list[str], text: str) -> CommitInfo:
        """Split a commit by files: the given files become a new change (with
        `text`) right before it; the rest stays in the change with its description."""
        if not (text or "").strip():
            raise ValueError("give the new change a description (--message)")
        changes = await self.list_commits()
        c = self._pick(changes, change_id)
        files = {f.path for f in c.files}
        wanted = [p.strip().strip("/") for p in paths if p and p.strip()]
        picked = {f for f in files if any(f == w or f.startswith(w + "/") for w in wanted)}
        unknown = [w for w in wanted if not any(f == w or f.startswith(w + "/") for f in files)]
        if unknown:
            raise ValueError(f"not in that change: {', '.join(unknown)} (its files: {', '.join(sorted(files))})")
        if not picked or picked == files:
            raise ValueError("pick some of the change's files, not all of them")

        # Not `jj split`: it gives the change id to the split-off part, so the rest would get a
        # new id (the Review's drafts and records on the change would follow the wrong part).
        # A new change before it takes the picked files instead: the change keeps its id.
        async def fn(t):
            rev = change(c.change_id)
            await t.jj.new(insert_before=rev, message=text.strip(), edit=False)
            await t.jj.squash(rev, f"({rev})-", sorted(picked))
        await self._rewrite(fn)
        before = {x.change_id for x in changes}
        new = [x for x in await self.list_commits() if x.change_id not in before]
        if len(new) != 1:
            raise RuntimeError(f"split of {c.change_id[:12]}: expected one new change, found {len(new)}")
        return new[0]

    @_writes
    async def move_changes(self, dst: "JJManagedRepositoryWorktreeDescriptor", change_ids: list[str]) -> list[CommitInfo]:
        """Move commits of this worktree (all if none given) on top of dst's last commit, in their
        order, each keeping its description. Refused (nothing changed, ValueError naming the
        files) if a change left behind, a moved one or either working copy would conflict.
        Returns the moved changes as they are in dst."""
        if dst.session_id == self.session_id:
            raise ValueError("source and target are the same")
        changes = await self.list_commits()
        if not changes:
            raise ValueError("no changes to move")
        wanted = {self._pick(changes, i).change_id for i in change_ids}
        pick = [c for c in changes if not change_ids or c.change_id in wanted]

        async def conflicted_files(wt) -> set[str]:
            return await wt._conflicted_files_in(f"({self.BASE}..{self.SW}) | ({dst.BASE}..{dst.SW})")

        await dst._refuse_if_resolving()
        before = await conflicted_files(self)

        async def fn(t):
            tip = await t.jj.id(f"{dst.SW}-")
            await t.jj.rebase(revisions=any_of(change(c.change_id) for c in pick), after=commit(tip))
            files = await conflicted_files(t) - before
            if files:
                raise ValueError(f"moving would leave conflicts in {', '.join(sorted(files))}: nothing was changed")

        await dst._snapshot()
        await self._rewrite(fn)
        return await dst._find([c.change_id for c in pick])

    @_writes
    async def restore_commits(self, commit_ids: list[str]) -> list[CommitInfo]:
        """Put changes back on top of the last commit (copies of the given commits, in order).
        Refused (nothing changed) if a copy conflicts with the commits as they are now."""
        if not commit_ids:
            raise ValueError("nothing to restore")
        copies: list[str] = []

        async def fn(t):
            for cid in commit_ids:
                tip = await t.jj.id(f"{self.SW}-")
                made = await t.jj.duplicate([commit(cid)], after=commit(tip))
                if not made:
                    raise RuntimeError(f"could not restore {cid[:12]}: jj reported no copy")
                copies.append(made[0].change_id)  # change id: stays valid while later copies rebase it
        await self._rewrite(fn)
        found = {c.change_id: c for c in await self.list_commits()}
        return [found[x] for x in (next((k for k in found if k.startswith(c) or c.startswith(k)), "") for c in copies)
                if x in found]

    # Resolve fixes a conflicted commit in place. Open: the session's working-copy commit is put
    # aside under the bookmark mrgr-wip-<sid> and the folder becomes a new commit on top of the
    # conflicted change (its markers on disk). done squashes that fix into the change (jj rebases
    # the later ones and the put-aside work onto it) and returns the folder to the put-aside work;
    # abort returns to it and drops the fix. Nothing else in the repo is touched.
    async def resolving(self) -> Optional[ChainConflict]:
        """The commit open for resolve (None when no resolve is open)."""
        if not await self._bookmark_exists(self.wip_name):
            return None
        found = await self.jj.commits(f"{self.SW}-")
        if not found:
            return ChainConflict(change_id="", title="agent change")
        c = found[0]
        return ChainConflict(change_id=c.change_id, title=(c.description.splitlines() or [""])[0] or "agent change")

    @_writes
    async def resolve_open(self, change_id: str = "") -> ResolveOpened:
        """Open the first (or the given) conflicted commit in the folder, with markers.
        Returns it, with the other conflicted ones in `later`."""
        await self._snapshot()
        await self._refuse_if_resolving()
        found = [c for c in await self._conflicted_now()]
        if not found:
            behind = await self._behind()
            raise ValueError("no change is conflicted: nothing to resolve"
                             + (" (the branch changed since: `mrgr worktree sync` brings it in)" if behind else ""))
        if change_id:
            pick = self._pick(await self.list_commits(), change_id)
            target = next((c for c in found if c.change_id == pick.change_id), None)
            if target is None:
                raise ValueError(f"{pick.change_id[:12]} is not conflicted; conflicted: "
                                 + ", ".join(f"{c.change_id[:12]} '{c.title}'" for c in found))
        else:
            target = found[0]
        wc = await self.jj.id(self.SW)
        await self.jj.bookmark_set(self.wip_name, commit(wc))
        await self.jj.new(change(target.change_id), wc=True)
        return ResolveOpened(change_id=target.change_id, title=target.title, files=target.files,
                             later=[c for c in found if c.change_id != target.change_id])

    @_writes
    async def resolve_done(self) -> ResolveDone:
        """Write the fix in the folder into the open change; later changes and the put-aside work
        are re-applied on top of it. Refused (nothing changed) while its files still have markers.
        Returns it, with the commits still conflicted in `next` (empty: none left)."""
        await self._snapshot()
        opened = await self.resolving()
        if not opened:
            raise ValueError("no resolve is open (`mrgr task resolve` opens the first conflicted change)")
        opened_change = next((c for c in await self.list_commits() if c.change_id == opened.change_id), None)
        if opened_change is None:
            raise RuntimeError(f"the change open for resolve ({opened.change_id[:12]}) is no longer in the worktree")
        files = await self._commit_conflicts(opened_change.commit_id)
        still = set(await self.jj.conflicts(self.SW))
        left = [p for p in files if p in still or _markers(await _read_disk(self.path, p))]
        # The fix itself must not add marker lines anywhere (they would be handed in as text).
        left += [p for p in await self._added_marker_files(f"{self.SW}-", self.SW) if p not in left]
        if left:
            raise ValueError(f"still conflicted: {', '.join(left)} (remove every <<<<<<< / >>>>>>> marker, keeping "
                             "both intents), then `mrgr task resolve --done` again; `--abort` drops the fix")
        await self.jj.squash(self.SW, change(opened_change.change_id), use_destination_message=True, wc=True)
        # The folder = the put-aside work again; the resolve is closed.
        await self.jj.edit(bookmark(self.wip_name))
        await self.jj.bookmark_delete(self.wip_name)
        return ResolveDone(change_id=opened.change_id, title=opened.title, files=opened.files,
                           next=await self._conflicted_now())

    @_writes
    async def resolve_abort(self) -> ChainConflict:
        """Return the folder to the state before `resolve` (the fix in progress is dropped)."""
        opened = await self.resolving()
        if not opened:
            raise ValueError("no resolve is open: nothing to abort")
        # By change id: edits in the folder not yet snapshotted become a new commit of the same
        # change when the folder leaves it; a commit id would miss that one.
        fix = await self.jj.id(self.SW, "change_id")
        # The folder = the put-aside work again; the resolve is closed.
        await self.jj.edit(bookmark(self.wip_name))
        await self.jj.bookmark_delete(self.wip_name)
        try:
            await self.jj.abandon(change(fix))
        except JJError:
            pass  # an empty fix went away when the folder left it
        return opened

    async def provision(self) -> None:
        """Create the worktree's folder and jj workspace if it has none (its base too, from the
        branch folder's current state, when the session has none yet). Work kept by
        remove(keep_work=True) becomes the working copy again."""
        if self.pin is None and os.path.isdir(os.path.join(self.path, ".jj")):
            return  # without waiting for the write queue (asked on every use of the worktree)
        await self._provision()

    @_live_only
    async def remove(self, keep_work: bool = False) -> None:
        """Drop the working copy and delete the folder; the base and commits stay.
        keep_work: the work not committed (edits not yet recorded included) is kept, marked
        mrgr-kept-<session> (not one of the commits), and provision() makes it the working copy
        again; a resolve in progress stays open with it. Otherwise that work, kept work from
        before, and a resolve's put-aside work are dropped.
        Cut short (a crash), run again it finishes: the repository's part is one trial, kept
        whole or not at all; the folder goes last (live only: a trial can't take that back)."""
        kept = _KEPT_PREFIX + self.session_id
        if keep_work and await self._exists() and os.path.isdir(os.path.join(self.path, ".jj")):
            await _record(self.jj)  # live: the folder's edits not yet recorded go into its working copy
        t = await self._trial()
        resolving = await t._bookmark_exists(self.wip_name)
        if await t._exists():
            found = await t.jj.commits(self.SW)
            wc = found[0].change_id if found else ""
            # During a resolve its fix is kept even empty: the resolve goes on from it. The mark
            # also stops jj from dropping it with the forgotten workspace.
            if wc and keep_work and (not found[0].empty or resolving):
                await t.jj.bookmark_set(kept, change(wc))
            await t.jj.workspace_forget(f"s-{self.session_id}")
            if wc and not await t._bookmark_exists(kept):
                # Once forgotten it is no working copy: left, it would count as a commit.
                try:
                    await t.jj.abandon(change(wc))
                except JJError:
                    pass
        if not keep_work:
            for name in (kept, self.wip_name):  # kept work from an earlier move; a resolve's put-aside work
                if await t._bookmark_exists(name):
                    try:
                        await t.jj.abandon(bookmark(name))
                    except JJError:
                        pass
                    if await t._bookmark_exists(name):
                        await t.jj.bookmark_delete(name)
        await t.integrate()
        await asyncio.to_thread(shutil.rmtree, self.path, True)

    @_writes
    async def forget(self) -> None:
        """Drop the base and commits for good (and any kept or put-aside work)."""
        jj = self.jj
        if await self._bookmark_exists(self.base_name):
            try:
                await jj.abandon(f"{self.BASE}::")
            except JJError:
                logger.debug("jj: abandon of session %s work failed", self.session_id, exc_info=True)
        if await self._bookmark_exists(self.wip_name):  # work put aside by an open resolve
            try:
                await jj.abandon(bookmark(self.wip_name))
            except JJError:
                logger.debug("jj: abandon of session %s put-aside work failed", self.session_id, exc_info=True)
        kept = _KEPT_PREFIX + self.session_id  # kept work (abandoned with base::)
        for name in (self.base_name, _LEGACY_HANDED_PREFIX + self.session_id, self.wip_name, kept):
            if await self._bookmark_exists(name):
                await jj.bookmark_delete(name)

    @_writes
    async def commit(self, message: str, amend: Optional[str] = None) -> str:
        """Commit the working copy as ONE new commit on top of the last one (amend: fold it into
        that commit, which must be the last one). Returns the change id holding the work, ""
        when there is nothing to commit."""
        await self._refuse_if_resolving()
        conflicted = await self.list_conflict_files()  # records the folder first
        if conflicted:
            raise ConflictMarkersError(files=conflicted)
        if not await self.jj.diff_summary(f"{self.SW}-", self.SW):
            return ""
        if amend:
            last = await self.list_commits(n=1)
            if not last or last[0].change_id != amend:
                raise ValueError(f"{amend[:12]} is not the last commit: nothing to fold into")
            await self.jj.squash(self.SW, change(amend), use_destination_message=True, wc=True)
            return amend
        wc = await self.jj.id(self.SW, "change_id")
        await self.jj.describe(self.SW, message.strip() or "agent changes", wc=True)
        await self.jj.new(self.SW, wc=True)
        return wc

    @_writes
    async def sync(self, strict: bool = False) -> list[str]:
        """Catch up with the branch folder: a new base with its current state, the commits and
        the working copy rebased onto it (the old base abandoned), the folder written. Commits
        that conflict stay conflicted, in order (list_commits(with_conflicts=True)). strict: if a commit
        would conflict, nothing changes (status().behind stays > 0). Nothing to do while a
        resolve is open or when the session is up to date (a working copy rewritten elsewhere
        is still written to the folder). Returns the files the working copy conflicts in by
        itself."""
        await self._snapshot_workspace()
        await self._snapshot()
        if await self.resolving():
            return []  # a commit is being fixed: the branch comes in after done / abort
        if not await self._behind():
            return []
        # On a trial: kept by integrate(), dropped when strict finds a conflict.
        t = await self._trial()
        old_base = await t.jj.id(self.BASE, "change_id")
        new_base = await t._freeze_workspace()
        await t.jj.rebase(source=f"roots({self.BASE}..{self.SW})", onto=change(new_base))
        if strict:
            # The commits on the new base (the base bookmark still names the old one here).
            moved = f"(({change(new_base)}:: ~ {change(new_base)}) ~ working_copies()) ~ present({bookmark(self.wip_name)})"
            if await t.jj.exists(f"({moved}) & conflicts()"):
                return []
        await t.jj.bookmark_set(self.base_name, change(new_base))
        await t.jj.abandon(change(old_base))
        await t.integrate()
        return await self.list_conflict_files()

    async def _record_folders(self) -> None:
        """Before a write: the branch folder (it follows it; not waiting for a branch write:
        then as last recorded) and its own, when it has one."""
        await self.workspace._snapshot()
        if await self.is_provisioned():
            await super()._record_folders()

    @_live_only
    async def _provision(self) -> None:
        if os.path.isdir(os.path.join(self.path, ".jj")):
            return
        repo, jj = self.repo, self.jj
        # Never take the name from a live workspace in another folder (a task moved there).
        root = (await repo.jj.workspaces()).get(f"s-{self.session_id}", ("", ""))[1]
        if root and os.path.realpath(root) != os.path.realpath(self.path) and os.path.isdir(os.path.join(root, ".jj")):
            raise ValueError(f"workspace s-{self.session_id} lives in {root}, not in {self.path}")
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        kept_name = _KEPT_PREFIX + self.session_id
        if root:
            # Its folder went missing: work it had recorded is kept (forgotten, it would count as
            # a commit), and becomes the new folder's working copy below.
            logger.info("jj: workspace s-%s lost its folder %s: recreating it", self.session_id, self.path)
            found = await jj.commits(self.SW)
            if found and not found[0].empty and not await repo._local_bookmark_exists(kept_name):
                await jj.bookmark_set(kept_name, change(found[0].change_id))
        try:
            await jj.workspace_forget(f"s-{self.session_id}")
        except JJError:
            pass
        at = bookmark(kept_name) if await repo._local_bookmark_exists(kept_name) else ""
        if at:
            base = at
        elif await repo._local_bookmark_exists(self.base_name):
            base = self.TIP
        else:
            await self.workspace._record_folders()
            base = change(await self._freeze_workspace())
            await jj.bookmark_create(self.base_name, base)
        await JJManager(repo.root, self.cfg).workspace_add(f"s-{self.session_id}", base, self.path, cwd=repo.root)
        if at:
            # The kept work is the working copy again, not one of the worktree's commits (the empty
            # working copy `workspace add` made on top of it goes away when left).
            await jj.edit(at)
            await jj.bookmark_delete(kept_name)

    async def _behind(self) -> list[tuple[ChangeType, str]]:
        """(type, path) of the files that changed on the branch since the worktree's base, as the
        branch folder was last recorded (_snapshot_workspace() first). Read by git, by jj when one
        of the two commits carries a conflict or git fails."""
        states = await self.jj.conflict_states(self.BASE, self.W)
        if len(states) != 2:
            return await self.jj.diff_summary(self.BASE, self.W)
        (base, base_conflict), (tip, tip_conflict) = states
        found = self.repo.behind_cache.get((base, tip))
        if found is None:
            if not (base_conflict or tip_conflict):
                try:
                    found = await self.jj.diff_summary_git(self.repo._git_dir(), base, tip)
                except (JJError, OSError) as e:
                    logger.warning("reading the changed files with git failed, using jj: %s", e)
            if found is None:
                found = await self.jj.diff_summary(commit(base), commit(tip))
            self.repo.behind_cache.put((base, tip), found)
        return found

    async def _exists(self) -> bool:
        """Whether jj knows the session's workspace (its folder may be gone)."""
        return f"s-{self.session_id}" in await self.jj.workspaces()

    async def _snapshot_workspace(self) -> None:
        if self.pin is None:  # a trial copy's workspace may still be the live one
            await self.workspace._snapshot()

    async def _freeze_workspace(self) -> str:
        """A new commit on root() holding the workspace's working copy (W: the branch folder as
        last recorded, staged and unstaged edits included), checked out nowhere: a copy that
        nothing the user does moves (a worktree's base). Returns its change id."""
        base = await self.jj.new("root()", message="mrgr:base", edit=False)
        await self.jj.restore(self.W, change(base))
        return base

    async def _conflicted_now(self) -> list[ChainConflict]:
        """Commits conflicted as they are now (no trial against a newer workspace)."""
        return [ChainConflict(change_id=c.change_id, title=c.title, files=c.conflict_files)
                for c in await self.list_commits(with_conflicts=True, rebased=False) if c.conflict_files]

    async def _conflicted_files(self, changes: list[CommitInfo], revs: list[str]) -> list[tuple[CommitInfo, list[str]]]:
        """(change, conflicted files it touches) for each change with a conflict. revs: what to
        check for each change: the commit itself, or its trial copy (rebased elsewhere). A change
        conflicts in what it carries conflicted in itself (_commit_conflicts()), and a copy also
        in the files it touches that the copy is conflicted in."""
        copies = [r for c, r in zip(changes, revs) if r != c.commit_id]
        bad = await self.jj.ids(f"({any_of(commit(r) for r in copies)}) & conflicts()") if copies else []
        # Their own files from the commits as read (no jj call per commit for them).
        own = await self._commits_conflicts({c.commit_id: {f.path for f in c.files} for c in changes})
        found = []
        for c, rev in zip(changes, revs):
            files = own[c.commit_id]
            if rev != c.commit_id and any(b.startswith(rev) or rev.startswith(b) for b in bad):
                touched = {f.path for f in c.files}
                files += [p for p in await self._conflicts_touching(commit(rev), touched) if p not in files]
            if files:
                found.append((c, files))
        return found

    async def _conflicted_files_in(self, revset: str) -> set[str]:
        """Files conflicted in any commit of revset."""
        files: set[str] = set()
        for rev in await self.jj.ids(f"({revset}) & conflicts()"):
            files |= set(await self.jj.conflicts(commit(rev)))
        return files

    @staticmethod
    def _pick(changes: list[CommitInfo], cid: str) -> CommitInfo:
        """The commit of changes that cid (a change or commit id, or a prefix of one) names.
        Raises UnknownCommitError when none does, ValueError when several do."""
        cid = (cid or "").strip()
        match = [c for c in changes if cid and (c.change_id.startswith(cid) or c.commit_id.startswith(cid))]
        if not match:
            raise UnknownCommitError(f"no commit {cid!r} in this worktree")
        if len(match) > 1:
            raise ValueError(f"change id {cid!r} is ambiguous: give more characters")
        return match[0]

    async def _find(self, change_ids: list[str]) -> list[CommitInfo]:
        """The worktree's commits with the given (full) change ids, in order."""
        wanted = set(change_ids)
        return [c for c in await self.list_commits() if c.change_id in wanted]

    async def _rewrite(self, fn) -> None:
        """Rewrite the commits on a trial and keep it unless it raises or conflicts a file that
        wasn't conflicted before. fn(t): the rewrite, run on the trial t."""
        await self._snapshot()
        await self._refuse_if_resolving()
        before = await self._conflicted_files_in(f"{self.BASE}..{self.SW}")
        t = await self._trial()
        await fn(t)
        new = await t._conflicted_files_in(f"{self.BASE}..{self.SW}") - before
        if new:
            raise ValueError(f"that would leave conflicts in {', '.join(sorted(new))} (a later change or your work in "
                             "progress touches the same lines): nothing was changed")
        await t.integrate()

    async def _refuse_if_resolving(self) -> None:
        opened = await self.resolving()
        if opened:
            raise ResolveOpenError(change_id=opened.change_id, title=opened.title)

    async def _update_files(self) -> None:
        """Write the session's working-copy commit to disk after it was rewritten elsewhere
        (not on a trial: integrate() does it)."""
        if self.pin is not None or not await self.is_provisioned():
            return
        try:
            await self.jj.update_stale()
        except JJError as e:
            logger.debug("jj: update-stale of %s: %s", self.session_id, e)
