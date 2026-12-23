from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Optional

from common import Observable
from pydantic import Field, PrivateAttr

from agent.shared.interfaces.managed_repository_engine import (
    IManagedRepositoryWorkspaceDescriptor,
    IManagedRepositoryWorktreeDescriptor,
)
from agent.shared.types.repository import (
    CommitInfo,
    ConflictMarkersError,
    Decision,
    FolderChangedError,
    RepositoryChange,
    ReturnedChange,
    ReviewBlockedError,
    ReviewDecision,
    ResetApproval,
    ReviewOutcome,
    ReviewSubmitResult,
)

from .state import DROPPING, LANDING, PROCESS, RETURNING, WorktreeStateData, refuse_while_submitting
from .managed_repository_commit import ManagedRepositoryCommit
from agent.log import git as logger
from agent.shared.exposure import ui_exposed
from agent.utils.debounce import SingleFlight

# The rework prompt (the review itself goes with it: review_feedback.md.j2 in the managed context).
REWORK_PROMPT = "The user reviewed the changes you handed in (see the note)."
# A returned change's reason when another change or the combined view had the rejected files.
REJECTED_WITH = "returned with the changeset (rejected: "
_WITH_AGENT = ("These changes are back with the agent for rework: wait for its hand-in or stop waiting. "
               "Nothing changed.")

if TYPE_CHECKING:
    from agent.app.session import Session
    from .managed_repository import ManagedRepository
    from .managed_repository_workspace import ManagedRepositoryWorkspace
    from .managed_repository_worktree import ManagedRepositoryWorktree


@dataclass
class _ConflictJob:
    """What a background conflict check needs: the read it checks (None: one made when it runs)."""
    workspace_desc: Optional[IManagedRepositoryWorkspaceDescriptor] = None
    worktree_desc: Optional[IManagedRepositoryWorktreeDescriptor] = None
    read: Optional[list] = None
    branch_files: Optional[set[str]] = None


