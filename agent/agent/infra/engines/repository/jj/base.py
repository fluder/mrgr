"""Shared helpers of the jj-driven managed repository engine (constants, parsers, _Base).

Graph per branch B (see shared/interfaces/managed_repository_engine.py):

    B ── S (index, bookmark mrgr-index-<slug>) ── W (workspace b-<slug>)

    root() ── Base (snapshot of W, bookmark mrgr-base-<session>) ── C1 … Cn (the
              worktree's commits) ── @ (workspace s-<session>)

Worktree bases are snapshots parented on root(), never descendants of the branch, so
nothing done to the branch's commits rewrites a running worktree. A workspace opens its
worktrees (get_session) but its own operations never read them: it lands commits it is given. Which commits were handed
in for review, and by whom, is the app layer's (its local storage), never in the repo.
"""
from __future__ import annotations

import asyncio
import copy
import functools
import os
import re
from typing import TYPE_CHECKING, Optional

from agent.log import git as logger
from agent.shared.types.repository import ChangeMarker, Commit, CommitInfo, ReadOnlyViewError
from agent.utils import safe_abs_path
from agent.utils.git import git_branch_slug

from . import cli
from .cli import (
    JJCommit,
    JJError,
    JJManager,
    OpPin,
    commit,
    any_of,
    toml,
)
from .queue import WriteQueue, run_on

if TYPE_CHECKING:
    from .repository import JJManagedRepositoryDescriptor


# Repos written before hand-in state moved out of the repository kept a bookmark
# mrgr-handed-<id> per session: deleted on open.
_LEGACY_HANDED_PREFIX = "mrgr-handed-"
_INDEX_PREFIX = "mrgr-index-"
_BASE_PREFIX = "mrgr-base-"
# Set while a resolve has a commit of a session's worktree open: points at the session's working
# copy before the resolve, put aside until done / abort.
_WIP_PREFIX = "mrgr-wip-"
# Set while a session has no folder but kept its work not committed (session.remove(
# keep_work=True)): that working-copy commit, made the working copy again by provision().
_KEPT_PREFIX = "mrgr-kept-"
# Bookmarks that are not branches of the user.
_OWN_PREFIXES = (_INDEX_PREFIX, _BASE_PREFIX, _LEGACY_HANDED_PREFIX, _WIP_PREFIX, _KEPT_PREFIX)

def _slug(branch: str) -> str:
    return git_branch_slug(branch)


def _agent_config(session_id: str) -> dict[str, str]:
    return {
        "user.name": toml(f"agent {session_id[:8]}"),
        "user.email": toml(f"agent+{session_id}@mrgr.local"),
    }


def _to_commit_info(c: JJCommit) -> CommitInfo:
    return CommitInfo(
        change_id=c.change_id, commit_id=c.commit_id, description=c.description,
        author=c.author_name, timestamp=float(c.author_time),
        files=cli.to_changes(c.summary, ChangeMarker.STAGED),
    )


def _to_commit(c: JJCommit) -> Commit:
    from agent.shared.types.repository import Signature
    desc = c.description
    return Commit(
        id=c.commit_id,
        short_id=c.commit_id[:8],
        summary=desc.splitlines()[0] if desc else "",
        message=desc,
        author=Signature(name=c.author_name, email=c.author_email, time=c.author_time, offset=0),
        committer=Signature(name=c.committer_name, email=c.committer_email, time=c.committer_time, offset=0),
        parent_ids=c.parents,
        tree_id="",
    )


async def _read_disk(root: str, path: str) -> str:
    full = safe_abs_path(root, path)

    def _read() -> str:
        try:
            with open(full, encoding="utf-8", errors="replace") as f:
                return f.read()
        except (FileNotFoundError, IsADirectoryError, OSError):
            return ""
    return await asyncio.to_thread(_read)


_MARKER_RE = re.compile(r"^(<{7}|>{7})( |$)", re.M)


def _markers(text: str) -> int:
    """Conflict marker lines (<<<<<<< / >>>>>>>, git or jj style) in a file's text."""
    return len(_MARKER_RE.findall(text or ""))


_GIT_FILE_RE = re.compile(r"^diff --git a/(.*) b/(.*)$")


