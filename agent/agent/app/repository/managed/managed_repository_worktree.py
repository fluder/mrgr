from __future__ import annotations

import os
import time

from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, AsyncIterator, Optional

from common import Observable
from pydantic import Field, PrivateAttr

from agent.infra.engines.sandbox.local.local import LocalSandboxEngine
from agent.infra.engines.code_search import get_code_search_engine
from agent.infra.engines.tech_debt import get_tech_debt_engine
from agent.shared.interfaces.kv_storage_engine import IKVHold
from agent.shared.interfaces.managed_repository_engine import IManagedRepositoryWorktreeDescriptor
from agent.shared.types.repository import (
    CHAIN_CONFLICT_HINT,
    ChainConflict,
    ChainConflictError,
    CommitInfo,
    ConflictMarkersError,
    RepositoryChange,
    RepositoryDiff,
    ResolveOpenError,
    ReviewSubmitResult,
    SessionStatus,
    SyncConflictError,
)
from agent.log import git as logger


from .managed_repository_change_set import REJECTED_WITH, ManagedRepositoryChangeSet
from .managed_repository_commit import ManagedRepositoryCommit
from .state import (DISCARDING, DROPPING, IDLE, LANDING, PROCESS, REMOVING, RETURNING, USER_OPS, WORKING,
                    RepositoryStateData, WorktreeOp, WorktreeStateData, dropped_entry, worktree_key)

from ...sandbox import Sandbox
from ...code_search.code_search_context import CodeSearchContext
from ...tech_debt.tech_debt_context import TechDebtContext
from agent.infra.logging import status_log
from agent.shared.exposure import cli_exposed

if TYPE_CHECKING:
    from .managed_repository import ManagedRepository


# Notes mrgr leaves in a task folder whose work moved away or was dropped (team tasks).
PLACEHOLDER_NOTES = ("MOVED.txt", "DROPPED.txt")


def is_placeholder(path: str) -> str:
    """The placeholder note in a task folder whose work moved away or was dropped.

    :param path: The folder.
    :return: The note's file name; "" when there is none."""
    return next((n for n in PLACEHOLDER_NOTES if os.path.isfile(os.path.join(path, n))), "")


class _Step:
    """A step of the user's running operation (ManagedRepositoryWorktree._idempotent_step())."""

    def __init__(self, todo: bool, result: object = None) -> None:
        """:param todo: The step isn't recorded done yet: the block does its work.
        :param result: What the step returned (recorded with it)."""
        self.todo = todo
        self.result = result