class ManagedRepositoryChangeSet(Observable):
    """A session's changeset: the changes its agent handed in for review, and the Review's
    actions on them (land, return, drop). One per worktree (worktree.changeset)."""
    __rpc_key__: ClassVar[str] = "session_id"

    session_id: str
    delivered: bool = True
    handed_in_at: float = 0.0  # unix seconds of its last hand-in (0: not known)
    count: int = 0
    title: str = ""
    loaded: bool = False
    commits: dict[str, ManagedRepositoryCommit] = Field(default_factory=dict)
    files: list[RepositoryChange] = Field(default_factory=list)
    tip: str = ""
    returned: list[ReturnedChange] = Field(default_factory=list)
    # The user's draft decisions in the combined view (each file once, its final diff); kept
    # apart from the per-change ones. One goes when the file's final diff changes.
    combined_review: list[ReviewDecision] = Field(default_factory=list)
    # Approved changes whose own diff a rework changed: approval reset, the user decides again.
    reset_approvals: list[ResetApproval] = Field(default_factory=list)
    # The agent's proposed description for landing the changeset as one commit (set at hand-in).
    squash_description: str = ""
    # The files its changes touch (known while collapsed: the Review's search matches them).
    paths: list[str] = Field(default_factory=list)

    _combined_tip: str = PrivateAttr(default="")
    _approved_tip: str = PrivateAttr(default="")  # the tip the kept approvals were last checked on  # the tip the combined decisions were last checked on
    _conflict_job: Optional["_ConflictJob"] = PrivateAttr(default=None)  # the newest read to check
    # change_id -> commit_id of the changes the running check writes (None: none runs).
    _checking: Optional[dict[str, str]] = PrivateAttr(default=None)
    # Runs the checks: one at a time, a read during a run makes one more run after it. Its task
    # is owned by the set: cancelled when the set leaves its workspace or the workspace closes.
    _check_flight: Optional[SingleFlight] = PrivateAttr(default=None)
    _repository: Optional["ManagedRepository"] = PrivateAttr(default=None)
    _workspace: Optional["ManagedRepositoryWorkspace"] = PrivateAttr(default=None)
    _worktree: Optional["ManagedRepositoryWorktree"] = PrivateAttr(default=None)

    @ui_exposed
    async def load(self) -> None:
        """Load the full changeset data and keep it up to date on refreshes (the changeset is expanded)."""
        workspace = self._workspace
        await self.load_extended(await self._workspace._desc.get_snapshot_view())
        self.loaded = True

    async def load_basic(self, workspace_desc: IManagedRepositoryWorkspaceDescriptor,
                         commits: Optional[list[CommitInfo]] = None) -> None:
        """Read only the basic info (count, title, returned) into this set.

        :param workspace_desc: A snapshot view of the branch workspace.
        :param commits: Its commits, as already read at workspace_desc (None: read them)."""
        workspace = self._workspace
        records = workspace._repository.peek_worktree(self.session_id)
        self.returned = [ReturnedChange(**r) for r in records.returned_changes()] if self.delivered else []
        if commits is None:
            commits = await (await workspace._repository.worktree_descriptor(workspace_desc, self.session_id)).list_commits()
        self.count = len(commits)
        self.title = commits[-1].title if commits else ""
        self.paths = sorted({f.path for c in commits for f in c.files})
        self.squash_description = records.squash_description if commits else ""
        self.handed_in_at = records.handed_in_at

    async def load_extended(self, workspace_desc: IManagedRepositoryWorkspaceDescriptor,
                            branch_files: Optional[set[str]] = None) -> IManagedRepositoryWorktreeDescriptor:
        """Read the full changeset data (load()) into this set: its commits only, not the
        status of the agent's folder (the agent's own paths read that).

        :param workspace_desc: A snapshot view of the branch workspace.
        :param branch_files: The files changed in the branch folder, as already read at
            workspace_desc (None: read them).
        :return: The session's worktree descriptor on workspace_desc."""
        workspace = self._workspace
        self._repository = workspace._repository
        records = workspace._repository.peek_worktree(self.session_id)
        self.returned = [ReturnedChange(**r) for r in records.returned_changes()] if self.delivered else []
        worktree_desc = await workspace._repository.worktree_descriptor(workspace_desc, self.session_id)
        read = await self._worktree._read_commits(worktree_desc)  # sets its commits, count and title
        self.tip = self.last.commit_id if self.commits else ""
        self.squash_description = records.squash_description if self.commits else ""
        self.handed_in_at = records.handed_in_at
        for c in self.commits.values():
            c.review = records.decisions_for(c.change_id)
            if not self.delivered:  # kept objects: no conflict flags from while it was delivered
                c.conflict, c.conflict_files, c.conflict_reason = False, [], ""
                c.conflict_state = "done"
        if self.delivered and self.commits:
            # The conflict checks (the slow part) go on in the background: the rest is usable now.
            self._queue_check(_ConflictJob(workspace_desc, worktree_desc, read, branch_files))
        else:
            self._conflict_job = None
        if self.tip:
            if self.tip not in workspace._files_cache:
                workspace._files_cache[self.tip] = await worktree_desc.list_changed_files(commit_id=self.tip, commits=read)
            self.files = list(workspace._files_cache[self.tip])
        else:
            self.files = []
        self.combined_review = records.combined_decisions() if self.delivered else []
        if self.delivered and self.tip != self._combined_tip:
            await self._check_combined(worktree_desc)
        if self.delivered and self.tip != self._approved_tip:
            await self._check_approvals(worktree_desc)
        self.reset_approvals = [ResetApproval(**r) for r in records.reset_approvals] if self.delivered else []
        return worktree_desc

    @ui_exposed
    def unload(self) -> None:
        """Stop reloading the full data on refreshes (the changeset is collapsed)."""
        self.loaded = False

    @ui_exposed
    async def set_combined_decision(self, path: str, decision: Decision, reason: str = "") -> list[ReviewDecision]:
        """The user's draft decision on a file in the combined view (on its final diff, apart from
        the per-change decisions; a rejection needs a reason). It goes when the file's final diff
        changes.

        :param path: A file of the changeset.
        :param decision: approve | reject.
        :param reason: Why (a rejection: required), told to the agent.
        :return: The combined decisions."""
        decision = Decision(decision)
        reason = (reason or "").strip()
        if decision is Decision.REJECT and not reason:
            raise ValueError("a rejection needs a reason")
        refuse_while_submitting(self._worktree.state, self._worktree.name)
        worktree_desc = await self.load_extended(await self._workspace._desc.get_snapshot_view())
        fingerprint = await self._fingerprint(worktree_desc, path)
        if not fingerprint:
            raise ReviewBlockedError(message=f"'{path}' is not in these changes any more: nothing changed.")
        self.combined_review = [d for d in self.combined_review if d.path != path] + [
            ReviewDecision(path=path, decision=decision, reason=reason, fingerprint=fingerprint)]
        self._worktree.state.set_combined_decisions(self.combined_review)
        await self._worktree._held_state.save()
        return self.combined_review

    @ui_exposed
    async def clear_combined_decision(self, path: Optional[str] = None) -> list[ReviewDecision]:
        """Clear the user's draft decision on a file in the combined view (no path: on all).

        :param path: The file.
        :return: The combined decisions."""
        refuse_while_submitting(self._worktree.state, self._worktree.name)
        self.combined_review = [] if path is None else [d for d in self.combined_review if d.path != path]
        self._worktree.state.set_combined_decisions(self.combined_review)
        await self._worktree._held_state.save()
        return self.combined_review

    @ui_exposed
    async def forget_review(self) -> None:
        """Clear the user's draft decisions (per change and in the combined view)."""
        for c in self.commits.values():
            await c.forget_review()
        if self.combined_review:
            await self.clear_combined_decision()

    @ui_exposed
    async def stop_waiting(self) -> None:
        """Stop waiting for the agent's rework of the changes returned to it: the Review unlocks
        the section. The returned work stays in the agent's folder (a later hand-in comes for
        review as usual); a running agent is not stopped."""
        await self._worktree._clear_returned()
        self.returned = []

    @ui_exposed
    def rejected(self) -> dict[str, str]:
        """The rejected changes: {change_id: the reasons of its rejected files}."""
        result: dict[str, list[str]] = {}
        for c in self.commits.values():
            for d in c.review:
                if d.decision is Decision.REJECT:
                    result.setdefault(c.change_id, []).append(f"{d.path}: {d.reason}")
        return {k: "; ".join(v) for k, v in result.items()}

    @ui_exposed
    async def land(self, mode: str = "uncommitted", squash: bool = False, description: Optional[str] = None,
                   message: Optional[str] = None) -> ReviewSubmitResult:
        """Land the whole changeset on the branch, then remove it from the worktree.

        :param mode: "uncommitted" (as edits in the branch folder) or "commits" (as branch commits).
        :param squash: mode "commits": land it as one commit (else one commit per change).
        :param description: That commit's description; empty: the agent's squash_description,
            else the titles of the changes.
        :param message: The user's note, told to the agent.
        :return: The review's result."""
        worktree = self._worktree
        if mode not in ("uncommitted", "commits"):
            raise ValueError("mode must be uncommitted or commits")
        workspace = self._workspace
        await self.load_extended(await workspace._desc.get_snapshot_view())
        if not self.commits:
            raise ValueError("this session has no changes waiting for review")
        if self.returned:
            raise ReviewBlockedError(message=_WITH_AGENT)
        if self.rejected() or self._combined_rejected():
            raise ReviewBlockedError(message="Some changes are rejected: return the changeset instead "
                                             "(or clear the rejections). Nothing changed.")
        if (await worktree._desc.status()).resolving:
            raise ReviewBlockedError(message="The agent is resolving a conflict in these changes: nothing changed. "
                                             "Try again once it is done.")
        squash_message = None
        if mode == "commits" and squash:
            squash_message = ((description or "").strip() or self.squash_description
                              or "\n".join(c.title for c in self.commits.values()))
            if worktree._trailers:  # as its hand-ins carry them
                squash_message += "\n\n" + worktree._trailers
        result = ReviewSubmitResult(session_id=self.session_id, target_session=self.session_id,
                                    comment=(message or "").strip())
        result.outcomes = [ReviewOutcome(change_id=c.change_id, title=f"'{c.title}'", outcome="land",
                                         change_files=[f.path for f in c.files],
                                         decisions=list(c.review)) for c in self.commits.values()]
        params = {"mode": mode, "change_ids": self.change_ids, "upto": self.change_ids[-1],
                  "squash_message": squash_message}
        return await self._execute_land(params, workspace, result)

    @ui_exposed
    async def return_(self, backend: Optional[str] = None, comment: Optional[str] = "",
                      session: "Session" = None) -> ReviewSubmitResult:
        """Return the whole changeset with the reasons of its rejected files (and the user's
        comment) to the agent for rework,
        and start the rework (a team task's: its team does). The Review shows the section locked
        until the agent hands in its rework, its worktree is removed, mrgr restarts or the user
        stops waiting (stop_waiting()).

        :param backend: The agent of the new session that takes the work of a closed one (the
            user's last used); None: the project's last used.
        :param comment: What the user asks for, told to the agent; with a comment no file needs
            to be rejected.
        :param session: The UI session (injected by RPC): its project opens the new agent session.
        :return: The review's result."""
        comment = (comment or "").strip()  # null from a client built before this parameter
        worktree = self._worktree
        workspace = self._workspace
        session_id = self.session_id
        await self.load_extended(await workspace._desc.get_snapshot_view())
        if not self.commits:
            raise ValueError("this session has no changes waiting for review")
        if self.returned:
            raise ReviewBlockedError(message=_WITH_AGENT)
        rejected = self.rejected()
        combined = self._combined_rejected()
        first = next((c for c in self.commits.values() if c.change_id in rejected), None)
        if first is None and not combined and not comment:
            raise ReviewBlockedError(message="Nothing is rejected: reject at least one file with a reason "
                                             "or write a comment to return the changeset. Nothing changed.")
        if (await worktree._desc.status()).resolving:
            raise ReviewBlockedError(message="The agent is resolving a conflict in these changes: nothing changed. "
                                             "Try again once it is done.")
        # Back to the agent session that handed it in; it is gone (closed): to a new one.
        target = session_id
        team_task = workspace._repository.state().task(session_id) is not None
        if not team_task and not session.project.has_agent_session(session_id):
            backend = backend or session.project.last_backend()
            target = (await session.project.create_agent_session(backend=backend, session=session)).id
        into = worktree if target == session_id else await workspace.get_or_create_worktree(target)
        # Each change with the reasons of its own rejected files, else with the first rejected one's
        # (nothing rejected: with the user's comment).
        if first is not None:
            other = f"{REJECTED_WITH}'{first.title}')"
        elif combined:
            other = REJECTED_WITH + ", ".join(f"'{d.path}'" for d in combined) + ")"
        else:
            other = "returned with the changeset (see the comment)"
        reasons = {c.change_id: rejected.get(c.change_id) or other for c in self.commits.values()}
        result = ReviewSubmitResult(session_id=session_id, target_session=target, comment=comment,
                                    combined=list(self.combined_review))
        result.outcomes = [ReviewOutcome(change_id=c.change_id, title=f"'{c.title}'", outcome="return",
                                         reason=reasons[c.change_id], change_files=[f.path for f in c.files],
                                         decisions=list(c.review))
                           for c in self.commits.values()]
        # The approved changes keep their approval through the rework while their own diff stays.
        worktree_desc = await self._repository.worktree_descriptor(await workspace._desc.get_snapshot_view(),
                                                                   session_id)
        approved = [{"change_id": c.change_id, "title": c.title,
                     "fingerprint": await self._own_fingerprint(worktree_desc, c)}
                    for c in self.commits.values() if self._is_approved(c)]
        prints = {a["change_id"]: a["fingerprint"] for a in approved}
        # `at`, `process`: its rework is the agent's next request; a restart ends it (recover()).
        at = time.time()
        items = [{"session_id": target, "change_id": c.change_id, "title": c.title,
                  "reason": reasons[c.change_id], "files": [f.path for f in c.files], "at": at, "process": PROCESS,
                  "verdict": "approved" if c.change_id in prints else "rejected" if c.change_id in rejected else "",
                  "approved_fingerprint": prints.get(c.change_id, "")}
                 for c in self.commits.values()]
        params = {"change_ids": self.change_ids, "target": target, "reasons": reasons, "items": items,
                  "approved": approved}
        result = await self._execute_return(params, workspace, result, into)
        if not team_task:
            await self._start_rework(session, target, into)
        return result

    @ui_exposed
    async def drop(self, change_ids: list[str], reason: str = "") -> ReviewSubmitResult:
        """Remove changes of the changeset for good, recorded as dropped (restorable).

        :param change_ids: The changes to drop.
        :param reason: Why, told to the agent.
        :return: The review's result."""
        worktree = self._worktree
        workspace = self._workspace
        session_id = self.session_id
        reason = reason.strip()
        await self.load_extended(await workspace._desc.get_snapshot_view())
        picked = [self.commits[cid] for cid in dict.fromkeys(change_ids) if cid in self.commits]
        if len(picked) != len(set(change_ids)):
            raise ReviewBlockedError(message="These changes are no longer waiting for review: nothing changed.")
        if not picked:
            raise ValueError("no such handed-in change waiting for review")
        # Before the check below: during a resolve the folder holds the fix in progress.
        if (await worktree._desc.status()).resolving:
            raise ReviewBlockedError(message="The agent is resolving a conflict in these changes: nothing changed. "
                                             "Try again once it is done.")
        files = {f.path for c in picked for f in c.files}
        busy = sorted(files & {c.path for c in await worktree._desc.list_changed_files()})
        if busy:
            raise ReviewBlockedError(message=f"Can't drop: the agent is editing {', '.join(busy)} on top of "
                                             "these changes. Return the changeset instead, or wait until it hands in.")
        result = ReviewSubmitResult(session_id=session_id, target_session=session_id)
        result.outcomes = [ReviewOutcome(change_id=c.change_id, title=f"'{c.title}'", outcome="drop",
                                         reason=reason, commit_id=c.commit_id) for c in picked]
        params = {"change_ids": [c.change_id for c in picked], "reason": reason}
        return await self._execute_drop(params, workspace, result)

    @ui_exposed
    async def move(self, change_ids: list[str], into: "ManagedRepositoryChangeSet") -> list[str]:
        """Move changes to the end of another session's changeset.

        :param change_ids: The changes to move (empty: all of them).
        :param into: The changeset they go to.
        :return: The titles of the moved changes."""
        session = self._worktree._desc
        dst = into._worktree._desc
        if not self.commits:
            raise ValueError("no handed-in changes to move")
        for cid in change_ids:
            self._assert_ownership(cid)
        ids = list(change_ids) if change_ids else self.change_ids
        moved = await session.move_changes(dst, ids)
        return [c.title for c in moved]

    @property
    def change_ids(self) -> list[str]:
        """The change ids of the changeset, in order."""
        return list(self.commits)

    @property
    def last(self) -> ManagedRepositoryCommit:
        """The last change of the changeset (its tip). Only with commits."""
        return self.commits[self.change_ids[-1]]

    def commit(self, change_id: str) -> ManagedRepositoryCommit:
        """One change of the changeset.

        :param change_id: The change's id."""
        self._assert_ownership(change_id)
        return self.commits[change_id]

    def _queue_check(self, job: Optional["_ConflictJob"] = None) -> None:
        """Check the conflicts of its commits in the background: those of job's read (none: of a
        read made when the check runs). During a check: one more check after it, of the newest
        read.

        :param job: The read to check (its views and commits)."""
        if self._workspace is None:
            return
        self._conflict_job = job or _ConflictJob()
        if self._check_flight is None:
            self._check_flight = SingleFlight(self._run_check, spawn=self.create_task)
        self._check_flight.start()

    async def _run_check(self) -> None:
        """One conflict check (the jj runner caps how many jj reads run at once)."""
        try:
            await self._check_conflicts()
        except asyncio.CancelledError:
            self._conflict_job = None  # nothing runs it now: the next read queues a new one
            raise

    def _unchecked(self) -> bool:
        """Whether a change waits for its conflict check with none queued or running for it."""
        if self._conflict_job is not None:
            return False  # the next check reads the newest commits
        running = self._checking or {}
        return any(c.conflict_state == "pending" and running.get(c.change_id) != c.commit_id
                   for c in self.commits.values())

    async def _check_conflicts(self) -> None:
        """The conflict check of its newest read (only through _check_flight): fills each
        change's conflict flags and sets its conflict_state. Writes a change only if the branch
        tip is the one checked against and the set still holds the same object at the same commit;
        else drops it (the newer read that changed it runs another check)."""
        job, self._conflict_job = self._conflict_job, None
        if job is None or not self.delivered:
            return
        started = time.monotonic()
        workspace = self._workspace
        commits: dict[str, tuple[ManagedRepositoryCommit, str]] = {}  # change_id -> (object, commit_id)
        try:
            workspace_desc = job.workspace_desc or await workspace._desc.get_snapshot_view()
            worktree_desc, read = job.worktree_desc, job.read
            if worktree_desc is None:
                worktree_desc = await workspace._repository.worktree_descriptor(workspace_desc, self.session_id)
                read = await worktree_desc.list_commits()
            tip = await workspace_desc.tip_id()
            ids = {c.change_id: c.commit_id for c in read}
            # The changes as read, still at that commit in the set (a newer read made new objects).
            commits = {k: (c, c.commit_id) for k, c in self.commits.items() if ids.get(k) == c.commit_id}
            self._checking = {k: commit_id for k, (_c, commit_id) in commits.items()}
            user_files = (job.branch_files if job.branch_files is not None
                          else {c.path for c in await workspace_desc.list_changed_files()})
            own = {c.change_id: list(c.conflict_files or [])
                   for c in await worktree_desc.list_commits(with_conflicts=True)}
            results: dict[str, tuple[list[str], list[str], str]] = {}
            stuck: list[str] = []
            for c in read:
                change_id = c.change_id
                broken = await worktree_desc.list_conflict_files(c.commit_id, commits=read)
                if stuck:
                    files, reason = (broken, "change_after") if broken else (stuck, "after")
                elif broken:
                    files, reason = broken, "change"
                    stuck = broken
                else:
                    mine = own.get(change_id, [])
                    files, reason = mine, ("your_edits" if any(p in user_files for p in mine) else "branch") if mine else ""
                results[change_id] = (own.get(change_id, []), list(files), reason)
            if await workspace._desc.tip_id() != tip:
                logger.debug("conflicts of session %s: branch moved during the check, result dropped",
                             self.session_id)
                return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("checking the conflicts of session %s failed", self.session_id)
            for c in self._current(commits):
                c.conflict_state = "error"
            return
        finally:
            self._checking = None
        for c in self._current(commits):
            c.branch_conflicts, c.conflict_files, c.conflict_reason = results[c.change_id]
            c.conflict, c.conflict_state = bool(c.conflict_files), "done"
        logger.debug("conflicts of session %s checked in %.2fs", self.session_id, time.monotonic() - started)

    async def _check_approvals(self, worktree_desc: IManagedRepositoryWorktreeDescriptor) -> None:
        """Approvals kept through a return: a change whose own diff the rework changed loses
        its approval and is named in reset_approvals; an unchanged one keeps it. A change gone
        (folded, dropped) drops its record.

        :param worktree_desc: The session's worktree descriptor."""
        state = self._worktree.state
        tip = self.tip
        if state.approved:
            if state.op is not None or self.returned:  # still with the agent / a submit runs: later
                return
            keep, reset = [], []
            for a in state.approved:
                c = self.commits.get(a.get("change_id", ""))
                if c is None:
                    continue
                if await self._own_fingerprint(worktree_desc, c) == a.get("fingerprint"):
                    keep.append(a)
                else:
                    reset.append({"change_id": c.change_id, "title": c.title})
                    c.review = []
                    state.set_decisions_for(c.change_id, [])
            if len(keep) != len(state.approved):
                state.approved = keep
                state.reset_approvals = [r for r in state.reset_approvals
                                         if r["change_id"] not in {x["change_id"] for x in reset}] + reset
                await self._worktree._held_state.save()
                if reset:
                    logger.info("changeset %s: approvals reset by the rework: %s", self.session_id[:8],
                                [r["change_id"][:8] for r in reset])
        self._approved_tip = tip

    async def _check_combined(self, worktree_desc: IManagedRepositoryWorktreeDescriptor) -> None:
        """Drop the combined decisions whose file's final diff changed (a hand-in, a drop, a
        rebase) or left the changeset; the others stay.

        :param worktree_desc: The session's worktree descriptor."""
        tip = self.tip
        if self.combined_review:
            keep = [d for d in self.combined_review
                    if d.fingerprint and d.fingerprint == await self._fingerprint(worktree_desc, d.path)]
            if len(keep) != len(self.combined_review):
                state = self._worktree.state
                if state.op is None:  # not while a land/return/drop runs: checked again later
                    gone = [d.path for d in self.combined_review if d not in keep]
                    self.combined_review = keep
                    state.set_combined_decisions(keep)
                    await self._worktree._held_state.save()
                    logger.info("changeset %s: combined decisions on %s dropped (final diff changed)",
                                self.session_id[:8], gone)
                else:
                    tip = ""
        self._combined_tip = tip

    def _current(self, checked: dict[str, tuple[ManagedRepositoryCommit, str]]) -> list[ManagedRepositoryCommit]:
        """The changes of a conflict check it may still write: each still in the set as the same
        object at the same commit (none once it is no longer delivered)."""
        if not self.delivered:
            return []
        return [c for change_id, (c, commit_id) in checked.items()
                if self.commits.get(change_id) is c and c.commit_id == commit_id]

    async def _own_fingerprint(self, worktree_desc: IManagedRepositoryWorktreeDescriptor,
                               commit: ManagedRepositoryCommit) -> str:
        """The fingerprint of a change's own diff (vs its parent).

        :param worktree_desc: The session's worktree descriptor.
        :param commit: The change."""
        parts = []
        for path in sorted(f.path for f in await worktree_desc.list_changed_files(commit_id=commit.commit_id,
                                                                                  compare_with_base=False)):
            d = await worktree_desc.diff_file(path, commit_id=commit.commit_id, compare_with_base=False)
            parts.append([path, d.original_exists, d.original, d.modified_exists, d.modified])
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()

    def _is_approved(self, commit: ManagedRepositoryCommit) -> bool:
        """Whether the user approved the whole change (each of its files)."""
        approved = {d.path for d in commit.review if d.decision is Decision.APPROVE}
        return bool(commit.files) and all(f.path in approved for f in commit.files)

    async def _fingerprint(self, worktree_desc: IManagedRepositoryWorktreeDescriptor, path: str) -> str:
        """The fingerprint of a file's final diff in the changeset ("": not in it).

        :param worktree_desc: The session's worktree descriptor.
        :param path: The file."""
        if not self.tip or path not in {f.path for f in self.files}:
            return ""
        d = await worktree_desc.diff_file(path, commit_id=self.tip, compare_with_base=True)
        raw = json.dumps([d.original_exists, d.original, d.modified_exists, d.modified])
        return hashlib.sha256(raw.encode()).hexdigest()

    def _combined_rejected(self) -> list[ReviewDecision]:
        """The files rejected in the combined view."""
        return [d for d in self.combined_review if d.decision is Decision.REJECT]

    @staticmethod
    async def _start_rework(session: "Session", target: str, into: "ManagedRepositoryWorktree") -> None:
        """Prompt the agent session that takes the returned work (the review rides on the prompt);
        a running one gets it at its next tool boundary (waiting message). A prompt that can't
        start ends the rework at once.

        :param session: The UI session.
        :param target: The agent session.
        :param into: Its worktree."""
        agent = session.project.get_agent_session(target)
        try:
            if agent is None:
                raise ValueError(f"agent session {target} is gone")
            await agent.run_prompt(REWORK_PROMPT, None, session=session)
        except Exception:
            logger.warning("starting the rework of agent session %s failed", target, exc_info=True)
            await into._clear_returned()

    async def _execute_land(self, params, workspace, result) -> Optional[ReviewSubmitResult]:
        """Run the land idempotent steps, then report.

        :param params: The operation params (None when called from recover(): picked up from the worktree).
        :param workspace: The workspace to refresh and announce on (None when called from recover()).
        :param result: The result to report (None when called from recover()).
        :return: The review's result; None when called from recover()."""
        worktree = self._worktree
        try:
            async with worktree._operation(LANDING, params) as op:
                p = op.params
                async with worktree._idempotent_step("land") as step:
                    if step.todo:
                        branch = await worktree._repository.workspace_descriptor(worktree.branch)
                        try:
                            await branch.land(worktree._desc, p["upto"], p["mode"], p.get("squash_message"))  # a trial: all of it, or nothing
                        except ConflictMarkersError as e:
                            if p["mode"] == "commits":
                                # As commits they go under the index: the user's staged and
                                # unstaged edits are rebased onto them.
                                raise ReviewBlockedError(
                                    message=f"As commits, the changes go under your uncommitted edits, and your edits "
                                            f"in {', '.join(e.files)} conflict with them: nothing changed. Land them "
                                            f"Uncommitted, or commit or revert your edits first.")
                            raise ReviewBlockedError(
                                message=f"The approved changes conflict with the branch or your uncommitted edits "
                                        f"in {', '.join(e.files)}: nothing changed. Change your edits, or return "
                                        f"them to the agent to fix.")
                        except FolderChangedError:
                            raise ReviewBlockedError(message="The branch folder kept changing while the changeset "
                                                             "landed: nothing changed. Try again.")
                async with worktree._idempotent_step("abandon") as step:
                    if step.todo:
                        step.result = await worktree._abandon_present(list(p["change_ids"]))
                async with worktree._idempotent_step("record") as step:
                    if step.todo:
                        worktree.state.drafts = []  # saved with the step
                        worktree.state.combined = []
                        worktree.state.approved = []
                        worktree.state.reset_approvals = []
                        worktree.state.squash_description = ""
                async with worktree._idempotent_step("sync") as step:
                    if step.todo:
                        await worktree._sync_folder()  # only when its folder exists
        finally:
            if workspace is not None:
                # Not awaited: the reply goes now, the Review follows via the observables.
                workspace._refresh_in_background()
        if result is None:
            return None
        await self._report(workspace, worktree, result)
        return result

    async def _execute_return(self, params, workspace, result, into) -> Optional[ReviewSubmitResult]:
        """Run the return idempotent steps, then report.

        :param params: The operation params (None when called from recover(): picked up from the worktree).
        :param workspace: The workspace to refresh and announce on (None when called from recover()).
        :param result: The result to report (None when called from recover()).
        :param into: The worktree the changes go to (None when called from recover()).
        :return: The review's result; None when called from recover()."""
        worktree = self._worktree
        try:
            async with worktree._operation(RETURNING, params) as op:
                p = op.params
                ids, target = list(p["change_ids"]), p.get("target") or ""
                # Returned as is: the changes stay handed in with the same ids (to another
                # session's worktree when that one takes the work); the agent reworks them.
                async with worktree._idempotent_step("keep") as step:
                    if step.todo:
                        present = {c.change_id for c in await worktree._desc.list_commits()}
                        left = [c for c in ids if c in present]
                        if left and target and target != worktree.name:
                            dst = await worktree._repository.worktree(target)
                            await worktree._desc.move_changes(dst._desc, left)
                        elif left and not target:
                            await worktree._desc.abandon_commits(left)
                async with worktree._idempotent_step("record") as step:
                    if step.todo:
                        # The returned changes stay visible (locked) in the Review until the agent
                        # hands in its rework. Another session's state is saved on its own: run
                        # again, nothing is added twice.
                        # The approved changes keep their decisions (and own-diff prints); the rest go.
                        kept = {a["change_id"] for a in p.get("approved") or []}
                        drafts = [d for d in worktree.state.drafts if d.get("change_id") in kept]
                        if target and target != worktree.name:
                            dst = await worktree._repository.worktree(target)
                            dst.state.add_returned(p.get("items") or [])
                            dst.state.drafts = [d for d in dst.state.drafts if d.get("change_id") not in kept] + drafts
                            dst.state.approved = list(p.get("approved") or [])
                            dst.state.reset_approvals = []
                            dst.state.squash_description = (worktree.state.squash_description
                                                            or dst.state.squash_description)
                            await dst._held_state.save()
                            worktree.state.drafts = []
                            worktree.state.approved = []
                        elif target:
                            worktree.state.add_returned(p.get("items") or [])
                            worktree.state.drafts = drafts
                            worktree.state.approved = list(p.get("approved") or [])
                        worktree.state.combined = []  # saved with the step
                        worktree.state.reset_approvals = []
                async with worktree._idempotent_step("sync") as step:
                    if step.todo:
                        await worktree._sync_folder()  # only when its folder exists
        finally:
            if workspace is not None:
                # Not awaited: the reply goes now, the Review follows via the observables.
                workspace._refresh_in_background()
        if result is None:
            return None
        await self._report(workspace, into, result)
        return result

    async def _execute_drop(self, params, workspace, result) -> Optional[ReviewSubmitResult]:
        """Run the drop idempotent steps, then report.

        :param params: The operation params (None when called from recover(): picked up from the worktree).
        :param workspace: The workspace to refresh and announce on (None when called from recover()).
        :param result: The result to report (None when called from recover()).
        :return: The review's result; None when called from recover()."""
        worktree = self._worktree
        try:
            async with worktree._operation(DROPPING, params) as op:
                p = op.params
                ids = list(p["change_ids"])
                async with worktree._idempotent_step("abandon") as step:
                    if step.todo:
                        step.result = await worktree._abandon_present(ids)
                gone = step.result
                async with worktree._idempotent_step("record") as step:
                    if step.todo:
                        # Saved with the step. The decisions on them go too (the user's drafts of
                        # the rest stay).
                        worktree.state.add_dropped(gone or [], p.get("reason") or "")
                        worktree.state.drop_decisions(ids)
        finally:
            if workspace is not None:
                # Not awaited: the reply goes now, the Review follows via the observables.
                workspace._refresh_in_background()
        if result is None:
            return None
        await self._report(workspace, worktree, result)
        return result

    @classmethod
    def _for_worktree(cls, worktree: "ManagedRepositoryWorktree") -> "ManagedRepositoryChangeSet":
        """Make the worktree's own set (worktree.changeset).

        :param worktree: The worktree it belongs to."""
        cs = cls(session_id=worktree.name)
        cs._worktree, cs._repository = worktree, worktree._repository
        return cs

    async def _report(self, workspace: "ManagedRepositoryWorkspace", worktree, result: ReviewSubmitResult) -> None:
        """Tell the agent (on its next prompt) and the UI about the user's review.

        :param workspace: The publishing workspace (announces it).
        :param worktree: The worktree whose agent is told (None: nobody).
        :param result: The review's result."""
        if worktree is not None:
            worktree._add_review(result)
            try:
                await worktree.refresh()
            except Exception:
                logger.debug("refreshing worktree %s after a review failed", worktree.name, exc_info=True)
        workspace._announce(self.session_id, result)

    def _assert_ownership(self, change_id: str) -> None:
        """Refuse a change id that isn't in the changeset.

        :param change_id: The change's id."""
        if change_id not in self.commits:
            raise ValueError(f"no handed-in change {change_id!r} in this changeset")
