import dataclasses
from dataclasses import dataclass
from enum import StrEnum
from typing import Optional

from pydantic import Field

from api_interface.errors import RpcError, rpc_error
from common import Observable


class ChangeMarker(StrEnum):
    STAGED     = "staged"
    UNSTAGED   = "unstaged"
    UNTRACKED  = "untracked"
    CONFLICTED = "conflicted"
    RESOLVED   = "resolved"


class ChangeType(StrEnum):
    ADDED      = "added"
    MODIFIED   = "modified"
    DELETED    = "deleted"
    RENAMED    = "renamed"
    TYPECHANGE = "typechange"
    UNREADABLE = "unreadable"


class ChangeEntry(Observable):
    marker: ChangeMarker
    type: ChangeType


class RepositoryChange(Observable):
    path: str
    entries: list[ChangeEntry] = Field(default_factory=list)
    # Unix mtime of the worktree file at the time of the status scan.
    # Monotonically increases on every save, so frontend reactions fire even
    # when git labels stay the same (e.g. repeated saves to a "wt_modified" file).
    last_modified: float = 0.0
    # Lines added / removed: filled where a list carries them (a commit's list_changed_files), else 0.
    added: int = 0
    removed: int = 0


class RepositoryFile(Observable):
    """A tracked file or folder of a commit (folders: those holding tracked files)."""
    path: str
    is_dir: bool = False


@dataclass
class Signature:
    name: str
    email: str
    time: int
    offset: int


@dataclass
class Commit:
    id: str
    short_id: str
    summary: str
    message: str
    author: Signature
    committer: Signature
    parent_ids: list[str]
    tree_id: str


class CommitResult(Observable):
    commit_id: str
    commit: Commit
    conflicts: bool = False


class CommitInfo(Observable):
    """One commit of a session worktree (between its base and its working copy), as the
    engine reads it. Whether it was handed in for review is not part of the repository: the
    app layer records that (see app/repository/managed/managed_repository_change_set.py)."""
    change_id: str
    commit_id: str
    description: str
    author: str = ""
    timestamp: float = 0.0   # unix seconds
    files: list[RepositoryChange] = Field(default_factory=list)
    # Files it conflicts in against the branch (or carries conflicted): filled only by
    # list_commits(with_conflicts=True), else [].
    conflict_files: list[str] = Field(default_factory=list)

    @property
    def title(self) -> str:
        return (self.description or "agent change").splitlines()[0]


class Decision(StrEnum):
    """The user's draft decision on one file of a handed-in change (a drop is no decision:
    it happens right away)."""
    APPROVE = "approve"
    REJECT  = "reject"


class ReviewDecision(Observable):
    """The user's decision on one file of a handed-in change (drafts persist per branch)."""
    path: str
    decision: Decision = Decision.REJECT
    reason: str = ""
    hunk: Optional[dict] = None  # reserved for per-hunk review: {hash, old_start, new_start}
    fingerprint: str = ""        # combined view: the file's final diff it was taken on (a new one drops it)


class ReturnedChange(Observable):
    """A change the user returned to its agent session at submit; shown in the review
    (locked, with a spinner) until the session hands in its rework or the user cancels."""
    session_id: str
    change_id: str
    title: str = ""
    reason: str = ""
    files: list[str] = Field(default_factory=list)
    verdict: str = ""               # the user's verdict on it at the return: "approved" | "rejected" | ""
    approved_fingerprint: str = ""  # approved: its own diff then (a rework that changes it resets the approval)


class ResetApproval(Observable):
    """An approved change whose own diff the agent changed in a rework: its approval was reset,
    the user decides on it again."""
    change_id: str
    title: str = ""


class ReviewSubmitResult(Observable):
    """Result of submitting a session's review (or dropping changes of it). The agent of
    `target_session` is told about it on its next prompt (review_feedback.md.j2)."""
    session_id: str
    target_session: str = ""
    outcomes: list["ReviewOutcome"] = Field(default_factory=list)
    comment: str = ""  # the user's comment on the whole returned changeset
    combined: list[ReviewDecision] = Field(default_factory=list)  # the user's decisions in the combined view


