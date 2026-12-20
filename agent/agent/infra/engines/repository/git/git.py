"""GitRepositoryEngine — opens GitRepositoryDescriptor handles from filesystem paths."""
from __future__ import annotations

import asyncio
import os
import time

import agent.settings as settings
from agent.shared.interfaces.repository_engine import IRepositoryEngine

from agent.log import git as logger
from .descriptor import GitRepositoryDescriptor


class GitRepositoryEngine(IRepositoryEngine):
    _locks: dict[str, asyncio.Lock] = {}

    def lock(self, path: str) -> asyncio.Lock:
        if path not in GitRepositoryEngine._locks:
            GitRepositoryEngine._locks[path] = asyncio.Lock()
        return GitRepositoryEngine._locks[path]

    async def open(self, path: str) -> GitRepositoryDescriptor:
        desc = GitRepositoryDescriptor(path=path)
        return desc

    def is_provisioned(self, path: str) -> bool:
        return os.path.exists(os.path.join(path, ".git"))

    async def clone(self, url: str, dest_path: str) -> GitRepositoryDescriptor:
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        started = time.monotonic()
        logger.info("git_repository_engine: cloning %s -> %s", url, dest_path)
        proc = await asyncio.create_subprocess_exec(
            "git", "clone", url, dest_path,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            _, err = await asyncio.wait_for(proc.communicate(), timeout=settings.CLONE_TIMEOUT)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError(f"git clone {url!r} timed out after {settings.CLONE_TIMEOUT}s") from None
        logger.info("git_repository_engine: clone finished in %.2fs (returncode=%s)", time.monotonic() - started, proc.returncode)
        if proc.returncode != 0:
            raise RuntimeError(f"git clone failed for {url!r}: {err.decode(errors='replace').strip()}")
        return GitRepositoryDescriptor(path=dest_path)
