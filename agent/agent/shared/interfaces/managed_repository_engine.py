"""Engine contract for managed repositories.

A managed repository is an internal change graph (jj) imported from and exported to an
external repository (git) through an exchange. Concepts nest:

    repository  the graph: fetch, write queues, identity, branches, reads of any commit
     └ branch   the user's workspace: B ── index (staged) ── working copy (unstaged)
        └ session  one isolated worktree per agent session, following its branch:
                   base (snapshot of the branch folder) ── its commits ── working copy

The engine only models the repository. What a session's commits mean to the product
(handed in, landed, returned, dropped) is kept by the app layer.

Snapshot views: get_snapshot_view() of a branch or a session records its folder(s) and returns
the same kind of descriptor frozen at that moment: all its reads (and those of the sessions a
branch view opens) see that one state of the graph, whatever another caller writes meanwhile,
so several reads of one view agree with each other. Every write of a view raises
ReadOnlyViewError. A view never goes stale in itself; for newer data take a new view. File
contents read from disk (a working copy's files) are read live, as without a view.

Trials: get_trial() of a branch or a session records its folder(s) and returns the same kind
of descriptor whose writes stay off the operation log (invisible to others) until integrate()
keeps them in one step; writes made meanwhile by others are merged in. integrate() raises,
changing nothing, if a folder the trial rewrote got edits the trial doesn't hold
(FolderChangedError: a write method then runs again; a caller of get_trial() retries on a new
trial). Writes another caller makes meanwhile to the same commits are merged, and jj may then
keep both versions (divergent changes): a caller that makes a trial itself keeps other writers
of the same commits away while it runs (the app layer: operation statuses). Dropping a trial
discards it. Trials don't touch folders and refuse provision/remove/push/pull
(ReadOnlyViewError). Several writes that must succeed or fail together run on one trial.

Write queues: each branch and each session descriptor owns a write queue (get_branch() /
get_session() give the same descriptor for a branch / session every time; its views and trials
share it), with one worker that runs its jobs one after another in the order they came. Every
write method is one job on the queues of what it writes (its own; plus another session it
writes into), run on a trial and published at its end: kept whole, or not at all when it
raises. Writes to one branch or session thus run in turn, never overlapping; writes to
different ones run side by side. A started job runs to its end even if its caller is
cancelled. Reads are not queued: they
never wait for a write (a folder being written is read as last recorded).

Write queues protect the repository only: the app layer keeps its own state consistent with
its own records (a key-value storage engine, see agent.app.repository.managed.state), never by
running app logic inside a job of these queues: several writes that must be kept together
run on one trial it makes and integrates (get_trial(), integrate()).

Structure: get_branch() creates a branch's folder as a job on the branch's queue. No lock
anywhere: open() is single-flight per root, create_branch() refuses a name being created.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Awaitable, Callable, Optional, TypeVar

from agent.shared.types.repository import (
    BranchStatus,
    ChainConflict,
    CommitInfo,
    CommitResult,
    ConflictRegion,
    RepositoryChange,
    RepositoryDiff,
    RepositoryFile,
    ResolveDone,
    ResolveOpened,
    SessionStatus,
)

T = TypeVar("T")


class IRepositoryExchange(ABC):
    """Moves history between a managed repository and its external repository."""

    kind: str  # name of the external format, e.g. "git"

    @abstractmethod
    def accepts(self, url: str) -> bool:
        """Whether this exchange can talk to the repository at `url`."""

    @abstractmethod
    async def clone(self, url: str, root: str, ssh_key_path: Optional[str] = None) -> None:
        """Import the external repository into a new managed repository.

        url: the external repository.
        root: folder of the new managed repository.
        ssh_key_path: private key to authenticate with; None = default ssh setup.
        """

    @abstractmethod
    async def fetch(self, repo: "IManagedRepositoryDescriptor", remote: str = "origin") -> None:
        """Bring the remote's new history into `repo`. Local work is not touched."""

    @abstractmethod
    async def push(self, repo: "IManagedRepositoryDescriptor", workspace_path: str, branch: str, remote: str = "origin") -> None:
        """Export `branch` to the remote: the user's commits only, never session work.

        workspace_path: the branch's folder, where the push runs.
        """

    @abstractmethod
    async def default_branch(self, repo: "IManagedRepositoryDescriptor") -> str:
        """The remote's default branch (its HEAD)."""

    @abstractmethod
    async def check(self, repo: "IManagedRepositoryDescriptor", url: str, ssh_key_path: Optional[str],
                    history: bool = True) -> Optional[str]:
        """Whether the repository at `url` can be the remote of `repo`: it answers with this key and,
        with `history`, is empty or shares the history of `repo`. Raises RemoteCheckError, writes
        nothing to `repo`. Returns its default branch (None: it names none)."""