class ManagedRepositoryWorktree(Observable):
    """An agent session's isolated worktree on a branch of a managed repository (one per session,
    see core.py). Either the agent works in it (a prompt) or the user's operation runs on it."""

    branch: str
    name: str  # agent session id
    path: str
    changes: list[RepositoryChange] = Field(default_factory=list)
    behind: int = 0
    conflicts: list[str] = Field(default_factory=list)
    commits: dict[str, ManagedRepositoryCommit] = Field(default_factory=dict)
    sandbox: Sandbox
    tech_debt: TechDebtContext
    code_search: CodeSearchContext

    _desc: IManagedRepositoryWorktreeDescriptor = PrivateAttr()
    _repository: "ManagedRepository" = PrivateAttr()
    _held_state: IKVHold = PrivateAttr()
    _op_running: bool = PrivateAttr(default=False)
    _reviews: list[ReviewSubmitResult] = PrivateAttr(default_factory=list)
    _trailers: str = PrivateAttr(default="")
    _no_hand_in: bool = PrivateAttr(default=False)
    _handed_in_at: float = PrivateAttr(default=0.0)
    _changeset: ManagedRepositoryChangeSet = PrivateAttr()

    def __init__(self, repository: "ManagedRepository", branch: str, name: str, ws: IManagedRepositoryWorktreeDescriptor) -> None:
        """:param repository: The repository core that owns it.
        :param branch: The branch it works on.
        :param name: The agent session id.
        :param ws: The engine's worktree descriptor."""
        sandbox = Sandbox(engine=LocalSandboxEngine(ws.path), kind="container")
        super().__init__(
            branch=branch, name=name, path=ws.path, sandbox=sandbox,
            tech_debt=TechDebtContext(get_tech_debt_engine(ws.path), sandbox),
            code_search=CodeSearchContext(get_code_search_engine(ws.path)),
        )
        status_log.track(self, "managed_worktree")
        self._desc = ws
        self._repository = repository
        self._changeset = ManagedRepositoryChangeSet._for_worktree(self)

    @classmethod
    async def open(cls, repository: "ManagedRepository", branch: str, name: str) -> "ManagedRepositoryWorktree":
        """Make the session's worktree (by the core only) and hold its state key.

        :param repository: The repository core.
        :param branch: The branch it works on.
        :param name: The agent session id.
        :return: The worktree."""
        path = repository.session_path(branch, name)
        desc = await (await repository.workspace_descriptor(branch)).get_session(name, path)
        worktree = cls(repository, branch, name, desc)
        worktree._held_state = await repository.store.hold(worktree_key(name), WorktreeStateData)
        state = worktree.state
        if state.status == WORKING and state.process != PROCESS:
            logger.warning("managed worktree %s: the agent working in it since %s is gone (restart)",
                           name, time.ctime(state.since))
            await worktree._set_idle()
        return worktree

    @property
    def changeset(self) -> ManagedRepositoryChangeSet:
        """Its changeset: the handed-in changes waiting for review."""
        return self._changeset

    # -- ownership (state.py) ----------------------------------------------------------------------

    @property
    def state(self) -> WorktreeStateData:
        """Its persisted state (held for its life)."""
        return self._held_state.value

    @property
    def working(self) -> bool:
        """Whether an agent is working in it."""
        return self.state.status == WORKING

    async def start_work(self, session_id: str) -> None:
        """Make it the agent's until end_work(); refused while the user's operation or another agent is on it.

        :param session_id: The agent session that starts working."""
        await self.recover()
        state = self.state
        if state.status == WORKING and state.owner == session_id:
            return
        if state.status != IDLE or self._op_running:
            raise state.refuse(self.name)
        state.status, state.owner, state.process, state.since = WORKING, session_id, PROCESS, time.time()
        await self._held_state.save()

    async def end_work(self, session_id: str) -> None:
        """Free it for the user's operations.

        :param session_id: The agent session that stops working."""
        if self.state.status == WORKING and self.state.owner == session_id:
            await self._set_idle()

    @cli_exposed
    async def refresh(self) -> SessionStatus:
        """Read and return its status (changes, behind, conflicts, commits).

        :return: The session's status."""
        return await self._update_status()

    @cli_exposed
    async def list_conflict_files(self) -> list[str]:
        """The still conflicted files in its folder.

        :return: Their paths."""
        return await self._desc.list_conflict_files()

    async def deploy_blockers(self) -> list[str]:
        """The conflicted files that refuse a test deploy: the folder's and its conflicted commits'.

        :return: Their paths."""
        view = await self._desc.get_snapshot_view()
        files = await view.list_conflict_files()
        for c in await view.list_commits(with_conflicts=True, rebased=False):
            files += [f for f in c.conflict_files if f not in files]
        return files

    @cli_exposed
    async def chain_conflicts(self) -> dict:
        """The handed-in changes that conflict with the branch (nothing is rebased).

        :return: {changes: [{change_id, title, files}], hint}."""
        changes = [c.model_dump() for c in await self.read_chain_conflicts()]
        return {"changes": changes, "hint": CHAIN_CONFLICT_HINT if changes else ""}

    async def read_chain_conflicts(self) -> list[ChainConflict]:
        """Read its handed-in changes again, each with its conflicts with the branch now (nothing
        is rebased), from one view: sets each commit's branch_conflicts.

        :return: The conflicted ones, in order."""
        view = await self._desc.get_snapshot_view()
        await self._update_status(view)
        await self._fill_branch_conflicts(view)
        return [ChainConflict(change_id=c.change_id, title=c.title, files=list(c.branch_conflicts))
                for c in self.commits.values() if c.branch_conflicts]

    async def diff(self, path: str, a: str = "HEAD", staged: bool = False) -> RepositoryDiff:
        """The diff of one file in its folder.

        :param path: The file.
        :param a: Unused.
        :param staged: Unused.
        :return: The file's diff."""
        return await self._desc.diff_file(path)

    # -- hand-in and sync --------------------------------------------------------------------------

    @cli_exposed
    async def commit(self, message: str, squash_description: Optional[str] = None) -> dict:
        """Hand the work in for review as a new change, then continue from the branch's state.

        :param message: The change's description.
        :param squash_description: The description of the whole changeset when the user lands
            it as one commit (replaces the earlier one; None: kept). Also set when there is
            nothing new to hand in but changes wait for review.
        :return: {files, handed_in, title}; files = 0: nothing to hand in."""
        if self._no_hand_in:
            raise ValueError("this is your generic task's scratch folder: its changes are never handed in "
                             "(it is reset with every fresh doer session). Say in your result what is worth "
                             "keeping; your talker makes a real task for it")
        if note := is_placeholder(self.path):
            raise ValueError(f"this folder holds {note}: it is a leftover of a task that moved or was "
                             "dropped, not your work. Nothing handed in. Stop working here and tell "
                             "whoever gave you the task")
        self._check_agent_write()
        status = await self._update_status()
        pending = status.changes
        if not pending:
            if status.handed_in and squash_description is not None:
                await self._set_squash_description(squash_description)
            return {"files": 0, "handed_in": status.handed_in, "title": status.last_handed_in}
        # Before the checks below: the change open for resolve is still conflicted.
        if status.resolving:
            cid, _, title = status.resolving.partition(" ")
            raise ResolveOpenError(change_id=cid, title=title.strip("'"))
        if self.conflicts:
            raise ConflictMarkersError(files=self.conflicts)
        # Conflict markers written as plain text (not a conflict the repository knows) are
        # refused here, before the sync: nothing changed, the folder keeps the work.
        if marked := await self._desc.list_added_marker_files():
            raise ValueError("NOT handed in: your changes add conflict marker lines (<<<<<<< / >>>>>>>) to: "
                             + ", ".join(marked) + ". Remove the markers, then hand in again. "
                             "Your files were not touched")
        text =message.rstrip() + "\n\n" + self._trailers if self._trailers else message
        # A delivered task's sync is strict (whether it is delivered can't change meanwhile: a
        # deliver needs its hand-ins done).
        strict = self._strict()

        # The work goes in on top of the branch as it is now (strict: unless that would
        # conflict a change waiting for review). Work that then conflicts with the branch is
        # not handed in: its markers are in the folder for the agent. A refused hand-in keeps
        # the sync (what sync() does on its own).
        conflicted = await self._desc.sync(strict=strict)
        try:
            if not conflicted:
                # New work would sit on a conflicted handed-in change: that one is resolved first.
                chain = [ChainConflict(change_id=c.change_id, title=c.title, files=c.conflict_files)
                         for c in await self._desc.list_commits(with_conflicts=True, rebased=False)
                         if c.conflict_files]
                if chain:
                    await self._update_status()
                    raise ChainConflictError(changes=[c.model_dump() for c in chain],
                                             hint=CHAIN_CONFLICT_HINT)
                fresh = not status.handed_in  # the first change of a new changeset
                await self._desc.commit(text)
                self._handed_in_at = time.time()
                await self._set_handed_in_at(self._handed_in_at)
                if fresh or squash_description is not None:
                    await self._set_squash_description(squash_description or "")
                # The rework of returned changes is in: the review unlocks this session.
                await self._clear_returned()
            status = await self._update_status()
        finally:
            # The sync may have rebased its handed-in changes and the hand-in added one: the
            # Review shows them now, not at the branch workspace's next periodic refresh.
            # Debounced: a burst of hand-ins makes one refresh.
            ws = self._repository._workspaces.get(self.branch)
            if ws is not None:
                ws._schedule_refresh_soon()
        logger.info("managed worktree %s handed in to %s (conflicts=%s)", self.name, self.branch, conflicted)
        if conflicted:
            raise SyncConflictError(files=conflicted)
        return {"files": pending, "handed_in": status.handed_in, "title": status.last_handed_in}

    @cli_exposed
    async def sync(self) -> int:
        """Bring the branch's current state into the folder.

        :return: How many files changed on the branch (0: up to date, or a delivered task's conflict)."""
        behind = (await self._desc.status()).behind
        if not behind:
            return 0
        self._check_agent_write()
        conflicted = await self._desc.sync(strict=self._strict())
        await self._update_status()
        # Its handed-in changes were rebased: the Review shows them now (debounced, as a hand-in).
        ws = self._repository._workspaces.get(self.branch)
        if ws is not None:
            ws._schedule_refresh_soon()
        if conflicted:
            raise SyncConflictError(files=conflicted)
        return 0 if self.behind else behind

    # -- resolving a conflicted handed-in change (`mrgr task resolve`) -----------------------------

    @cli_exposed
    async def resolve_start(self, change: str = "") -> dict:
        """Open a conflicted handed-in change in the folder to fix it.

        :param change: The change id ("": the first conflicted one).
        :return: {change_id, title, files, later}."""
        if self._strict():
            raise ValueError("this task is delivered and waits in the user's Review: withdraw it first "
                             "(your talker: `mrgr task withdraw <task>`), then resolve")
        return await self._resolve_step(lambda: self._desc.resolve_open(change))

    @cli_exposed
    async def resolve_submit(self) -> dict:
        """Write the fix into the change open for resolve.

        :return: {change_id, title, next}."""
        outcome = await self._resolve_step(self._desc.resolve_done)
        await self._set_handed_in_at(time.time())  # the fix went into its handed-in changes
        if not outcome.get("next") and not self._returned_for_content():
            # The fix went into the handed-in changes themselves (no new hand-in comes): a
            # return for the conflict (with a comment, nothing rejected) is reworked, the review
            # unlocks this session. Rejected files wait for the hand-in of their rework.
            await self._clear_returned()
        return outcome

    @cli_exposed
    async def resolve_abort(self) -> dict:
        """Drop the fix in progress; the folder is back as before resolve_start().

        :return: {change_id, title}."""
        return await self._resolve_step(self._desc.resolve_abort)

    # -- private: the user's operations (idempotent steps, state.py) -------------------------------

    async def recover(self) -> None:
        """Finish the user's operation cut short (a crash or a failed step) by resuming its execute step."""
        if self._op_running or self.state.status not in USER_OPS:
            return
        op = self.state.op
        logger.warning("managed worktree %s: resuming its %s (steps done: %s)", self.name, self.state.status,
                       ", ".join(op.done) if op else "-")
        if op is None:
            await self._set_idle()
        elif op.kind == LANDING:
            await self.changeset._execute_land(None, None, None)
        elif op.kind == RETURNING:
            await self.changeset._execute_return(None, None, None, None)
        elif op.kind == DROPPING:
            await self.changeset._execute_drop(None, None, None)
        elif op.kind == REMOVING:
            await self._remove(_recover=True)
        elif op.kind == DISCARDING:
            await self._discard(_recover=True)
        else:
            raise ValueError(f"unknown worktree operation: {op.kind}")

    # -- private: lifecycle ------------------------------------------------------------------------

    async def _close(self, delete: bool = False) -> None:
        """Release its state key; the object is no longer used.

        :param delete: Also delete the state."""
        try:
            if delete:
                await self._held_state.delete()
        finally:
            await self._held_state.release()

    async def _on_detached(self) -> None:
        """Nothing: it lives on while no workspace lists it (an agent may still work in it)."""
        return

    async def _provision(self) -> None:
        """Create its folder and working copy when missing, for an agent to work in."""
        await self.recover()
        self._check_agent_write()
        if self._is_task:
            self._repository.check_task_folder(self.path)
        await self._desc.provision()

    # -- private: ownership ------------------------------------------------------------------------

    def _check_agent_write(self) -> None:
        """Refuse an agent's write while the user's operation runs on it."""
        if self.state.status in USER_OPS or self._op_running:
            raise self.state.refuse(self.name)

    async def _set_idle(self) -> None:
        """Mark it idle: no agent and no operation on it."""
        state = self.state
        state.status, state.owner, state.process, state.since, state.op = IDLE, "", "", time.time(), None
        await self._held_state.save()

    async def _set_handed_in_at(self, t: float) -> None:
        """Save the time of its last hand-in (the Review orders the changesets by it).

        :param t: Unix seconds."""
        self.state.handed_in_at = t
        await self._held_state.save()

    async def _set_squash_description(self, text: str) -> None:
        """Save the agent's description of its changeset as one commit (the Review shows it).

        :param text: The description ("": none)."""
        text = text.strip()
        if text != self.state.squash_description:
            self.state.squash_description = text
            await self._held_state.save()
            ws = self._repository._workspaces.get(self.branch)
            if ws is not None:
                ws._schedule_refresh_soon()

    @asynccontextmanager
    async def _operation(self, kind: str, params: Optional[dict]) -> AsyncIterator[WorktreeOp]:
        """Run the user's operation on it; the block runs its steps (_idempotent_step()).

        :param kind: The operation (LANDING, RETURNING, DROPPING, REMOVING, DISCARDING).
        :param params: Start a new one with these params; None: continue the recorded one (recover()).
        :return: The operation (op.params: its params)."""
        state = self.state
        if params is not None:
            await self.recover()
            if state.status != IDLE or self._op_running:
                raise state.refuse(self.name)
            state.status, state.since, state.op = kind, time.time(), WorktreeOp(kind=kind, params=params)
            await self._held_state.save()
        elif self._op_running or state.status != kind or state.op is None or state.op.kind != kind:
            raise RuntimeError(f"no {kind} to recover on worktree {self.name}")
        op = state.op
        self._op_running = True
        try:
            yield op
        except BaseException:
            if not op.done:
                await self._set_idle()
            raise
        finally:
            self._op_running = False
        await self._set_idle()

    @asynccontextmanager
    async def _idempotent_step(self, name: str) -> AsyncIterator["_Step"]:
        """One step of the running operation: the block does its work under `if step.todo:`.

        :param name: The step's name (recorded done when the block ends without raising).
        :return: The step (step.result: what it returned)."""
        op = self.state.op
        step = _Step(todo=name not in op.done, result=op.results.get(name))
        yield step
        if step.todo:
            op.done.append(name)
            if step.result is not None:
                op.results[name] = step.result
            await self._held_state.save()

    async def _remove(self, drop_task: bool = False, *, _recover: bool = False) -> None:
        """Remove its folder with the work not handed in; the session is recorded as closed.

        :param drop_task: Also forget its team task.
        :param _recover: Finish the remove recorded on it (recover())."""
        async with self._operation(REMOVING, None if _recover else {"drop_task": drop_task}) as op:
            drop_task = bool(op.params.get("drop_task"))
            async with self._idempotent_step("remove") as step:
                if step.todo:
                    await self._desc.remove()
            async with self._idempotent_step("record") as step:
                if step.todo:
                    await self._repository.edit_state(lambda s: self._record_removed(s, drop_task))
                    # The returned work was in the folder: no rework of it comes any more.
                    self.state.returned = []  # saved with the step

    async def _discard(self, is_task: bool = False, *, _recover: bool = False) -> None:
        """Remove it and its whole line of changes for good.

        :param is_task: It is a team task's: check the folder first and leave a note.
        :param _recover: Finish the discard recorded on it (recover())."""
        async with self._operation(DISCARDING, None if _recover else {"is_task": is_task}) as op:
            is_task = bool(op.params.get("is_task"))
            async with self._idempotent_step("remove") as step:
                if step.todo:
                    if is_task:
                        self._repository.check_task_folder(self.path)
                    await self._desc.remove()
            async with self._idempotent_step("forget") as step:
                if step.todo:
                    await self._desc.forget()
            if is_task:
                async with self._idempotent_step("note") as step:
                    if step.todo:
                        # The holder's agent may have a shell inside the folder: leave it, empty, with a note.
                        try:
                            os.makedirs(self.path, exist_ok=True)
                            with open(os.path.join(self.path, "DROPPED.txt"), "w") as f:
                                f.write("This task was dropped with all its work. Nothing here is part of any task.\n")
                        except OSError:
                            pass
            async with self._idempotent_step("record") as step:
                if step.todo:
                    await self._repository.edit_state(self._record_discarded)
                    self.state.clear_records()  # saved with the step (core.discard_worktree() then deletes the key)

    def _record_removed(self, s: RepositoryStateData, drop_task: bool) -> None:
        """Record its removal in the repository state.

        :param s: The repository state.
        :param drop_task: Also forget its team task."""
        s.close(self.name)
        if drop_task:
            s.task_worktrees.pop(self.name, None)

    def _record_discarded(self, s: RepositoryStateData) -> None:
        """Record its discard in the repository state.

        :param s: The repository state."""
        s.forget(self.name)
        s.task_worktrees.pop(self.name, None)

    async def _abandon_present(self, change_ids: list[str]) -> list[dict]:
        """Abandon the given changes that are still in it.

        :param change_ids: The changes.
        :return: Their dropped records (dropped_entry())."""
        present = {c.change_id for c in await self._desc.list_commits()}
        ids = [c for c in change_ids if c in present]
        return [dropped_entry(c) for c in await self._desc.abandon_commits(ids)] if ids else []

    async def _sync_folder(self) -> None:
        """Sync the folder onto the branch's new state, when the folder exists."""
        if await self._desc.is_provisioned():
            await self._desc.sync(strict=False)

    @asynccontextmanager
    async def _rewriting(self, *others: "ManagedRepositoryWorktree") -> AsyncIterator[list]:
        for worktree in (self, *others):
            worktree._check_agent_write()
        edits: list = []
        try:
            yield edits
        finally:
            if edits:
                by_name = {w.name: w for w in (self, *others)}
                for name, edit in edits:
                    edit(by_name[name].state)
                for name in dict.fromkeys(name for name, _ in edits):
                    await by_name[name]._held_state.save()

    async def _resolve_step(self, step) -> dict:
        """Run one resolve step and read the status again.

        :param step: The engine write (a callable).
        :return: The step's outcome."""
        self._check_agent_write()
        outcome = await step()
        await self._update_status()
        return outcome.model_dump(mode="json")

    @property
    def _is_task(self) -> bool:
        """Whether it is a team task's worktree."""
        return self.name in self._repository.state().task_worktrees

    def _strict(self) -> bool:
        """Whether its sync must not rebase its handed-in changes (a delivered task)."""
        return self._repository.state().is_delivered_task(self.name)

    # -- private: status and changeset (what this session handed in) --------------------------------

    async def _update_status(self, view: Optional[IManagedRepositoryWorktreeDescriptor] = None) -> SessionStatus:
        """Read changes, behind, conflicts and commits from one snapshot view.

        :param view: A pre-existing snapshot view; None to create one now.
        :return: The whole status."""
        if view is None:
            view = await self._desc.get_snapshot_view()
        self.changes = await view.list_changed_files()
        status = await view.status()
        read = await self._read_commits(view)
        cs = self._changeset
        if cs.delivered and cs._unchecked():
            cs._queue_check()  # new or rewritten changes: check them as the Review does
        status.handed_in, status.last_handed_in = self._changeset.count, self._changeset.title
        self.behind = status.behind
        self.conflicts = await view.list_conflict_files()
        return status

    async def _read_commits(self, view: IManagedRepositoryWorktreeDescriptor) -> list[CommitInfo]:
        """Read only its commits (the Review's read: no folder status), at view, and set them (and
        its changeset's).

        :param view: A snapshot view of it.
        :return: The commits as read (CommitInfo), oldest first."""
        read = await view.list_commits()
        # A change still at the same commit keeps its object (the Review's drafts and conflicts on
        # it stay, and so does what holds it); a new or rewritten one gets a new object.
        known, records = self.commits, self.state
        commits: dict[str, ManagedRepositoryCommit] = {}
        for i, c in enumerate(read):
            commit = known.get(c.change_id)
            if commit is None or commit.commit_id != c.commit_id:
                commit = ManagedRepositoryCommit(change_id=c.change_id, commit_id=c.commit_id,
                                                 description=c.description, author=c.author,
                                                 timestamp=c.timestamp, files=list(c.files),
                                                 review=records.decisions_for(c.change_id))
                commit._worktree = self
            commit.seq_number = i
            commits[c.change_id] = commit
        # One set of commits: its changeset shows the same ones.
        self.commits = commits
        cs = self._changeset
        cs.commits = commits
        cs.count, cs.title = len(commits), next(reversed(commits.values())).title if commits else ""
        cs.paths = sorted({f.path for c in read for f in c.files})
        return read

    async def _fill_branch_conflicts(self, view: IManagedRepositoryWorktreeDescriptor) -> None:
        """Set each commit's branch_conflicts (would conflict after a rebase, or already does), read
        at view: the one its commits were last read at (_update_status(view))."""
        found = {c.change_id: c.conflict_files for c in await view.list_commits(with_conflicts=True)}
        for c in self.commits.values():
            c.branch_conflicts = list(found.get(c.change_id) or [])

    def _returned_for_content(self) -> bool:
        """Whether the changes returned to it have rejected files (their own or in the combined view)."""
        return any(r.get("verdict") == "rejected" or (r.get("reason") or "").startswith(REJECTED_WITH)
                   for r in self.state.returned)

    async def _clear_returned(self, stale_only: bool = False) -> None:
        """Stop waiting for the rework of the changes returned to it: the Review unlocks its section.
        The returned work stays in its folder. Only a hand-in, a restart (recover()), its removal,
        a rework that can't start or the user (ChangeSet.stop_waiting()) end the wait: a request
        that ends without a hand-in keeps it.

        :param stale_only: Only the records an earlier process saved (its agent is gone with it)."""
        keep = [r for r in self.state.returned if stale_only and r.get("process") == PROCESS]
        if len(keep) == len(self.state.returned):
            return
        self.state.returned = keep
        await self._held_state.save()
        logger.info("managed worktree %s: no rework of returned changes in progress any more", self.name)
        ws = self._repository._workspaces.get(self.branch)
        if ws is not None:
            ws._schedule_refresh_soon()

    def _handed_in_since(self, t: float) -> bool:
        """Whether it handed work in at or after a time (in this process).

        :param t: The time (time.time())."""
        return self._handed_in_at >= t > 0

    async def _restore_commits(self, commit_ids: list[str]) -> list[str]:
        """Copy dropped commits back at the end of its handed-in changes.

        :param commit_ids: The dropped commits.
        :return: Their titles."""
        async with self._rewriting() as edits:
            copies = await self._desc.restore_commits(commit_ids)
            edits.append((self.name, lambda st: st.remove_dropped(commit_ids)))
        return [c.title for c in copies]

    # -- private: reviews for the agent's next prompt ----------------------------------------------

    def _add_review(self, result: ReviewSubmitResult) -> None:
        """Keep the user's review to tell the agent on its next prompt.

        :param result: The review's result."""
        self._reviews.append(result)

    def _pop_reviews(self) -> list[ReviewSubmitResult]:
        """Take the reviews kept for the agent's next prompt.

        :return: The reviews."""
        reviews, self._reviews = self._reviews, []
        return reviews
