"""Import/export engines for jj-managed repositories.

The managed repository is always a jj repo; an exchange moves history across its
boundary. GitExchange talks to any git remote (URL or local repository path) through
jj's own git integration, so the result can be pulled from / pushed to plain git.
"""
from __future__ import annotations

import os
import re
import shlex
from typing import TYPE_CHECKING, Optional

import agent.settings as settings
from agent.log import git as logger
from agent.shared.interfaces.managed_repository_engine import IRepositoryExchange

from .cli import JJError, JJManager, bookmark

if TYPE_CHECKING:
    from .repository import JJManagedRepositoryDescriptor


def ssh_command(key_path: str) -> str:
    # IdentitiesOnly=yes stops ssh from also offering the agent's default keys.
    return f"ssh -i {shlex.quote(key_path)} -o IdentitiesOnly=yes"


def _clone_error(stderr: str) -> str:
    """The part of a failed clone's output that says why: drops jj's identity warnings and
    hints, progress lines and ssh's known-hosts notes; the git lines are kept."""
    noise = ("Warning:", "Hint:", "Until configured", "pushed to remotes", "Fetching into", "jj config set")
    lines = []
    for line in stderr.splitlines():
        line = line.strip()
        if not line or line.startswith(noise) or "to the list of known hosts" in line:
            continue
        line = re.sub(r"^(git: )+", "", line)
        if line not in lines:
            lines.append(line)
    return " ".join(lines) or stderr.strip()


class GitExchange(IRepositoryExchange):
    kind = "git"

    def accepts(self, url: str) -> bool:
        # Any URL git understands, or a local directory holding a git repository.
        if os.path.isdir(url):
            return os.path.exists(os.path.join(url, ".git")) or os.path.exists(os.path.join(url, "HEAD"))
        return bool(re.match(r"^(https?|ssh|git|file)://", url) or re.match(r"^[^@/\s]+@[^:/\s]+:", url))

    async def clone(self, url: str, root: str, ssh_key_path: Optional[str] = None) -> None:
        os.makedirs(os.path.dirname(root), exist_ok=True)
        env = {"GIT_SSH_COMMAND": ssh_command(ssh_key_path)} if ssh_key_path else None
        try:
            await JJManager(None).git_clone(url, root, env=env, timeout=settings.CLONE_TIMEOUT)
        except JJError as e:
            raise RuntimeError(f"clone failed for {url!r}: {_clone_error(e.stderr)}") from None

    async def fetch(self, repo: "JJManagedRepositoryDescriptor", remote: str = "origin") -> None:
        await repo.jj.git_fetch(remote, timeout=settings.CLONE_TIMEOUT)

    async def push(self, repo: "JJManagedRepositoryDescriptor", workspace_path: str, branch: str, remote: str = "origin") -> None:
        try:
            await JJManager(workspace_path).git_push(remote, branch, timeout=settings.CLONE_TIMEOUT)
        except JJError as e:
            raise RuntimeError(e.stderr.strip()) from None

    async def default_branch(self, repo: "JJManagedRepositoryDescriptor") -> str:
        # jj records the remote's HEAD as the trunk() alias on clone.
        try:
            trunk = await repo.jj.config_get('revset-aliases."trunk()"')
            # Only a plain "name@remote" alias is the remote's HEAD; anything else (e.g. after
            # cloning an empty remote) is jj's built-in default revset, not a branch name.
            m = re.fullmatch(r'"?([^\s()|@"]+)"?@"?[^\s()|@"]+"?', trunk)
            if m:
                return m.group(1)
        except JJError:
            pass
        try:
            out = await repo._git("symbolic-ref", "refs/remotes/origin/HEAD")
            return out.strip().split("/")[-1]
        except RuntimeError:
            pass
        for candidate in ("main", "master"):
            if await repo.jj.exists(f"present({bookmark(candidate)})"):
                return candidate
        logger.warning("jj: could not determine default branch of %s", repo.root)
        return "main"