class IManagedRepositoryWorkspaceDescriptor(ABC):
    """The user's side of one branch: pending edits, commits, remote sync, and landing
    session work onto it. It opens the sessions that follow it (get_session()); its own
    operations only use the session commits they are given."""

    path: str    # the branch's folder (the user's working copy)
    branch: str  # branch name

    @abstractmethod
    async def get_snapshot_view(self) -> "IManagedRepositoryWorkspaceDescriptor":
        """This branch frozen now (see the module doc): its folder is recorded, then reads see
        that state; writes raise ReadOnlyViewError. Sessions opened from the view (get_session())
        are views of the same moment. On a view: the view itself."""

    @abstractmethod
    async def get_trial(self, *worktrees: "IManagedRepositoryWorktreeDescriptor") -> "IManagedRepositoryWorkspaceDescriptor":
        """A trial of this descriptor (see the module doc). On a trial: a nested trial.
        worktrees: sessions the trial will also write to (their folders are recorded first)."""

    # -- its sessions ---------------------------------------------------------------------------

    @abstractmethod
    async def get_session(self, session_id: str, path: str) -> "IManagedRepositoryWorktreeDescriptor":
        """A session's worktree on this branch, as it is; nothing is created (see provision()).

        path: its folder (may not exist yet).
        """

    @property
    @abstractmethod
    def snapshot_op(self) -> Optional[str]:
        """Id of the operation a view reads at; None when this is not a view."""

    @abstractmethod
    async def tip_id(self) -> str:
        """Commit id of the branch as sessions' changes are checked against it: its commits and
        the folder's edits as last recorded (a land, a commit, recorded edits change it), at the
        view's moment (on a view) or now (without recording the folder)."""

    @property
    @abstractmethod
    def is_trial(self) -> bool:
        """Whether this is a trial (get_trial())."""

    @abstractmethod
    async def integrate(self) -> None:
        """Keep this trial's writes (see the module doc); the trial stays usable."""

    # -- the user's pending edits --------------------------------------------------------------

    @abstractmethod
    async def list_changed_files(self) -> list[RepositoryChange]:
        """The user's pending edits. Each file is marked STAGED (in the index), UNSTAGED, or
        CONFLICTED."""

    @abstractmethod
    async def list_conflict_files(self) -> list[str]:
        """Files of the working copy that have conflicts."""

    @abstractmethod
    async def list_conflict_regions(self, path: str) -> list[ConflictRegion]:
        """Conflict regions of one file, as found on disk ([] once its markers are gone)."""

    @abstractmethod
    async def list_session_commits(self, session_ids: list[str]) -> dict[str, list[CommitInfo]]:
        """The commits of several sessions' worktrees on this branch, read together: for each
        session what its get_session(...).list_commits() gives (oldest first; [] for none)."""

    @abstractmethod
    async def diff_file(self, path: str, staged: bool = False) -> RepositoryDiff:
        """One file before and after the user's edits.

        staged: True = branch vs index; False = branch vs the file on disk.
        """

    @abstractmethod
    async def stage(self, paths: Optional[list[str]] = None) -> None:
        """Move edits into the index.

        paths: files to stage; None = every edit except conflicted files. Naming a conflicted
            file raises ConflictMarkersError.
        """

    @abstractmethod
    async def unstage(self, paths: Optional[list[str]] = None) -> None:
        """Move edits out of the index; they stay on disk.

        paths: files to unstage; None = all.
        """

    @abstractmethod
    async def revert(self, paths: Optional[list[str]] = None) -> None:
        """Discard edits, staged and unstaged.

        paths: files to revert; None = all.
        """

    @abstractmethod
    async def commit(self, message: str) -> CommitResult:
        """Commit the index as a user commit on the branch.

        message: the commit description.
        Raises IdentityRequiredError without a user identity, ValueError when nothing is staged,
        ConflictMarkersError when the index has conflicts.
        """

    # -- landing session work ------------------------------------------------------------------
    # To check first whether it would apply: the session's list_commits(with_conflicts=True).

    @abstractmethod
    async def land(self, worktree: "IManagedRepositoryWorktreeDescriptor", upto: str, mode: str = "uncommitted",
                   squash_message: Optional[str] = None) -> None:
        """Copy a worktree's commits, from its base up to `upto`, onto the branch, in order. The
        worktree itself is not changed.

        worktree: the session to copy from.
        upto: change id of the last commit to copy (included). Raises ValueError when it is not
            a commit of the worktree.
        mode: "uncommitted" = as unstaged edits in the working copy; "commits" = as user commits
            under the index, each keeping its description (raises IdentityRequiredError without
            an identity).
        squash_message: mode "commits" only: the copies become one commit with this description
            (None: one commit per copied commit).
        Raises ConflictMarkersError (nothing changed) when a copy conflicts.
        """

    # -- remote --------------------------------------------------------------------------------

    @abstractmethod
    async def status(self, remote: str = "origin") -> BranchStatus:
        """Where the branch stands against the remote as last fetched (nothing is fetched: see
        IManagedRepositoryDescriptor.fetch()). Without that remote branch, every user commit
        is ahead.
        """

    @abstractmethod
    async def push(self, remote: str = "origin") -> Optional[int]:
        """Export the branch's user commits. Raises MergeRequiredError when the remote has
        commits not here (pull first): the remote is never rewritten.
        Returns the number of commits that went out (None: not known)."""

    @abstractmethod
    async def pull(self, remote: str = "origin") -> Optional[int]:
        """Fetch and move all local work (commits, index, working copy) on top of the remote.
        Conflicts are left as marks, not errors.
        Returns the number of commits that came in (None: not known)."""


