"""Shared git helpers for status-flag translation and commit mapping."""
from __future__ import annotations

import pygit2

from agent.shared.types.repository import (
    ChangeEntry, ChangeMarker, ChangeType,
    Commit, Signature, RepositoryChange,
)


_STATUS_ENTRIES: list[tuple[int, ChangeMarker, ChangeType]] = [
    (pygit2.GIT_STATUS_INDEX_NEW,        ChangeMarker.STAGED,     ChangeType.ADDED),
    (pygit2.GIT_STATUS_INDEX_MODIFIED,   ChangeMarker.STAGED,     ChangeType.MODIFIED),
    (pygit2.GIT_STATUS_INDEX_DELETED,    ChangeMarker.STAGED,     ChangeType.DELETED),
    (pygit2.GIT_STATUS_INDEX_RENAMED,    ChangeMarker.STAGED,     ChangeType.RENAMED),
    (pygit2.GIT_STATUS_INDEX_TYPECHANGE, ChangeMarker.STAGED,     ChangeType.TYPECHANGE),
    (pygit2.GIT_STATUS_WT_NEW,           ChangeMarker.UNTRACKED,  ChangeType.ADDED),
    (pygit2.GIT_STATUS_WT_MODIFIED,      ChangeMarker.UNSTAGED,   ChangeType.MODIFIED),
    (pygit2.GIT_STATUS_WT_DELETED,       ChangeMarker.UNSTAGED,   ChangeType.DELETED),
    (pygit2.GIT_STATUS_WT_TYPECHANGE,    ChangeMarker.UNSTAGED,   ChangeType.TYPECHANGE),
    (pygit2.GIT_STATUS_WT_RENAMED,       ChangeMarker.UNSTAGED,   ChangeType.RENAMED),
    (pygit2.GIT_STATUS_WT_UNREADABLE,    ChangeMarker.UNSTAGED,   ChangeType.UNREADABLE),
    (pygit2.GIT_STATUS_CONFLICTED,       ChangeMarker.CONFLICTED, ChangeType.MODIFIED),
]


def status_to_change(path: str, flags: int, *, last_modified: float = 0.0) -> RepositoryChange:
    return RepositoryChange(
        path=path,
        last_modified=last_modified,
        entries=[
            ChangeEntry(marker=marker, type=type_)
            for flag, marker, type_ in _STATUS_ENTRIES
            if flags & flag
        ],
    )


def pygit_to_commit(c: pygit2.Commit) -> Commit:
    return Commit(
        id=str(c.id),
        short_id=str(c.id)[:8],
        summary=c.message.splitlines()[0] if c.message else "",
        message=c.message or "",
        author=Signature(name=c.author.name, email=c.author.email, time=c.author.time, offset=c.author.offset),
        committer=Signature(name=c.committer.name, email=c.committer.email, time=c.committer.time, offset=c.committer.offset),
        parent_ids=[str(p) for p in c.parent_ids],
        tree_id=str(c.tree_id),
    )
