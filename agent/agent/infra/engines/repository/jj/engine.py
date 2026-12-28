"""jj-driven managed repository engine: clones / opens repositories."""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time
from typing import Optional

from agent.log import git as logger
from agent.shared.interfaces.managed_repository_engine import IManagedRepositoryEngine, IRepositoryExchange

from ..empty_project import is_empty_project_url
from .cli import JJError, JJManager
from .exchange import EmptyExchange, GitExchange, display_address
from agent.infra.logging import status_log

from .repository import JJManagedRepositoryDescriptor, read_remote


class JJManagedRepositoryEngine(IManagedRepositoryEngine):
    _repos: dict[str, JJManagedRepositoryDescriptor] = {}
    # Opens in progress, per root: a second open of the same root awaits the first one.
    _opening: dict[str, asyncio.Future] = {}

    def __init__(self, exchanges: Optional[list[IRepositoryExchange]] = None) -> None:
        self.exchanges = exchanges or [GitExchange(), EmptyExchange()]

    async def open(self, root: str, url: str, ssh_key_path: Optional[str] = None,
                   create: bool = False) -> JJManagedRepositoryDescriptor:
        repo = JJManagedRepositoryEngine._repos.get(root)
        if repo is not None:
            return repo
        opening = JJManagedRepositoryEngine._opening.get(root)
        if opening is None:
            if is_empty_project_url(url) and not os.path.isdir(os.path.join(root, ".jj")):
                # Nothing to import it from: a new repository here would hide that the data is gone.
                # What is left in a damaged folder is not replaced either.
                if not create or os.path.exists(root):
                    raise FileNotFoundError("The files of this project are not on this machine. It was started "
                                            "without a remote repository, so it can't be cloned again.")
            opening = asyncio.ensure_future(self._open(root, url, ssh_key_path))
            JJManagedRepositoryEngine._opening[root] = opening
            opening.add_done_callback(lambda _: JJManagedRepositoryEngine._opening.pop(root, None))
        # Shielded: a caller cancelled meanwhile doesn't cut the import off for the others.
        return await asyncio.shield(opening)

    def read_remote(self, root: str) -> Optional[tuple[Optional[str], Optional[str]]]:
        try:
            url, key_path = read_remote(root)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            return None
        return (display_address(url) if url else None), key_path

    async def has_local_work(self, root: str) -> bool:
        if not os.path.isdir(os.path.join(root, ".jj")):
            return False
        try:
            # Changed files are a commit too (jj's working copies); the empty ones are the engine's own.
            # A release can be on the remote as a tag only, on none of its branches.
            return bool(await JJManager(root).commits("((remote_bookmarks() | remote_tags())..) ~ empty()", limit=1))
        except (JJError, OSError) as e:
            logger.warning("jj: could not look for local work in %s: %s", root, type(e).__name__)
            return False

    async def _open(self, root: str, url: str, ssh_key_path: Optional[str]) -> JJManagedRepositoryDescriptor:
        imported = not os.path.isdir(os.path.join(root, ".jj"))
        if imported:
            await self._import(url, root, ssh_key_path)
        repo = JJManagedRepositoryDescriptor(root, self._exchange(url))
        if imported and ssh_key_path:
            await repo.use_ssh_key(ssh_key_path)  # later fetches / pushes use the same key
        if not imported:
            # Repos imported before a setting was added keep jj's defaults (e.g. 1 MiB max
            # new file size): re-apply.
            await self._configure(root)
            await repo._drop_legacy_bookmarks()
        JJManagedRepositoryEngine._repos[root] = repo
        status_log.track(repo, "jj_repo")
        return repo

    async def _configure(self, root: str) -> None:
        for key, value in (
            ("ui.conflict-marker-style", "git"),
            ("snapshot.max-new-file-size", "50MiB"),
        ):
            await JJManager(root).config_set(key, value)

    def _exchange(self, url: str) -> IRepositoryExchange:
        exchange = next((ex for ex in self.exchanges if ex.accepts(url)), None)
        if exchange is None:
            raise ValueError("This address can not be cloned. Use https://host/owner/repo.git or git@host:owner/repo.git.")
        return exchange

    async def _import(self, url: str, root: str, ssh_key_path: Optional[str]) -> None:
        """Clone url into a staging folder next to root, renamed to root only once complete: a
        root holding .jj is always a whole import, an interrupted one leaves only the staging
        folder (dropped by the next try)."""
        staging = root.rstrip(os.sep) + ".importing"
        for leftover in (staging, root):  # root without .jj: left by an older interrupted import
            if os.path.exists(leftover):
                await asyncio.to_thread(shutil.rmtree, leftover, True)
        started = time.monotonic()
        try:
            await self._exchange(url).clone(url, staging, ssh_key_path)
            await self._configure(staging)
        except BaseException:
            await asyncio.to_thread(shutil.rmtree, staging, True)
            raise
        os.rename(staging, root)
        logger.info("jj: imported %s into %s in %.2fs", display_address(url), root, time.monotonic() - started)