class IManagedRepositoryWorktreeDescriptor(ABC):
    """An agent session's isolated worktree: base ── commits ── working copy.

    Commits stay readable and rewritable after the working copy is gone (a closed session),
    until forget(); then working-copy reads return nothing. Every operation that
    rewrites the working copy also updates its folder.

    While a resolve is open (status().resolving), every rewrite of the commits raises
    ResolveOpenError and changes nothing; sync() does nothing.
    """

    path: str        # the worktree's folder
    branch: str      # the branch it follows
    session_id: str  # the agent session it belongs to

    @abstractmethod
    async def get_snapshot_view(self) -> "IManagedRepositoryWorktreeDescriptor":
        """This worktree frozen now (see the module doc): the branch folder and this folder are
        recorded, then reads see that state; writes raise ReadOnlyViewError. On a view: the
        view itself."""

    @abstractmethod
    async def get_trial(self, *others: "IManagedRepositoryWorktreeDescriptor") -> "IManagedRepositoryWorktreeDescriptor":
        """A trial of this descriptor (see the module doc). On a trial: a nested trial.
        others: sessions the trial will also write to (their folders are recorded first)."""

    @property
    @abstractmethod
    def snapshot_op(self) -> Optional[str]:
        """Id of the operation a view reads at; None when this is not a view."""

    @property
    @abstractmethod
    def is_trial(self) -> bool:
        """Whether this is a trial (get_trial())."""

    @abstractmethod
    async def is_provisioned(self) -> bool:
        """Whether the worktree has its folder and working copy (see provision()). Without them
        only its commits remain: working-copy reads return nothing."""

    @abstractmethod
    async def integrate(self) -> None:
        """Keep this trial's writes (see the module doc); the trial stays usable."""

    @abstractmethod
    async def provision(self) -> None:
        """Create the folder and working copy so an agent can work; nothing when they exist.
        A new session gets its base from the branch folder's current state; work kept by
        remove(keep_work=True) becomes the working copy again, otherwise it
        starts empty on top of the last commit."""

    @abstractmethod
    async def remove(self, keep_work: bool = False) -> None:
        """Drop the working copy and delete the folder. The base and commits stay (still
        readable and rewritable), until forget().

        keep_work: True = keep the work not committed yet (edits not recorded yet included), to
            continue in another folder: the next provision() of this session (at any path)
            brings it back, and a resolve in progress stays open with it. False = drop that
            work (closing the session).
        """

    @abstractmethod
    async def forget(self) -> None:
        """Drop the base and commits for good."""

    @abstractmethod
    async def status(self) -> SessionStatus:
        """Quick summary of where the session stands: changed files in the working copy, how
        far behind the branch it is, and the resolve in progress, if any (conflicts:
        list_conflict_files(); several reads that must agree: get_snapshot_view())."""

    @abstractmethod
    async def commit(self, message: str, amend: Optional[str] = None) -> str:
        """Commit the working copy on top of the last commit. Returns the change id holding the
        work, "" when there was nothing to commit.

        message: the commit description (ignored with amend).
        amend: change id of the last commit, to fold the work into it instead (its description
            kept). Raises ValueError when it is not the last commit.
        Raises ConflictMarkersError while the working copy has conflicts of its own.
        """

    # -- reading -------------------------------------------------------------------------------

    @abstractmethod
    async def list_changed_files(self, commit_id: Optional[str] = None, compare_with_base: bool = True,
                                 commits: Optional[list[CommitInfo]] = None) -> list[RepositoryChange]:
        """Changed files with added/removed line counts.

        commit_id: None = the working copy vs the last commit. Otherwise a commit of the
            worktree (change or commit id; entries marked STAGED, as in CommitInfo.files).
        compare_with_base: with commit_id: True = all commits up to it vs the base; False =
            that commit alone vs its parent.
        commits: with commit_id: the worktree's commits as already read at this view
            (list_commits()), so they are not read again.
        Raises UnknownCommitError when commit_id is not a commit of the worktree.
        """

    @abstractmethod
    async def list_conflict_files(self, commit_id: Optional[str] = None,
                                  commits: Optional[list[CommitInfo]] = None) -> list[str]:
        """Files with conflicts of their own (not ones carried from a commit below).

        commit_id: None = the working copy. Otherwise the files that commit carries conflicted
            (a jj conflict): it would put markers wherever it lands.
        commits: with commit_id: the worktree's commits as already read at this view
            (list_commits()), so they are not read again for each commit.
        Raises UnknownCommitError when commit_id is not a commit of the worktree.
        """

    @abstractmethod
    async def list_added_marker_files(self) -> list[str]:
        """Files the work not handed in yet (the working copy) adds conflict marker lines to
        (<<<<<<< / >>>>>>> as plain text, not a conflict of the repository)."""

    @abstractmethod
    async def list_commits(self, n: Optional[int] = None, with_conflicts: bool = False,
                           rebased: bool = True) -> list[CommitInfo]:
        """The worktree's commits, between base and working copy, oldest first.

        n: only the last n; None = all.
        with_conflicts: also fill each commit's conflict_files: files it conflicts in with the
            branch, or carries conflicted. Costlier; nothing is rewritten.
        rebased: with with_conflicts: True = as if rebased onto the branch now; False = as the
            commits are.
        """

    @abstractmethod
    async def read_diff(self, commit_id: str, compare_with_base: bool = True,
                        commits: Optional[list[CommitInfo]] = None,
                        paths: Optional[list[str]] = None) -> list[tuple[list[tuple], str]]:
        """The git diff a commit of the worktree makes, file by file: its (type, path, lines
        added, lines removed) and its text. A rename is its old path deleted + its new path added.

        compare_with_base: True = the net diff of the commits up to it; False = its own.
        commits: the worktree's commits, as already read. paths: only these files / folders.
        """

    @abstractmethod
    async def diff_file(self, path: str, commit_id: Optional[str] = None,
                        compare_with_base: bool = True, max_size: Optional[int] = None,
                        bytes: bool = False) -> RepositoryDiff:
        """One file before and after; original_exists / modified_exists tell a missing file
        from an empty one.

        commit_id: None = last commit vs the file on disk. Otherwise a commit of the worktree
            (change or commit id).
        compare_with_base: with commit_id: True = at the commit vs at the base; False = vs at
            its parent.
        max_size / bytes (with commit_id): as for read_file, the contents are base64 when
            bytes is set; a version over max_size bytes raises ValueError.
        Raises UnknownCommitError when commit_id is not a commit of the worktree.
        """

    # -- rewriting its commits -----------------------------------------------------------------

    @abstractmethod
    async def abandon_commits(self, change_ids: list[str]) -> list[CommitInfo]:
        """Drop commits; later commits and the working copy move onto what is left. Returns
        the dropped commits.

        change_ids: commits to drop (change ids or unique prefixes).
        """

    @abstractmethod
    async def uncommit(self, change_ids: list[str], into: Optional["IManagedRepositoryWorktreeDescriptor"] = None) -> None:
        """Turn commits back into uncommitted edits.

        change_ids: commits to take out (UnknownCommitError if one isn't the worktree's).
        into: worktree whose working copy receives the edits; None = this one. Its folder is
            updated.
        """

    @abstractmethod
    async def restore_commits(self, commit_ids: list[str]) -> list[CommitInfo]:
        """Put copies of commits (dropped ones too) back on top of the last commit, in order.
        Returns the copies. Refused, nothing changed, on conflicts.

        commit_ids: commit ids (not change ids) of the versions to copy.
        """

    @abstractmethod
    async def describe_change(self, change_id: str, text: str) -> CommitInfo:
        """Replace a commit's description. Returns the commit.

        text: the new description, used as given (not empty).
        """

    @abstractmethod
    async def squash_change(self, change_id: str, into: str = "") -> tuple[CommitInfo, CommitInfo]:
        """Fold a commit into an earlier one, which keeps its description. Returns (folded,
        target).

        into: change id of the target; "" = the previous commit.
        """

    @abstractmethod
    async def split_change(self, change_id: str, paths: list[str], text: str) -> CommitInfo:
        """Move some files of a commit into a new commit right before it. Returns the new one.

        paths: files to move out.
        text: description of the new commit.
        """

    @abstractmethod
    async def move_changes(self, dst: "IManagedRepositoryWorktreeDescriptor", change_ids: list[str]) -> list[CommitInfo]:
        """Move commits to another worktree, on top of its last commit, in order, descriptions
        kept. Returns them as they are in dst. Refused (ValueError naming the files, nothing
        changed) on conflicts.

        dst: the worktree that receives them.
        change_ids: commits to move; [] = all.
        """

    # -- following the branch ------------------------------------------------------------------

    @abstractmethod
    async def sync(self, strict: bool = False) -> list[str]:
        """Catch up with the branch folder: commits and working copy are rebased onto its
        current state. Returns the working-copy files that now conflict.

        strict: True = do nothing if any commit would become conflicted (status().behind stays
            > 0); False = rebase anyway, conflicted commits stay conflicted.
        """

    # -- resolving a conflicted commit in the folder -------------------------------------------
    # One resolve at a time per worktree; while it is open, status().resolving names it.

    @abstractmethod
    async def resolve_open(self, change_id: str = "") -> ResolveOpened:
        """Open a conflicted commit in the folder, with its markers, so it can be fixed there.
        The work in progress is put aside until the resolve ends. Returns the opened commit and
        the other conflicted ones.

        change_id: the commit to open; "" = the first conflicted one. Raises ValueError when no
            commit is conflicted.
        """

    @abstractmethod
    async def resolve_done(self) -> ResolveDone:
        """Write the fix in the folder into the open commit; later commits and the put-aside work
        are re-applied on top. Refused, nothing changed, while its files still have markers.
        Returns the fixed commit and the conflicted commits left."""

    @abstractmethod
    async def resolve_abort(self) -> ChainConflict:
        """Drop the fix in progress and bring the folder back to how it was before
        resolve_open(). Returns the commit that was open (files not filled)."""