def _git_marker_counts(text: str) -> dict[str, tuple[int, int]]:
    """path -> (marker lines added, marker lines removed) from `jj diff --git` output.
    Renamed / copied files (old content under another path) and binary files (no line diff)
    are left out: the caller reads those files whole."""
    counts: dict[str, list[int]] = {}
    moved: set[str] = set()
    current: Optional[list[int]] = None
    path = ""
    in_hunk = False
    for line in text.split("\n"):  # not splitlines(): a "\r" stays part of its line, as in _markers
        m = _GIT_FILE_RE.match(line)
        if m:
            path = m.group(2)
            current = counts.setdefault(path, [0, 0])
            in_hunk = False
            continue
        if current is None:
            continue
        if not in_hunk and line.startswith(("rename from ", "copy from ", "Binary files ", "GIT binary patch")):
            moved.add(path)
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line[:1] in ("+", "-") and _MARKER_RE.match(line[1:]):
            current[0 if line[0] == "+" else 1] += 1
    return {p: (a, r) for p, (a, r) in counts.items() if p not in moved}


# A write whose folder got edits while it ran runs again (fresh trial, the edits recorded).
_WRITE_TRIES = 3


# Raised by integrate() (the app retries on it): shared so the app layer can catch it.
from agent.shared.types.repository import FolderChangedError  # noqa: E402


def _writes(fn):
    """Marks a write: refused on a snapshot view. On a trial it runs right away. Live, it is
    one job on the write queues of its descriptor and of the live descriptors passed to it
    (another worktree it writes into, the worktree a workspace lands from): it runs on a trial
    of them, published at its end (kept whole, or not at all when it raises); refused because
    a folder got edits meanwhile, it runs again."""
    @functools.wraps(fn)
    async def wrapper(self: "_Base", *args, **kwargs):
        self._refuse_if_view(fn.__name__)
        if self.pin is not None:
            return await fn(self, *args, **kwargs)
        others = [a for a in (*args, *kwargs.values()) if isinstance(a, _Base) and a.pin is None and a is not self]

        async def job():
            for attempt in range(1, _WRITE_TRIES + 1):
                t = await self.get_trial(*others)
                on_trial = {id(o): o._pinned(t.pin) for o in others}
                result = await fn(t, *(on_trial.get(id(a), a) for a in args),
                                  **{k: on_trial.get(id(v), v) for k, v in kwargs.items()})
                try:
                    await t.integrate()
                    return result
                except FolderChangedError as e:
                    if attempt == _WRITE_TRIES:
                        raise
                    logger.info("jj: %s: %s: try %d", fn.__name__, e, attempt + 1)
        return await run_on([self.queue, *(o.queue for o in others)], job)
    return wrapper


async def _record(jj: JJManager) -> None:
    """Snapshot a folder (jj: run in it); one rewritten from elsewhere is brought up to date."""
    try:
        await jj.snapshot()
    except JJError as e:
        if not e.stale:
            raise
        await jj.update_stale()


def _same_op(a: str, b: str) -> bool:
    """Whether two operation ids (short or full) name the same operation."""
    return bool(a) and bool(b) and (a.startswith(b) or b.startswith(a))


def _live_only(fn):
    """Marks a write a trial can't take back (folders, remotes): refused on views and trials.
    Runs live, as one job on its descriptor's write queue."""
    @functools.wraps(fn)
    async def wrapper(self: "_Base", *args, **kwargs):
        self._refuse_if_view(fn.__name__)
        if self.pin is not None:
            raise ReadOnlyViewError(f"{fn.__name__}: refused on a trial (it writes folders or a remote, which a "
                                    "trial can't take back): do it on the live descriptor")
        return await self.queue.run(lambda: fn(self, *args, **kwargs))
    return wrapper


