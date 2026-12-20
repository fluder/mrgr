"""What a managed repository remembers, as keys of its storage engine (<storage>/*.json):

    state                  the repository's index (RepositoryStateData)
        branch             the branch last selected
        sessions           session id -> the branch it works on (open, and closed ones still waiting)
        closed             closed sessions (their folder is gone; handed-in changes may still wait)
        task_worktrees     team task worktree id -> {hidden, withdrawn} (team PoC)
    worktree/<session_id>  a worktree's own state (WorktreeStateData): its status, the operation
                           running on it, and its changeset's records (returned changes, the
                           user's draft decisions, dropped changes)
    workspace/<slug>       a branch workspace's own state (WorkspaceStateData)

A worktree and a workspace are singletons (one object per name, see core.py) that hold their own
key for their whole life (IKVStorageEngine.hold()): no other object, nor another mrgr process,
writes it meanwhile. The index is edited in short locks: async with store.lock({KEY: ...}).

Ownership instead of locking: a worktree is used by one party at a time, the agent working in it
(WORKING, from the start of a prompt to its end) or the user acting on its changeset (LANDING,
RETURNING, DROPPING) or on the worktree itself (REMOVING, DISCARDING). A party starts only when the
worktree is IDLE and marks its status before acting; then its steps run without locks. Operations
of the user are idempotent step lists (WorktreeOp): each step done is recorded, so one cut short
(a crash) is run again from where it stopped when the worktree loads.
"""
from __future__ import annotations

import os
import time
import uuid
from typing import Any, Iterable, Optional

from pydantic import BaseModel, ConfigDict, Field

from agent.shared.interfaces.kv_storage_engine import IKVStorageEngine
from agent.shared.types.repository import ReviewBlockedError, ReviewDecision
from agent.utils.git import git_branch_slug

KEY = "state"

# This process: a WORKING status saved by another one (it crashed, or an older version ran) has
# nobody working any more.
PROCESS = uuid.uuid4().hex

# Statuses of a worktree (WorktreeStateData.status).
IDLE, WORKING = "idle", "working"
LANDING, RETURNING, DROPPING = "landing", "returning", "dropping"
REMOVING, DISCARDING = "removing", "discarding"
# The user's operations: they need the worktree idle, and run again when cut short.
USER_OPS = (LANDING, RETURNING, DROPPING, REMOVING, DISCARDING)

_WHAT = {WORKING: "an agent is working in it", LANDING: "its changeset is landing",
         RETURNING: "its changeset is being returned", DROPPING: "changes of its changeset are being dropped",
         REMOVING: "its worktree is being removed", DISCARDING: "its task is being discarded"}


def refuse_while_submitting(state: "WorktreeStateData", session_id: str) -> None:
    """Refuse a change of the user's draft decisions while a land, return or drop runs."""
    if state.status in (LANDING, RETURNING, DROPPING):
        raise ReviewBlockedError(message=f"Refused: {state.what(session_id)}. Decisions can't change until it is done.")


class WorktreeBusyError(ValueError):
    """Refused: the worktree is used by someone else right now (another agent, or the user's
    operation on it)."""


def worktree_key(session_id: str) -> str:
    return "worktree/" + session_id


def workspace_key(branch: str) -> str:
    return "workspace/" + git_branch_slug(branch)


class WorktreeOp(BaseModel):
    """A user's operation on a worktree, as recorded before it starts: what it does (kind,
    params) and the steps already done (with what they returned, results)."""
    model_config = ConfigDict(extra="allow")

    kind: str
    params: dict[str, Any] = Field(default_factory=dict)
    done: list[str] = Field(default_factory=list)
    results: dict[str, Any] = Field(default_factory=dict)
    started_at: float = Field(default_factory=time.time)


