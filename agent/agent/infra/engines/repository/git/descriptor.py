"""Descriptor handle returned by GitRepositoryEngine — all git operations live here."""
from __future__ import annotations

import asyncio
import os
import shlex
from dataclasses import dataclass
from typing import Optional

import pygit2

from agent.utils import safe_abs_path
from agent.utils.git import CONFLICT_MARKERS, execute_git, open_repo, parse_conflict_regions
from agent.shared.types.repository import (
    CommitResult,
    ConflictRegion,
    IdentityRequiredError,
    MergeRequiredError,
    RepositoryChange,
    RepositoryDiff,
)
from agent.shared.interfaces.repository_engine import IRepositoryDescriptor
from agent.log import git as logger

from . import utils


@dataclass
class GitRepositoryDescriptor(IRepositoryDescriptor):
    path: str

    # -- branch navigation --------------------------------------------------------

    async def current_branch(self) -> str:
        def _get() -> str:
            repo = open_repo(self.path)
            if repo.head_is_unborn or repo.head_is_detached:
                raise ValueError("cannot get current branch: HEAD is unborn or detached")
            return repo.head.shorthand
        return await asyncio.to_thread(_get)

    async def list_branches(self) -> list[str]:
        def _list() -> list[str]:
            repo = open_repo(self.path)
            return list(repo.listall_branches(pygit2.GIT_BRANCH_LOCAL))
        return await asyncio.to_thread(_list)

    async def list_conflict_files(self) -> list[str]:
        repo_path = self.path
        def _scan() -> list[str]:
            repo = open_repo(repo_path)
            hits = []
            for rel_path, flags in repo.status().items():
                if flags & pygit2.GIT_STATUS_IGNORED:
                    continue
                if flags & pygit2.GIT_STATUS_CONFLICTED:
                    hits.append(rel_path)
                    continue
                # full_path = os.path.join(repo.workdir, rel_path)
                # try:
                #     with open(full_path, encoding="utf-8", errors="replace") as f:
                #         for line in f:
                #             if any(line.startswith(m) for m in CONFLICT_MARKERS):
                #                 hits.append(rel_path)
                #                 break
                # except (FileNotFoundError, IsADirectoryError, OSError):
                #     continue
            return hits
        return await asyncio.to_thread(_scan)

    async def list_conflict_regions(self, path: str) -> list[ConflictRegion]:
        full = safe_abs_path(self.path, path)
        def _read() -> str:
            try:
                with open(full, encoding="utf-8", errors="replace") as f:
                    return f.read()
            except (FileNotFoundError, IsADirectoryError, OSError):
                return ""
        text = await asyncio.to_thread(_read)
        return [ConflictRegion(**r) for r in parse_conflict_regions(text)]

    async def ahead_behind(self) -> tuple[int, int]:
        # Refresh remote-tracking refs first so the comparison reflects the real
        # remote state, not whatever was last fetched. Best-effort: on failure
        # (offline, auth) fall back to the stale local refs.
        try:
            await execute_git(self.path, "fetch", "origin")
        except RuntimeError as e:
            logger.debug("ahead_behind path=%s: fetch origin failed, using stale refs: %s", self.path, e)

        def _compute() -> tuple[int, int]:
            repo = open_repo(self.path)
            if repo.head_is_unborn or repo.head_is_detached:
                logger.debug(
                    "ahead_behind path=%s -> (0,0): HEAD unborn=%s detached=%s",
                    self.path, repo.head_is_unborn, repo.head_is_detached,
                )
                return (0, 0)
            shorthand = repo.head.shorthand
            branch = repo.branches.local.get(shorthand)
            # Prefer the configured upstream; fall back to origin/<branch>.
            remote_oid = None
            remote_src = None
            try:
                upstream = branch.upstream if branch else None
            except (KeyError, pygit2.GitError) as e:
                logger.debug("ahead_behind path=%s: upstream lookup failed for %r: %s", self.path, shorthand, e)
                upstream = None
            if upstream is not None:
                remote_oid = upstream.target
                remote_src = f"upstream({upstream.branch_name})"
            else:
                remote_branch = repo.branches.remote.get(f"origin/{shorthand}")
                if remote_branch is not None:
                    remote_oid = remote_branch.target
                    remote_src = f"origin/{shorthand}"
            if remote_oid is None:
                logger.debug(
                    "ahead_behind path=%s branch=%s -> (0,0): no upstream and no origin/%s (remotes=%s)",
                    self.path, shorthand, shorthand, list(repo.branches.remote),
                )
                return (0, 0)
            result = repo.ahead_behind(repo.head.target, remote_oid)
            logger.debug(
                "ahead_behind path=%s branch=%s local=%s remote=%s(%s) -> ahead=%d behind=%d",
                self.path, shorthand, repo.head.target, remote_oid, remote_src, result[0], result[1],
            )
            return result
        return await asyncio.to_thread(_compute)

    async def create_branch(self, name: str) -> None:
        def _create() -> None:
            r = open_repo(self.path)
            commit = r.head.peel(pygit2.Commit)
            r.create_branch(name, commit, False)
        await asyncio.to_thread(_create)

    async def checkout(self, branch: str) -> None:
        await execute_git(self.path, "checkout", branch)

    # -- status / diff -----------------------------------------------------------------------

    async def get_changes(self) -> list[RepositoryChange]:
        path = self.path
        def _get() -> list[RepositoryChange]:
            r = open_repo(path)
            workdir = r.workdir or path
            result = []
            for p, flags in r.status().items():
                if flags & pygit2.GIT_STATUS_IGNORED:
                    continue
                try:
                    mtime = os.stat(os.path.join(workdir, p)).st_mtime
                except OSError:
                    mtime = 0.0
                result.append(utils.status_to_change(p, flags, last_modified=mtime))
            return result
        return await asyncio.to_thread(_get)

    async def get_ssh_key(self) -> Optional[str]:
        try:
            out, _ = await execute_git(self.path, "config", "--get", "core.sshCommand")
        except RuntimeError:
            return None  # unset -> git config --get exits non-zero
        tokens = shlex.split(out.strip())
        for i, tok in enumerate(tokens):
            if tok == "-i":
                return tokens[i + 1] if i + 1 < len(tokens) else None
            if tok.startswith("-i") and len(tok) > 2:
                return tok[2:]
        return None

    async def diff_file(
        self,
        path: str,
        a: str = "HEAD",
        b: Optional[str] = None,
        staged: bool = False,
    ) -> RepositoryDiff:
        repo_path = self.path
        def _diff() -> RepositoryDiff:
            r = open_repo(repo_path)

            def _blob(ref: str) -> str:
                spec = f"{ref}:{path}"
                try:
                    blob = r.revparse_single(spec)
                    return blob.data.decode("utf-8", errors="replace")
                except (KeyError, pygit2.GitError):
                    return ""

            original = _blob(a) if a else ""
            if b:
                modified = _blob(b)
            elif staged:
                r.index.read()
                try:
                    entry = r.index[path]
                    modified = r.get(entry.id).data.decode("utf-8", errors="replace")
                except KeyError:
                    modified = ""
            else:
                abs_path = os.path.join(r.workdir, path)
                try:
                    with open(abs_path, encoding="utf-8", errors="replace") as f:
                        modified = f.read()
                except FileNotFoundError:
                    modified = ""
            return RepositoryDiff(path=path, original=original, modified=modified)
        return await asyncio.to_thread(_diff)

    # -- staging / commit --------------------------------------------------------------------

    async def stage(self, paths: Optional[list[str]] = None) -> None:
        repo_path = self.path
        def _stage() -> None:
            r = open_repo(repo_path)
            r.index.read()
            if paths:
                workdir = r.workdir or r.path
                for p in paths:
                    p_norm = p.rstrip("/" + os.sep)
                    full = os.path.join(workdir, p_norm)
                    if os.path.isdir(full):
                        r.index.add_all([p_norm])
                    elif os.path.exists(full):
                        r.index.add(p_norm)
                    else:
                        try:
                            r.index.remove(p_norm)
                        except KeyError:
                            pass
            else:
                r.index.add_all()
            r.index.write()
        await asyncio.to_thread(_stage)

    async def unstage(self, paths: Optional[list[str]] = None) -> None:
        repo_path = self.path
        def _unstage() -> None:
            r = open_repo(repo_path)
            r.index.read()
            head_commit = r.head.peel(pygit2.Commit)
            if paths:
                for p in paths:
                    try:
                        entry = head_commit.tree[p]
                        r.index.add(pygit2.IndexEntry(p, entry.id, entry.filemode))
                    except KeyError:
                        try:
                            r.index.remove(p)
                        except KeyError:
                            pass
            else:
                r.index.read_tree(head_commit.tree)
            r.index.write()
        await asyncio.to_thread(_unstage)

    async def reset(self) -> None:
        await execute_git(self.path, "reset", "--hard", "HEAD")

    async def reset_to(self, ref: str) -> None:
        await execute_git(self.path, "reset", "--hard", ref)

    async def revert(self, paths: Optional[list[str]] = None) -> None:
        repo_path = self.path
        def _revert() -> None:
            repo = open_repo(repo_path)
            head_commit = repo.head.peel(pygit2.Commit)
            target_paths = paths
            if target_paths is None:
                target_paths = [p for p, flags in repo.status().items() if not (flags & pygit2.GIT_STATUS_IGNORED)]
            for p in target_paths:
                abs_path = safe_abs_path(repo.workdir, p)
                try:
                    entry = head_commit.tree[p]
                    blob = repo.get(entry.id)
                    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
                    with open(abs_path, "wb") as f:
                        f.write(blob.data)
                    os.chmod(abs_path, 0o755 if entry.filemode & 0o111 else 0o644)
                except KeyError:
                    if os.path.exists(abs_path):
                        os.remove(abs_path)
            repo.index.read()
            repo.index.read_tree(head_commit.tree)
            repo.index.write()
        await asyncio.to_thread(_revert)

    async def commit(self, message: str) -> CommitResult:
        await self.ensure_can_commit()
        repo_path = self.path
        def _commit() -> CommitResult:
            r = open_repo(repo_path)
            r.index.read()
            tree = r.index.write_tree()  # raises if the index still has unmerged (conflicted) entries
            head_commit = r.head.peel(pygit2.Commit)
            # Completing a merge: a second parent (MERGE_HEAD) makes this a merge
            # commit, and such a commit is valid even when the tree matches HEAD
            # (e.g. the conflict was resolved entirely to "ours").
            try:
                merge_head = r.lookup_reference("MERGE_HEAD").target
            except KeyError:
                merge_head = None
            parents = [head_commit.id]
            if merge_head is not None:
                parents.append(merge_head)
            elif tree == head_commit.tree_id:
                raise ValueError("nothing staged to commit")
            try:
                sig = r.default_signature
            except Exception:
                sig = pygit2.Signature("Unknown", "unknown@example.com")
            oid = r.create_commit(r.head.name, sig, sig, message, tree, parents)
            if merge_head is not None:
                r.state_cleanup()  # clear MERGE_HEAD/MERGE_MSG so the merge is finished
            return CommitResult(commit_id=str(oid), commit=utils.pygit_to_commit(r.get(oid)))
        return await asyncio.to_thread(_commit)

    # -- remote ------------------------------------------------------------------------------

    async def count_commits(self, *revs: str) -> int:
        """Number of commits the revisions reach (as `git rev-list` reads them, e.g. "a..b")."""
        out, _ = await execute_git(self.path, "rev-list", "--count", *revs)
        return int(out)

    async def push(self, remote: str = "origin") -> Optional[int]:
        outgoing = await self._count_outgoing(remote)
        await execute_git(self.path, "push", remote, "HEAD")
        return outgoing

    async def pull(self, remote: str = "origin", allow_merge: bool = False) -> Optional[int]:
        head = await self._head_commit()
        await self._pull(remote, allow_merge)
        if head is None:
            return None
        try:
            # Against what was fetched: neither own commits nor the merge commit are in it.
            return await self.count_commits(f"{head}..FETCH_HEAD")
        except RuntimeError as e:
            logger.debug("count of the pull failed path=%s: %s", self.path, e)
            return None

    async def _head_commit(self) -> Optional[str]:
        try:
            out, _ = await execute_git(self.path, "rev-parse", "--verify", "HEAD")
        except RuntimeError:
            return None  # no commit yet
        return out.strip()

    async def _count_outgoing(self, remote: str) -> Optional[int]:
        """The commits a push sends. None: not known, or a new branch without commits of its own
        (it is still pushed, so not "nothing")."""
        try:
            tracked = f"refs/remotes/{remote}/{await self.current_branch()}"
            known, _ = await execute_git(self.path, "for-each-ref", "--format=%(refname)", tracked)
            if tracked in known.splitlines():
                return await self.count_commits(f"{tracked}..HEAD")
            return await self.count_commits("HEAD", "--not", f"--remotes={remote}") or None
        except (RuntimeError, ValueError, pygit2.GitError) as e:
            logger.debug("count of the push failed path=%s: %s", self.path, e)
            return None

    async def _pull(self, remote: str, allow_merge: bool) -> None:
        if not allow_merge:
            # --ff-only never merges: it fast-forwards or fails cleanly (no markers).
            try:
                await execute_git(self.path, "pull", "--ff-only", remote)
            except RuntimeError:
                _, behind = await self.ahead_behind()
                if behind > 0:
                    raise MergeRequiredError(behind=behind)
                raise
            return
        # Merge pull on a clean tree (caller is responsible for stash/unstash).
        # A successful auto-merge creates a commit, so identity must be set.
        await self.ensure_can_commit()
        try:
            await execute_git(self.path, "pull", "--no-rebase", "--no-edit", remote)
        except RuntimeError:
            if not await self.list_conflict_files():
                raise

            # Conflict: MERGE_HEAD is set, markers written into working tree; return normally.

    async def ensure_can_commit(self) -> None:
        if not await self.has_identity():
            raise IdentityRequiredError()

    async def save_stash(self, name: str, keep: bool = False) -> None:
        await execute_git(self.path, "stash", "push", "-m", name)
        if keep:
            await self.apply_stash(name)

    async def apply_stash(self, name: str) -> None:
        out, _ = await execute_git(self.path, "stash", "list")
        for line in out.splitlines():
            if name in line:
                ref = line.split(":")[0].strip()  # e.g. "stash@{0}"
                try:
                    await execute_git(self.path, "stash", "apply", ref)
                except RuntimeError:
                    pass  # conflict: markers written into working tree, caller checks for them
                return

    async def remove_stash(self, name: str) -> None:
        out, _ = await execute_git(self.path, "stash", "list")
        for line in out.splitlines():
            if name in line:
                ref = line.split(":")[0].strip()
                await execute_git(self.path, "stash", "drop", ref)
                return

    async def has_stash(self, name: str) -> bool:
        out, _ = await execute_git(self.path, "stash", "list")
        return any(name in line for line in out.splitlines())

    async def has_identity(self) -> bool:
        for key in ("user.name", "user.email"):
            try:
                out, _ = await execute_git(self.path, "config", "--get", key)
            except RuntimeError:
                return False  # unset -> git config --get exits non-zero
            if not out.strip():
                return False
        return True

    async def has_pending_merge(self) -> bool:
        return await self._has_merge_head()

    async def set_identity(self, name: str, email: str) -> None:
        # Local (not --global): scope the identity to this repository.
        await execute_git(self.path, "config", "user.name", name)
        await execute_git(self.path, "config", "user.email", email)

    async def use_ssh_key(self, key_path: str) -> None:
        # IdentitiesOnly=yes stops ssh from also offering the agent's default keys.
        ssh_command = f"ssh -i {shlex.quote(key_path)} -o IdentitiesOnly=yes"
        await execute_git(self.path, "config", "core.sshCommand", ssh_command)

    # -- merge -------------------------------------------------------------------------------

    async def merge_abort(self) -> None:
        if await self._has_merge_head():
            await execute_git(self.path, "merge", "--abort")

    async def _has_merge_head(self) -> bool:
        try:
            await execute_git(self.path, "rev-parse", "-q", "--verify", "MERGE_HEAD")
            return True
        except RuntimeError:
            return False
