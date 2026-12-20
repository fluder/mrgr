"""
Pydantic v2 models for git RPC responses.

These models are shared between the agent (serialisation) and the backend
(deserialisation / type-safe access) via the ``api_interface`` package.
"""
from typing import Literal, Optional

from pydantic import BaseModel


class DiffFileContentSchema(BaseModel):
    """Side-by-side original and modified content for a single file."""

    path: str
    original: str
    modified: str


class StatusEntrySchema(BaseModel):
    """A single entry from ``git status`` with raw flags and human labels."""

    path: str
    flags: int          # Raw libgit2 status flags bitmask
    labels: list[str]   # Human-readable flag names (e.g. "index_new")


class WorkspaceStatusSchema(BaseModel):
    workspace: str
    changes: list[StatusEntrySchema]


class WorkspaceListSchema(BaseModel):
    workspaces: list[WorkspaceStatusSchema]


class CommitResultSchema(BaseModel):
    """Result of a ``git commit`` RPC call."""

    commit_id: str


# ── Request schemas (agent RPC calls) ────────────────────────────────────────

class GitChangesSchema(BaseModel):
    type: Literal["git_changes"] = "git_changes"
    repo_path: str
    workspace: str


class GitExternalChangesSchema(BaseModel):
    type: Literal["git_external_changes"] = "git_external_changes"
    repo_path: str
    workspace: str


class GitDiffFileSchema(BaseModel):
    type: Literal["git_diff_file"] = "git_diff_file"
    repo_path: str
    workspace: Optional[str] = None
    path: str
    a: str = "HEAD"
    b: Optional[str] = None
    staged: bool = False


class GitCommitSchema(BaseModel):
    type: Literal["git_commit"] = "git_commit"
    repo_path: str
    workspace: Optional[str] = None
    message: str


class GitRemoveFileSchema(BaseModel):
    type: Literal["git_remove_file"] = "git_remove_file"
    repo_path: str
    workspace: Optional[str] = None
    path: str


class GitStageSchema(BaseModel):
    type: Literal["git_stage"] = "git_stage"
    repo_path: str
    workspace: Optional[str] = None
    paths: list[str] = []


class GitUnstageSchema(BaseModel):
    type: Literal["git_unstage"] = "git_unstage"
    repo_path: str
    workspace: Optional[str] = None
    paths: list[str] = []


class GitRevertFileSchema(BaseModel):
    type: Literal["git_revert_file"] = "git_revert_file"
    repo_path: str
    workspace: Optional[str] = None
    path: str


class GitListWorkspacesSchema(BaseModel):
    type: Literal["git_list_workspaces"] = "git_list_workspaces"
    repo_path: str


class GitReadFileSchema(BaseModel):
    type: Literal["git_read_file"] = "git_read_file"
    repo_path: str
    workspace: str
    worktree: Optional[str] = None
    rel_path: str


class GitWriteFileSchema(BaseModel):
    type: Literal["git_write_file"] = "git_write_file"
    repo_path: str
    workspace: str
    rel_path: str
    content: str


class GitListDirSchema(BaseModel):
    type: Literal["git_list_dir"] = "git_list_dir"
    repo_path: str
    workspace: str
    worktree: Optional[str] = None
    rel_path: str = ""


class GitWatchPathSchema(BaseModel):
    repo_path: str
    workspace: str
    worktree: Optional[str] = None


class GitUpdateWatchSchema(BaseModel):
    type: Literal["git_update_watch"] = "git_update_watch"
    paths: list[GitWatchPathSchema] = []