class WorktreeStateData(BaseModel):
    model_config = ConfigDict(extra="allow")

    status: str = IDLE
    owner: str = ""        # WORKING: the agent session working in it
    process: str = ""      # WORKING: the process it works in
    since: float = 0.0
    op: Optional[WorktreeOp] = None  # a user's operation (status: its kind)
    # Its changeset's records. What it handed in is not recorded: it is the worktree's commits (a
    # commit gets there only by a hand-in, and leaves when it is landed, returned, dropped or
    # folded). Every edit is idempotent (a step cut short by a crash runs again).
    returned: list[dict] = Field(default_factory=list)  # returned to it at submit, waiting for its rework (ReturnedChange)
    drafts: list[dict] = Field(default_factory=list)    # the user's draft decisions (ReviewDecision)
    combined: list[dict] = Field(default_factory=list)  # the user's draft decisions in the combined view (ReviewDecision)
    approved: list[dict] = Field(default_factory=list)  # approvals kept through a return: {change_id, title, fingerprint} (own diff)
    reset_approvals: list[dict] = Field(default_factory=list)  # approvals reset by a rework: {change_id, title} (ResetApproval)
    dropped: list[dict] = Field(default_factory=list)   # dropped from its changeset, restorable (dropped_entry())
    # The agent's proposed description of its changeset landed as one commit (set at hand-in;
    # a new changeset starts without one).
    squash_description: str = ""
    handed_in_at: float = 0.0  # unix seconds of its last hand-in (0: not known)

    def what(self, session_id: str) -> str:
        """What uses the worktree, for a refusal message."""
        return f"session {session_id[:8]}: {_WHAT.get(self.status, self.status)}"

    def refuse(self, session_id: str) -> WorktreeBusyError:
        return WorktreeBusyError(f"refused: {self.what(session_id)}")

    # -- the changeset's records ----------------------------------------------------------------

    def decisions_for(self, change_id: str) -> list[ReviewDecision]:
        """The draft decisions for one change."""
        return [ReviewDecision(**{k: v for k, v in d.items() if k != "change_id"})
                for d in self.drafts
                if d.get("change_id") == change_id]

    def set_decisions_for(self, change_id: str, decisions: list[ReviewDecision]) -> None:
        """Replace the draft decisions for one change."""
        self.drafts = [d for d in self.drafts if d.get("change_id") != change_id]
        self.drafts.extend({"change_id": change_id, **d.model_dump(mode="json", exclude={"_entity_class_name"})}
                           for d in decisions)

    def set_combined_decisions(self, decisions: list[ReviewDecision]) -> None:
        """Replace the draft decisions taken in the combined view."""
        self.combined = [d.model_dump(mode="json", exclude={"_entity_class_name"}) for d in decisions]

    def decided_again(self, change_id: str) -> None:
        """The user decides on a change again: its kept approval and reset notice go."""
        self.approved = [a for a in self.approved if a.get("change_id") != change_id]
        self.reset_approvals = [r for r in self.reset_approvals if r.get("change_id") != change_id]

    def combined_decisions(self) -> list[ReviewDecision]:
        """The draft decisions taken in the combined view (on the changeset's final diff)."""
        return [ReviewDecision(**d) for d in self.combined]

    def drop_decisions(self, change_ids: Iterable[str]) -> None:
        """The drafts on these changes go (the user's drafts of the rest stay)."""
        ids = set(change_ids)
        self.drafts = [d for d in self.drafts if d.get("change_id") not in ids]

    def returned_changes(self) -> list[dict]:
        return self.returned

    def add_returned(self, items: Iterable[dict]) -> None:
        """Changes returned to it (an item of the same session and change already there is kept)."""
        known = {(r.get("session_id"), r.get("change_id")) for r in self.returned_changes()}
        self.returned = [*self.returned_changes(),
                         *(i for i in items if (i["session_id"], i["change_id"]) not in known)]

    def add_dropped(self, changes: Iterable, reason: str = "") -> None:
        """Changes dropped from its changeset (CommitInfo, or dropped_entry() records; a record of
        the same change is replaced)."""
        new = [dropped_entry(c, reason) for c in changes]
        ids = {e["change_id"] for e in new}
        self.dropped = [e for e in self.dropped if e["change_id"] not in ids] + new

    def remove_dropped(self, commit_ids: Iterable[str]) -> None:
        """The dropped changes restored from these commits (ids or prefixes) are no longer lost."""
        ids = [c for c in commit_ids if c]

        def restored(e: dict) -> bool:
            cid = e.get("commit_id") or ""
            return bool(cid) and any(cid.startswith(c) or c.startswith(cid) for c in ids)
        self.dropped = [e for e in self.dropped if not restored(e)]

    def lost(self) -> list[dict]:
        """Dropped changes that can be restored, newest first:
        {commit_id, change_id, title, files, last_seen, reason}."""
        out = [{"commit_id": e.get("commit_id", ""), "change_id": e["change_id"], "title": e.get("title") or "",
                "files": list(e.get("files") or []), "last_seen": float(e.get("at") or 0),
                "reason": e.get("reason") or ""}
               for e in self.dropped]
        return sorted(out, key=lambda x: -x["last_seen"])

    def clear_records(self) -> None:
        """All its changeset's records go (the session is forgotten)."""
        self.returned, self.drafts, self.dropped = [], [], []


