from __future__ import annotations

from agent.shared.interfaces.repository_engine import IRepositoryEngine, RepositoryInfo
from agent.shared.types.repository import (
    ChangeEntry,
    ChangeMarker,
    ChangeType,
    Commit,
    CommitResult,
    ConflictMarkersError,
    MergeConflictError,
    NoGitRepositoryError,
    PendingMergeError,
    RepositoryChange,
    RepositoryDiff,
    Signature,
    SyncConflictError,
    UncommittedChangesError,
)
from agent.shared.interfaces.repository import IRepository

__all__ = [
    "ChangeEntry",
    "ChangeMarker",
    "ChangeType",
    "Commit",
    "CommitResult",
    "ConflictMarkersError",
    "IRepository",
    "IRepositoryEngine",
    "MergeConflictError",
    "NoGitRepositoryError",
    "PendingMergeError",
    "RepositoryChange",
    "RepositoryDiff",
    "RepositoryInfo",
    "Signature",
    "SyncConflictError",
    "UncommittedChangesError",
]
