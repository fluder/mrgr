from __future__ import annotations

import re
from typing import TYPE_CHECKING, Optional

from common import Observable
from pydantic import Field, PrivateAttr

from agent.shared.exposure import cli_exposed, ui_exposed
from agent.shared.types.repository import (
    Decision,
    RepositoryChange,
    ResolveOpenError,
    ReviewDecision,

)

from .state import refuse_while_submitting

if TYPE_CHECKING:
    from .managed_repository_worktree import ManagedRepositoryWorktree

_TRAILER_RE = re.compile(r"^Mrgr-[A-Za-z-]+: ")


class ManagedRepositoryCommit(Observable):
    """One handed-in change of a changeset (a commit of the session's worktree)."""

    change_id: str
    seq_number: int = 0
    commit_id: str
    description: str
    author: str = ""
    timestamp: float = 0.0
    files: list[RepositoryChange] = Field(default_factory=list)
    review: list[ReviewDecision] = Field(default_factory=list)
    # The conflict check runs after the rest of the changeset is read: "pending" until it ends,
    # then "done" (conflict, conflict_files and conflict_reason are valid) or "error" (it failed;
    # the next refresh checks again). A kept change keeps its last result while a new check runs.
    conflict_state: str = "pending"
    conflict: bool = False
    conflict_files: list[str] = Field(default_factory=list)
    conflict_reason: str = ""
    # Its own conflicts with the branch now (as if rebased onto it), as of the last
    # worktree.read_chain_conflicts(); conflict_files above is the Review's richer view.
    branch_conflicts: list[str] = Field(default_factory=list)

    _worktree: Optional["ManagedRepositoryWorktree"] = PrivateAttr(default=None)

    @property
    def title(self) -> str:
        return (self.description or "agent change").splitlines()[0]

    @ui_exposed
    async def set_review_decision(self, path: str, decision: Decision, reason: str = "") -> list[ReviewDecision]:
        """The user's draft decision on one of its files (a rejection needs a reason). Returns
        this change's drafts."""
        decision = Decision(decision)
        if decision is Decision.REJECT and not reason.strip():
            raise ValueError("a rejection needs a reason")
        refuse_while_submitting(self._worktree.state, self._worktree.name)
        self.review = [d for d in self.review if d.path != path] + [
            ReviewDecision(path=path, decision=decision, reason=reason.strip())]
        self._worktree.state.set_decisions_for(self.change_id, self.review)
        self._worktree.state.decided_again(self.change_id)
        await self._worktree._held_state.save()
        return self.review

    @ui_exposed
    async def clear_review_decision(self, path: Optional[str] = None) -> list[ReviewDecision]:
        """Clear the user's draft decision on one of its files (no path: on all of them).
        Returns this change's drafts."""
        refuse_while_submitting(self._worktree.state, self._worktree.name)
        self.review = [] if path is None else [d for d in self.review if d.path != path]
        self._worktree.state.set_decisions_for(self.change_id, self.review)
        self._worktree.state.decided_again(self.change_id)
        await self._worktree._held_state.save()
        return self.review

    @ui_exposed
    async def forget_review(self) -> None:
        """Clear all draft decisions on this change."""
        refuse_while_submitting(self._worktree.state, self._worktree.name)
        self.review = []
        self._worktree.state.set_decisions_for(self.change_id, [])
        self._worktree.state.decided_again(self.change_id)
        await self._worktree._held_state.save()

    @cli_exposed
    async def describe(self, text: str) -> str:
        """New description (its provenance trailers are kept). Returns its change id."""
        if not (text or "").strip():
            raise ValueError("empty description")
        self._assert_belongs()
        self._worktree._check_agent_write()
        await self._worktree._desc.describe_change(self.change_id, self._with_trailers(text))
        await self._worktree._update_status()
        return self.change_id

    @cli_exposed
    async def squash(self, into: str = "") -> tuple[str, str]:
        """Fold it into an earlier change of its changeset (default: the one before it). Returns
        the titles (folded, target)."""
        self._assert_belongs()
        self._worktree._check_agent_write()
        folded, target = await self._worktree._desc.squash_change(self.change_id, into)
        await self._worktree._update_status()
        return folded.title, target.title

    @cli_exposed
    async def split(self, paths: list[str], message: str) -> str:
        """Move the given files of it into a new change (message) right before it."""
        self._assert_belongs()
        self._worktree._check_agent_write()
        if not (message or "").strip():
            raise ValueError("give the new change a description (--message)")
        new = await self._worktree._desc.split_change(self.change_id, paths, self._with_trailers(message))
        await self._worktree._update_status()
        return f"{len(new.files)} file(s) moved into a new change before it"

    @cli_exposed
    async def drop(self, reason: str = "", *, strict: bool = False, also: Optional[list[str]] = None) -> list[str]:
        """Remove it for good, with the changes of its changeset in also (change ids), in one engine
        write; they are recorded as dropped (restorable). Not in a task folder: a task's changes
        are dropped by its task (`mrgr task drop <task>`: _drop())."""
        if self._worktree is not None and self._worktree._is_task:
            raise ValueError("this is a task folder: give the task id (`mrgr task drop <task> …`)")
        return await self._drop(reason, strict=strict, also=also)

    async def _drop(self, reason: str = "", *, strict: bool = False, also: Optional[list[str]] = None) -> list[str]:
        """drop(), in a task folder too."""
        self._assert_belongs()
        worktree = self._worktree
        worktree._check_agent_write()
        session = worktree._desc
        if (status := await session.status()).resolving:
            cid, _, title = status.resolving.partition(" ")
            raise ResolveOpenError(change_id=cid, title=title.strip("'"))
        picked = [self, *(self._sibling(c) for c in dict.fromkeys(also or []) if c != self.change_id)]
        ids = [c.change_id for c in picked]
        gone_files = {f.path for c in picked for f in c.files}
        if strict:
            dropped: set[str] = set()
            for c in worktree.commits.values():
                files = {f.path for f in c.files}
                if c.change_id in ids:
                    dropped |= files
                elif files & dropped:
                    raise ValueError(f"'{c.title}' builds on a change you drop ({', '.join(sorted(files & dropped))}): drop it too")
        editing = {c.path for c in await session.list_changed_files()} & gone_files  # none without a working copy
        if editing:
            raise ValueError(f"the work not handed in edits {', '.join(sorted(editing))} of the change(s) dropped: "
                             "hand it in (and drop that too) or revert it first")
        gone = await session.abandon_commits(ids)
        gone_ids = {c.change_id for c in gone}
        worktree.state.add_dropped(gone, reason)
        if any(c.review for c in picked):
            for c in picked:
                c.review = []
        worktree.state.drop_decisions(gone_ids)
        await worktree._held_state.save()
        await worktree._update_status()
        return [f"'{c.title}'" for c in gone]

    def _sibling(self, change_id: str) -> "ManagedRepositoryCommit":
        """Another handed-in change of its worktree."""
        commit = self._worktree.commits.get(change_id)
        if commit is None:
            raise ValueError(f"no handed-in change {change_id!r} in this changeset")
        return commit

    def _assert_belongs(self) -> None:
        """Raise if this change was rewritten or removed since it was read: its worktree's last read
        has it at another commit, or not at all (a read that left it as it was is fine)."""
        live = self._worktree.commits.get(self.change_id) if self._worktree is not None else None
        if live is None or live.commit_id != self.commit_id:
            raise ValueError(f"change {self.change_id!r} is no longer in its changeset: reload it")

    def _with_trailers(self, text: str) -> str:
        """New description text, keeping the provenance trailers (Mrgr-Task, Mrgr-Author, …) of this commit."""
        trailers = [l for l in self.description.splitlines() if _TRAILER_RE.match(l)]
        text = text.strip() or "agent change"
        return text + ("\n\n" + "\n".join(trailers) if trailers else "")