def dropped_entry(c, reason: str = "") -> dict:
    """A dropped change's record (c: CommitInfo, or such a record already, as an operation's step
    saved it): its last commit is what a restore copies."""
    if isinstance(c, dict):
        return {"change_id": c.get("change_id", ""), "commit_id": c.get("commit_id", ""),
                "title": c.get("title") or "", "files": list(c.get("files") or []),
                "reason": reason or c.get("reason") or "", "at": c.get("at") or time.time()}
    return {"change_id": c.change_id, "commit_id": c.commit_id, "title": c.title,
            "files": [f.path for f in c.files], "reason": reason, "at": time.time()}


class WorkspaceStateData(BaseModel):
    model_config = ConfigDict(extra="allow")

    branch: str = ""
    process: str = ""
    since: float = 0.0


class RepositoryStateData(BaseModel):
    model_config = ConfigDict(extra="allow")

    branch: Optional[str] = None
    sessions: dict[str, str] = Field(default_factory=dict)
    closed: list[str] = Field(default_factory=list)
    task_worktrees: dict[str, dict] = Field(default_factory=dict)
    # -- edits (inside a lock) -------------------------------------------------------------------

    def close(self, session_id: str) -> None:
        """The session's folder is gone (its handed-in changes may still wait for review)."""
        self.closed = sorted({*self.closed, session_id})

    def forget(self, session_id: str) -> None:
        """The session is gone: no branch, not closed."""
        self.sessions.pop(session_id, None)
        self.closed = [s for s in self.closed if s != session_id]

    def set_task(self, wt_id: str, **fields) -> None:
        """Create or update a task worktree's entry (new ones are hidden until delivered)."""
        self.task_worktrees[wt_id] = {"hidden": True, **self.task_worktrees.get(wt_id, {}), **fields}

    # -- reads -----------------------------------------------------------------------------------

    def session_branch(self, session_id: str) -> Optional[str]:
        return self.sessions.get(session_id)

    def task(self, wt_id: str) -> Optional[dict]:
        return self.task_worktrees.get(wt_id)

    def hidden_tasks(self) -> set[str]:
        """Task worktrees not delivered (in progress, or taken back)."""
        return {wt for wt, t in self.task_worktrees.items() if t.get("hidden")}

    def undelivered(self, branch: str) -> list[str]:
        """Task worktrees of branch that are not delivered: in progress or taken back (hidden)."""
        return [wt for wt, t in self.task_worktrees.items()
                if t.get("hidden") and self.sessions.get(wt) == branch]

    def is_delivered_task(self, session_id: str) -> bool:
        task = self.task_worktrees.get(session_id)
        return bool(task) and not task.get("hidden", True)


def storage_engine(storage_root: str) -> IKVStorageEngine:
    """The storage engine of a managed repository's storage folder (state and changeset records)."""
    from agent.infra.engines.kv import get_file_kv_storage_engine
    os.makedirs(storage_root, exist_ok=True)
    return get_file_kv_storage_engine(storage_root)