class IManagedRepositoryDescriptor(ABC):
    """One managed repository: its branches, graph history and settings. Sessions are reached
    through their branch (IManagedRepositoryWorkspaceDescriptor.get_session())."""

    root: str  # folder of the managed repository

    @abstractmethod
    async def list_branches(self) -> list[str]:
        """Local and remote branch names (internal bookmarks hidden)."""

    # -- reading any commit -----------------------------------------------------------------------

    @abstractmethod
    async def list_commit_files(self, commit_id: str, folder: str = "") -> list[RepositoryFile]:
        """Direct children of a folder in a commit, sorted by name: tracked files and folders
        that hold tracked files.

        commit_id: any commit of the repository.
        folder: path from the repository root; "" = root.
        """

    @abstractmethod
    async def default_branch(self) -> str:
        """The remote's default branch."""

    @abstractmethod
    async def create_branch(self, name: str, from_branch: str) -> None:
        """Create a branch at the user commits of another one. Raises ValueError when it exists.

        from_branch: branch to start from; its pending edits are not included.
        """

    @abstractmethod
    async def get_branch(self, branch: str, path: str) -> IManagedRepositoryWorkspaceDescriptor:
        """The user's workspace of a branch, created at `path` if it has none (as a job on
        the branch's write queue)."""

    @abstractmethod
    async def get_ssh_key(self) -> Optional[str]:
        """Path of the private key used for the remote; None = default ssh setup."""

    @abstractmethod
    async def file_at(self, commit_id: str, path: str) -> tuple[str, bool]:
        """(content, exists) of a file in a commit; a missing file is ("", False). A failed read
        raises.

        commit_id: any commit of the repository.
        """

    @abstractmethod
    async def op_id(self) -> str:
        """Id of the repository's last operation, to detect or undo later changes."""

    @abstractmethod
    async def fetch(self, remote: str = "origin") -> None:
        """Bring the remote's new history in. Local work is not touched. Takes no write queue;
        a branch bookmark moved by the fetch and by a local write is put back where the branch's
        writes keep it."""

    @abstractmethod
    async def has_identity(self) -> bool:
        """Whether a user name and email are set (needed for user commits)."""

    @abstractmethod
    async def set_identity(self, name: str, email: str) -> None:
        """Set the author of user commits."""

    @abstractmethod
    async def get_remote(self) -> Optional[str]:
        """Address of the remote for display (login and query hidden); None = no remote."""

    @abstractmethod
    async def set_remote(self, url: str, key_path: Optional[str]) -> None:
        """Check address and key together, then write both and fetch; on a failure the old ones are
        back. url: "" or the address for display keeps the present one. key_path: None = default ssh setup."""

    @abstractmethod
    async def remove_remote(self) -> None:
        """Forget the remote and its branches. Local work and the key stay."""

    @abstractmethod
    async def use_ssh_key(self, key_path: str) -> None:
        """Use this private key for later fetches and pushes."""


class IManagedRepositoryEngine(ABC):
    """Creates and opens managed repositories."""

    @abstractmethod
    async def open(self, root: str, url: str, ssh_key_path: Optional[str] = None,
                   create: bool = False) -> IManagedRepositoryDescriptor:
        """Open the managed repository at root (the same instance per root), importing it from
        url first when root holds none. An interrupted import is never opened: the next open
        imports again.

        url: the external repository (through a matching exchange).
        ssh_key_path: private key for the import and later fetches/pushes; used only when
            importing. None = default ssh setup.
        create: make the repository of an empty project (see empty_project.py) when root holds
            none; without it that raises FileNotFoundError, nothing is written.
        """

    @abstractmethod
    def read_remote(self, root: str) -> Optional[tuple[Optional[str], Optional[str]]]:
        """(address for display, path of the private key) of the repository at root without opening
        it; None when root holds none or it can't be read. Blocks: call it in a thread."""

    async def has_local_work(self, root: str) -> bool:
        """Whether the repository at root holds changes that are not on its remote: commits on any
        branch, or files changed when it was last read. Without opening it; False when root holds
        none (at the call: one imported meanwhile does not count) or it can't be read."""
