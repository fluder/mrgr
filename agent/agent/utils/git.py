import asyncio
import os
import re
from typing import Optional
from urllib.parse import urlparse

import pygit2

from agent.log import git as logger

DELTA_STATUS: dict[int, str] = {
    pygit2.GIT_DELTA_UNMODIFIED: "unmodified",
    pygit2.GIT_DELTA_ADDED:      "added",
    pygit2.GIT_DELTA_DELETED:    "deleted",
    pygit2.GIT_DELTA_MODIFIED:   "modified",
    pygit2.GIT_DELTA_RENAMED:    "renamed",
    pygit2.GIT_DELTA_COPIED:     "copied",
    pygit2.GIT_DELTA_IGNORED:    "ignored",
    pygit2.GIT_DELTA_UNTRACKED:  "untracked",
    pygit2.GIT_DELTA_TYPECHANGE: "typechange",
    pygit2.GIT_DELTA_UNREADABLE: "wt_unreadable",
    pygit2.GIT_DELTA_CONFLICTED: "conflicted",
}


async def execute_git(cwd: str, *args: str, stdin: bytes | None = None) -> tuple[str, str]:
    logger.debug("git %s", " ".join(args))
    proc = await asyncio.create_subprocess_exec(
        "git", "-C", cwd, *args,
        stdin=asyncio.subprocess.PIPE if stdin is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate(input=stdin)
    stdout = out.decode(errors="replace")
    stderr = err.decode(errors="replace")
    if stdout:
        logger.debug("stdout: %s", stdout.rstrip())
    if stderr:
        logger.debug("stderr: %s", stderr.rstrip())
    if proc.returncode != 0:
        raise RuntimeError(stderr.strip() or f"git {' '.join(args)} failed (exit {proc.returncode})")
    return stdout, stderr


def resolve_repo_path(repo_path: str, root_folder: str) -> str:
    """Resolve a relative repo_path to an absolute path within root_folder.
    Raises PermissionError if the result would escape root_folder."""
    abs_root = os.path.abspath(root_folder)
    abs_repo = os.path.normpath(os.path.join(abs_root, repo_path))
    if not (abs_repo == abs_root or abs_repo.startswith(abs_root + os.sep)):
        raise PermissionError(f"repo_path {repo_path!r} is outside root folder {root_folder!r}")
    return abs_repo


def git_branch_slug(branch: str) -> str:
    return branch.replace("/", "-")


_SCP_LIKE = re.compile(r"^(?:[^@/]+@)?(?P<host>[^:/]+):(?P<path>.+)$")


def parse_git_url(url: str) -> tuple[str, str]:
    """Split a git remote URL into (host, repo_path).

    ``repo_path`` has no leading slash and no trailing ``.git`` (e.g. ``"owner/repo"``,
    possibly with more segments for nested groups). Mirrors the directory layout ghq
    used to produce, for both scp-like (``git@host:owner/repo.git``) and URL-style
    (``https://host/owner/repo.git``, ``ssh://host/owner/repo.git``) remotes.
    """
    url = url.strip()
    if "://" in url:
        parsed = urlparse(url)
        host, path = parsed.hostname, parsed.path
    else:
        match = _SCP_LIKE.match(url)
        if match is None:
            raise ValueError(f"cannot determine git host from url {url!r}")
        host, path = match.group("host"), match.group("path")

    if not host:
        raise ValueError(f"cannot determine git host from url {url!r}")

    path = path.strip("/")
    if path.endswith(".git"):
        path = path[: -len(".git")]
    if not path:
        raise ValueError(f"cannot determine repo path from url {url!r}")

    return host, path


def open_repo(path: str) -> pygit2.Repository:
    git_dir = pygit2.discover_repository(path)
    if not git_dir:
        raise ValueError(f"no git repository at {path!r}")
    # discover_repository returns the .git dir for non-bare repos
    # (e.g. /path/repo/.git/). Opening that path directly causes pygit2
    # to treat the repo as bare. Strip the .git suffix to open properly.
    git_dir_norm = git_dir.rstrip("/").rstrip(os.sep)
    if os.path.basename(git_dir_norm) == ".git":
        return pygit2.Repository(os.path.dirname(git_dir_norm))
    return pygit2.Repository(git_dir)


CONFLICT_MARKERS = ("<<<<<<<", "=======", ">>>>>>>")


def parse_conflict_regions(text: str) -> list[dict]:
    """Parse git conflict markers into regions (0-based line indices).

    Each region is {start, base, sep, end}: the line of ``<<<<<<<``, the ``|||||||``
    base marker (diff3, else -1), the ``=======`` separator, and the ``>>>>>>>``
    marker. "ours" is start+1..(base or sep); "theirs" is sep+1..end. Marker syntax
    is git-specific, so this lives in the git engine utils.
    """
    regions: list[dict] = []
    start: Optional[int] = None
    base = -1
    sep: Optional[int] = None
    for i, line in enumerate(text.splitlines()):
        if line.startswith("<<<<<<<"):
            start, base, sep = i, -1, None
        elif start is None:
            continue
        elif line.startswith("|||||||"):
            base = i
        elif sep is None and line.startswith("======="):
            sep = i
        elif line.startswith(">>>>>>>"):
            if sep is not None:
                regions.append({"start": start, "base": base, "sep": sep, "end": i})
            start, base, sep = None, -1, None
    return regions


def scan_conflict_markers(root: str, files: list[str]) -> list[str]:
    """Return the subset of ``files`` (relative to ``root``) that contain conflict markers."""
    hits: list[str] = []
    for rel in files:
        full = os.path.join(root, rel)
        try:
            with open(full, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    if any(line.startswith(m) for m in CONFLICT_MARKERS):
                        hits.append(rel)
                        break
        except (FileNotFoundError, IsADirectoryError, OSError):
            continue
    return hits


def build_diff(
    repo: pygit2.Repository,
    a_ref: Optional[str],
    b_ref: Optional[str],
    staged: bool,
) -> pygit2.Diff:
    if a_ref and b_ref:
        a = repo.revparse_single(a_ref).peel(pygit2.Commit)
        b = repo.revparse_single(b_ref).peel(pygit2.Commit)
        return repo.diff(a, b)
    elif a_ref:
        a = repo.revparse_single(a_ref).peel(pygit2.Commit)
        return repo.diff(a, cached=staged)
    else:
        return repo.diff(cached=staged)