class ReviewOutcome(Observable):
    """What submitting a session's review does (or did) with one of its changes."""
    change_id: str
    title: str = ""
    outcome: str = "land"       # "land" | "return" | "drop" | "blocked"
    reason: str = ""            # user's reason or an automatic one ("returned with the delivery …")
    files: list[str] = Field(default_factory=list)  # conflicting files (blocked / auto-returned)
    commit_id: str = ""         # dropped changes: the commit, so it can be restored
    change_files: list[str] = Field(default_factory=list)  # files of the change
    decisions: list[ReviewDecision] = Field(default_factory=list)  # the user's decisions at submit


class BranchStatus(Observable):
    """Where a branch stands relative to its remote, as last fetched."""
    branch: str
    ahead: int = 0                 # user commits not on the remote yet
    behind: int = 0                # remote commits not here yet


class SessionStatus(Observable):
    """Where an agent session stands relative to its branch."""
    branch: str
    changes: int = 0               # files changed in the working copy (not committed / handed in yet)
    behind: int = 0                # files that differ between the session base and the branch now
    # App layer only (the engine leaves them 0/""): handed-in changes still waiting for the
    # user's review, and the title of the latest of them.
    handed_in: int = 0
    last_handed_in: str = ""
    resolving: str = ""            # "<change id> <title>" of the change open for `mrgr task resolve`


# What to do about a handed-in change that conflicts with the branch: the only copy of this text
# (worktree sync/status/conflicts, hand-in refusal, task show and the turn-start prompt show it).
CHAIN_CONFLICT_HINT = ("Resolve first, before any further work on it: `mrgr task resolve` opens the first conflicted "
                       "change in your folder (your work not handed in is put aside meanwhile); fix its markers, then "
                       "`mrgr task resolve --done`, and again until the task is clean. `mrgr task resolve --abort` puts "
                       "the folder back. Folding or splitting changes (`mrgr task squash` / `split`) can shorten it. "
                       "If you can't resolve it: stop and report blocked.")


def chain_conflict_note(chain: list) -> str:
    """After a rewrite of a conflicted task: the conflicted changes left ("" when none).
    chain: ChainConflict objects or their dicts."""
    items = [c if isinstance(c, dict) else c.model_dump() for c in chain]
    if not items:
        return ""
    return ("\nStill conflicted: " + "; ".join(f"{c['change_id'][:12]} '{c.get('title') or ''}' [{', '.join(c.get('files') or [])}]"
                                             for c in items)
            + ". `mrgr task resolve` opens the first one.")


class ChainConflict(Observable):
    """A handed-in change that conflicts with the branch's current state (it would conflict if
    the chain were rebased now, or it already carries a conflict), with the conflicted files it
    touches itself."""
    change_id: str
    title: str = ""
    files: list[str] = Field(default_factory=list)


class ResolveOpened(ChainConflict):
    """The conflicted commit resolve_open() put in the folder for fixing."""
    later: list[ChainConflict] = Field(default_factory=list)  # the other conflicted commits, oldest first


class ResolveDone(ChainConflict):
    """The commit resolve_done() wrote the fix into."""
    next: list[ChainConflict] = Field(default_factory=list)   # commits still conflicted, oldest first ([] = clean)


class RepositoryDiff(Observable):
    path: str
    original: str
    modified: str
    # Whether each side has the file, telling a missing file from an empty one. None: the
    # engine doesn't say (a managed session's diff_file always does).
    original_exists: Optional[bool] = None
    modified_exists: Optional[bool] = None


class OverlayFile(Observable):
    """One file of an overlay (a whole delivery, or one handed-in change of it): its content in
    the overlay (modified) and at the overlay's diff base (original: the delivery's base, or the
    change before it). *_exists tells a missing file from an empty one."""
    path: str
    original: str = ""
    modified: str = ""
    original_exists: bool = False
    modified_exists: bool = False


class ConflictRegion(Observable):
    """A single merge-conflict region in a file, as 0-based line indices.

    `ours` spans lines start+1..(base if base >= 0 else sep); `theirs` spans
    sep+1..end. Line numbers index the file's splitlines().
    """
    start: int   # line of <<<<<<<
    base: int    # line of ||||||| (diff3), or -1 when absent
    sep: int     # line of =======
    end: int     # line of >>>>>>>


