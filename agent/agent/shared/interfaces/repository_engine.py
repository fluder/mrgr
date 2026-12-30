from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

from agent.shared.types.repository import ChangeEntry, ChangeMarker, ChangeType, ConflictRegion, RepositoryChange, CommitResult, RepositoryDiff


@dataclass
class RepositoryInfo:
    branch: str
    branches: list[str]


class IRepositoryDescriptor(ABC):
    """A handle on a single checked-out VCS working directory (the physical repository).

    Everything happens in that one folder: branches are switched in place with
    checkout(), and changes, staging, commits, stashes, merge state and remote
    sync all apply to it. There are no extra worktrees or agent sessions; for
    those see IManagedRepositoryDescriptor.

    Every concrete descriptor must expose a ``path: str`` attribute — the
    absolute filesystem path to the working directory.
    """

    # -- branch navigation --------------------------------------------------------

    @abstractmethod
    async def current_branch(self) -> str:
        """Return the name of the currently checked-out branch."""

    @abstractmethod
    async def list_branches(self) -> list[str]:
        """Return all local branch names."""

    @abstractmethod
    async def list_conflict_files(self) -> list[str]:
        """Return paths of files that contain unresolved conflict markers."""

    @abstractmethod
    async def list_conflict_regions(self, path: str) -> list[ConflictRegion]:
        """Return the conflict regions in `path` (engine-dependent marker parsing)."""

    @abstractmethod
    async def ahead_behind(self) -> tuple[int, int]:
        """Return (ahead, behind) commit counts of the current branch relative to its
        remote tracking branch. (0, 0) when there is no upstream or HEAD is detached."""

    @abstractmethod
    async def create_branch(self, name: str) -> None:
        """Create a new branch from HEAD."""

    @abstractmethod
    async def checkout(self, branch: str) -> None: ...

    # -- status / diff -----------------------------------------------------------------------

    @abstractmethod
    async def get_changes(self) -> list[RepositoryChange]: ...

    @abstractmethod
    async def get_ssh_key(self) -> Optional[str]:
        """Return the path of the SSH private key currently configured for
        remote operations, or None when none is set."""

    @abstractmethod
    async def diff_file(
        self,
        path: str,
        a: str = "HEAD",
        b: Optional[str] = None,
        staged: bool = False,
    ) -> RepositoryDiff: ...

    # -- staging / commit --------------------------------------------------------------------

    @abstractmethod
    async def stage(self, paths: Optional[list[str]] = None) -> None: ...

    @abstractmethod
    async def unstage(self, paths: Optional[list[str]] = None) -> None: ...

    @abstractmethod
    async def revert(self, paths: Optional[list[str]] = None) -> None: ...

    @abstractmethod
    async def reset(self) -> None:
        """Reset index and working tree to HEAD, discarding all uncommitted changes."""

    @abstractmethod
    async def reset_to(self, ref: str) -> None:
        """Reset index and working tree to ref, discarding all uncommitted changes."""

    @abstractmethod
    async def commit(self, message: str) -> CommitResult: ...

    @abstractmethod
    async def ensure_can_commit(self) -> None:
        """Raise IdentityRequiredError if no committer identity is configured."""

    # -- stash -------------------------------------------------------------------------------

    @abstractmethod
    async def save_stash(self, name: str, keep: bool = False) -> None:
        """Stash current tracked changes under the given name. If keep is True, re-apply the stash so the working tree is left unchanged."""

    @abstractmethod
    async def apply_stash(self, name: str) -> None:
        """Apply the stash saved under name on top of the current working tree without removing it. On conflict, writes markers into the working tree and returns normally; caller checks for conflicts."""

    @abstractmethod
    async def remove_stash(self, name: str) -> None:
        """Drop the stash saved under name. No-op if no such stash exists."""

    @abstractmethod
    async def has_stash(self, name: str) -> bool:
        """True if a stash saved under name is still present."""

    @abstractmethod
    async def has_identity(self) -> bool:
        """True if a committer identity (user.name and user.email) is configured."""

    @abstractmethod
    async def has_pending_merge(self) -> bool:
        """True if MERGE_HEAD is present (a merge commit still needs to be made)."""

    # -- remote ------------------------------------------------------------------------------

    @abstractmethod
    async def push(self, remote: str = "origin") -> Optional[int]:
        """Returns the number of commits that went out (None: not known)."""

    @abstractmethod
    async def pull(self, remote: str = "origin", allow_merge: bool = False) -> Optional[int]:
        """Returns the number of commits that came in, without the merge commit the pull
        itself makes (None: not known)."""

    @abstractmethod
    async def set_identity(self, name: str, email: str) -> None:
        """Configure the committer identity for this working copy."""

    @abstractmethod
    async def use_ssh_key(self, key_path: str) -> None:
        """Authenticate this working copy's remote operations with the SSH
        private key at key_path (e.g. git sets core.sshCommand)."""

    # -- merge -------------------------------------------------------------------------------

    @abstractmethod
    async def merge_abort(self) -> None:
        """Abort an in-progress merge. Equivalent to git merge --abort."""


class IRepositoryEngine(ABC):
    """Factory that opens IRepositoryDescriptor handles from filesystem paths."""

    @abstractmethod
    async def open(self, path: str) -> IRepositoryDescriptor:
        """Return a descriptor for the repository working directory at path."""

    @abstractmethod
    async def clone(self, url: str, dest_path: str) -> IRepositoryDescriptor:
        """Clone url into dest_path and return a descriptor for the result."""

    @abstractmethod
    def is_provisioned(self, path: str) -> bool:
        """Return True if path contains a valid VCS working directory."""

    @abstractmethod
    def lock(self, path: str) -> asyncio.Lock:
        """Return the asyncio.Lock for path. Same path always returns the same instance."""