class _Base:
    repo: "JJManagedRepositoryDescriptor"
    path: str
    cfg: Optional[dict[str, str]] = None  # jj config for commands run for this workspace (a session's agent identity)
    # Set on a snapshot view (get_snapshot_view()) and on a trial (get_trial(), _trial()): every jj
    # command of this descriptor runs at the pinned operation. None: the repository as it is now.
    pin: Optional[OpPin] = None

    queue: WriteQueue  # this workspace's / worktree's write queue (see queue.py)

    async def get_trial(self, *others: "_Base"):
        """A trial of this descriptor: its folder(s) and those of others (descriptors it will
        also write to) are recorded first, then writes stay off the operation log until
        integrate(). The trial's owners: this descriptor's queue and theirs."""
        if self.pin is None:
            for d in (self, *others):
                await d._record_folders()
        return await self._trial(*others)

    @property
    def jj(self) -> JJManager:
        """jj for this descriptor, with its config and pin: run from the repo root, working-copy
        commands (wc=True) in its folder."""
        return JJManager(self.repo.root, self.cfg, self.pin, folder=self.path)

    @property
    def snapshot_op(self) -> Optional[str]:
        """The operation a snapshot view reads at (None: not a view)."""
        return self.pin.op if self.pin is not None and not self.pin.off_log else None

    @property
    def is_trial(self) -> bool:
        """Whether this descriptor is a trial (get_trial())."""
        return self.pin is not None and self.pin.off_log

    async def integrate(self) -> None:
        """Keep this trial's writes: add them to the operation log (or to the parent trial) and
        update the folders they rewrote. Writes made meanwhile elsewhere (other queues) are
        merged in: a write method makes and integrates its trial inside one job, so no other
        write to them runs in between; a caller that makes a trial itself (the app layer) keeps
        other writers of the same commits away itself. Publishing is a job on the owners'
        queues. Raises
        FolderChangedError, changing nothing, if a folder the trial rewrote got edits it doesn't
        hold (try again on a new trial); RuntimeError if the parent trial moved on. The trial
        stays usable."""
        pin = self.pin
        if pin is None or not pin.off_log:
            raise ValueError("integrate: not a trial (see get_trial())")
        if pin.op == pin.start:
            return  # nothing written since the start or the last integrate()
        if pin.parent is not None:
            if not _same_op(pin.parent.op, pin.start):
                raise RuntimeError("integrate: the trial this one was made from moved on meanwhile: nothing was changed")
            pin.parent.op = pin.op
        else:
            async def publish():
                await self._integrate_into_log(pin)
                await self._after_integrate()
            await run_on(pin.owners or (self.queue,), publish)
        pin.start = pin.op

    def _pinned(self, pin: OpPin):
        """A copy of this descriptor whose jj commands all run at pin."""
        other = copy.copy(self)
        other.pin = pin
        return other

    async def _trial(self, *others: "_Base"):
        """A trial copy of this descriptor, starting at its current state; folders are not
        recorded first (get_trial() does that). On a trial: a nested one (integrate() continues
        the parent)."""
        if self.is_trial:
            return self._pinned(OpPin(self.pin.op, off_log=True, start=self.pin.op, parent=self.pin))
        owners = tuple(dict.fromkeys(d.queue for d in (self, *others)))
        start = self.pin.op if self.pin is not None else await self.repo.jj.op_head()
        return self._pinned(OpPin(start, off_log=True, start=start, owners=owners))

    async def _after_integrate(self) -> None:
        """Repairs after this trial's writes joined the operation log (merged with others)."""

    async def _integrate_into_log(self, pin: OpPin) -> None:
        root = self.repo.root
        before = await JJManager(root, pin=OpPin(pin.start)).workspaces()
        after = await JJManager(root, pin=OpPin(pin.op)).workspaces()
        # Folders whose working copy the trial rewrote: updated from it once integrated, so it
        # must hold all their edits. Record them now: new edits show as a moved working copy.
        rewritten = {name: folder for name, (wc, folder) in after.items()
                     if before.get(name, ("", ""))[0] != wc and os.path.isdir(os.path.join(folder, ".jj"))}
        for folder in rewritten.values():
            await _record(JJManager(folder))
        now = await self.repo.jj.workspaces()
        moved = [folder for name, folder in rewritten.items() if now.get(name, ("", ""))[0] != before[name][0]]
        if moved:
            raise FolderChangedError(f"{', '.join(moved)} changed while this ran: nothing was changed, try again")
        await self.repo.jj.op_integrate(pin.op)
        for name, folder in rewritten.items():
            try:
                await JJManager(folder).update_stale()
            except JJError as e:
                logger.debug("jj: update-stale of %s after integrate: %s", name, e)

    def _refuse_if_view(self, what: str) -> None:
        if self.snapshot_op is not None:
            raise ReadOnlyViewError(f"{what}: refused, a snapshot view of the repository is read-only "
                                  f"(pinned at operation {self.snapshot_op[:12]})")

    async def _bookmark_exists(self, name: str) -> bool:
        """Whether a local bookmark exists (at this descriptor's pin)."""
        return name in await self.jj.bookmarks([name])

    async def _file_at(self, rev: str, path: str) -> str:
        try:
            return await self.jj.file_show(rev, path)
        except JJError:
            return ""

    async def _conflicts_touching(self, rev: str, touched: set[str]) -> list[str]:
        return [p for p in await self.jj.conflicts(rev) if p in touched]

    async def _snapshot(self) -> None:
        """Record this descriptor's folder (and bring it up to date if another workspace rewrote
        it). Nothing on a pinned descriptor (a view recorded its folders when it was made, a trial
        never looks at them), nor while a job of another caller is on its write queue (reads see
        the folder as last recorded)."""
        if self.pin is not None:
            return
        await self.queue.run_if_idle(lambda: _record(self.jj))

    async def _record_folders(self) -> None:
        """Before a write: record this descriptor's folder (a job on its queue: part of the
        write's own job when it runs in one). Live only."""
        await self.queue.run(lambda: _record(self.jj))

    async def _duplicate(self, commit_ids: list[str], onto: str) -> list[str]:
        """Copy commits onto `onto` (their own diffs; relations inside the set are kept).
        Returns the copies' commit ids in the order of commit_ids."""
        copies = {d.source_commit: d.commit_id for d in await self.jj.duplicate([commit(c) for c in commit_ids], onto=onto)}
        result = []
        for c in commit_ids:
            match = next((v for k, v in copies.items() if c.startswith(k) or k.startswith(c)), None)
            if match is None:
                raise RuntimeError(f"could not find the copy of {c} among the duplicated commits")
            result.append(match)
        return result

    async def _touched(self, commit_ids: list[str]) -> dict[str, set[str]]:
        """commit id -> files the commit changes (its own diff)."""
        if not commit_ids:
            return {}
        found = {c.commit_id: {p for _, p in c.summary} for c in await self.jj.commits(any_of(commit(c) for c in commit_ids))}
        return {c: next((v for k, v in found.items() if k.startswith(c) or c.startswith(k)), set()) for c in commit_ids}

    async def _commit_conflicts(self, commit_id: str) -> list[str]:
        """Files the commit carries conflicted in itself: a jj conflict in its own commit (an
        earlier rebase made it). Conflict marker lines committed as plain text are not looked
        for here: a hand-in that adds them is refused (_added_marker_files()).
        Depends only on the commit (its id covers its content and parents): memoized per repo."""
        cached = self.repo.broken_cache.get(commit_id)
        if cached is not None:
            return list(cached)
        return (await self._commits_conflicts(await self._touched([commit_id])))[commit_id]

    async def _commits_conflicts(self, touched: dict[str, set[str]]) -> dict[str, list[str]]:
        """_commit_conflicts() of many commits at once: commit id -> files. touched: commit id ->
        files the commit changes (its own diff, e.g. CommitInfo.files). The ones not memoized are
        asked together which carry a jj conflict (one call); the conflicted files are listed only
        for those."""
        result: dict[str, list[str]] = {}
        todo: list[str] = []
        for cid in touched:
            cached = self.repo.broken_cache.get(cid)
            if cached is not None:
                result[cid] = list(cached)
            else:
                todo.append(cid)
        if not todo:
            return result
        try:
            bad = await self.jj.ids(f"({any_of(commit(c) for c in todo)}) & conflicts()")
        except JJError:  # e.g. one of them is gone: each one alone
            bad = [b for c in todo for b in await self.jj.ids(f"{commit(c)} & conflicts()")]
        for cid in todo:
            # Only its own files: a conflict carried from its parent (files this one doesn't
            # touch) is the parent's, not this one's.
            carries = any(b.startswith(cid) or cid.startswith(b) for b in bad)
            broken = await self._conflicts_touching(commit(cid), touched[cid]) if carries else []
            self.repo.broken_cache.put(cid, list(broken))
            result[cid] = broken
        return result

    async def _added_marker_files(self, frm: str, to: str) -> list[str]:
        """Files in which `to` has more conflict marker lines (<<<<<<< / >>>>>>> as plain text)
        than `frm`: one git diff gives the marker lines added and removed per file; a file not in
        it by its plain path (renamed/copied, binary, quoted name) is read whole at both."""
        touched = [p for _, p in await self.jj.diff_summary(frm, to)]
        if not touched:
            return []
        try:
            markers = _git_marker_counts(await self.jj.diff_git(frm=frm, to=to))
        except JJError:
            markers = {}  # every file below falls back to reading both versions
        found = []
        for path in sorted(touched):
            if path in markers:
                added, removed = markers[path]
                if added > removed:
                    found.append(path)
            elif _markers(await self._file_at(to, path)) > _markers(await self._file_at(frm, path)):
                found.append(path)
        return found