class FileConflicts(Observable):
    """Conflict regions for one file, live-streamed on the workspace `conflicts` list."""
    path: str
    regions: list[ConflictRegion] = Field(default_factory=list)


@rpc_error
class FolderChangedError(RuntimeError):
    """A trial's integrate() refused: a folder whose working copy it rewrote got edits the trial
    doesn't hold (they would vanish from disk). Nothing was changed: run it again."""


@rpc_error
class ConflictMarkersError(RpcError):
    files: list[str]

    def __str__(self) -> str:
        return f"unresolved conflict markers: {', '.join(self.files)}"


@rpc_error
class ReviewBlockedError(RpcError):
    """Submit refused: some changes conflict with the branch (or need a change that is not
    submitted). Nothing changed. `outcomes` is the plan, blocked entries explain why."""
    message: str = ""

    def __str__(self) -> str:
        return self.message or "some changes can't be landed"


@rpc_error
class ChainConflictError(RpcError):
    """Refused (nothing changed): handed-in changes of the session are conflicted with the
    branch. changes: [{change_id, title, files}]; they are resolved first (`mrgr task resolve`)."""
    changes: list[dict] = dataclasses.field(default_factory=list)
    hint: str = ""

    def __str__(self) -> str:
        return "handed-in changes conflict with the branch: " + "; ".join(
            f"{c.get('title') or c.get('change_id', '')[:12]} ({', '.join(c.get('files') or [])})" for c in self.changes)


@rpc_error
class ResolveOpenError(RpcError):
    """Refused (nothing changed): a resolve is open in the session's folder (`mrgr task resolve`),
    on the change change_id: the session's commits can't be rewritten until it is done or aborted."""
    change_id: str = ""
    title: str = ""

    def __str__(self) -> str:
        return (f"a resolve is open on {self.change_id[:12]} '{self.title}': finish it first "
                "(`mrgr task resolve --done`, or `mrgr task resolve --abort`)")


@rpc_error
class SyncConflictError(RpcError):
    files: list[str] = dataclasses.field(default_factory=list)

    def __str__(self) -> str:
        return "sync wrote conflict markers to worktree" + (f": {', '.join(self.files)}" if self.files else "")


@rpc_error
class MergeConflictError(RpcError):
    files: list[str]

    def __str__(self) -> str:
        return f"merge wrote conflict markers to worktree: {', '.join(self.files)}"


@rpc_error
class UncommittedChangesError(RpcError):
    def __str__(self) -> str:
        return "worktree has uncommitted changes"


@rpc_error
class PendingMergeError(RpcError):
    def __str__(self) -> str:
        return "worktree has a pending merge — resolve conflict markers and commit"


@rpc_error
class RemoteCheckError(RpcError):
    """The remote of a project was not changed. reason: key, unreachable, not_found, foreign,
    has_commits, timeout, too_long or other; message: the text for the user."""
    reason: str = "other"
    message: str = ""

    def __str__(self) -> str:
        return self.message


@rpc_error
class MergeRequiredError(RpcError):
    """The pull can't fast-forward (diverged branches and/or a dirty worktree).
    Nothing was merged and no markers were written -- retry with allow_merge=True.
    `behind` is how many commits the remote is ahead."""
    behind: int = 0

    def __str__(self) -> str:
        return "pull requires a merge"


@rpc_error
class IdentityRequiredError(RpcError):
    """git has no committer identity, so a merge/commit can't be created.
    Set one with set_identity(name, email) and retry."""

    def __str__(self) -> str:
        return "git identity is not set: configure user.name and user.email"


class UnknownCommitError(ValueError):
    """An id given to a worktree operation that names none of the worktree's commits (out of
    date, from elsewhere, or mistyped)."""


class ReadOnlyViewError(RuntimeError):
    """A write on a snapshot view of a managed repository (get_snapshot_view()): views only read.
    A programming error, not an answer for the user."""


class NoGitRepositoryError(Exception):
    """Raised when a given path is not inside a git repository."""


ReviewSubmitResult.model_rebuild()
