from __future__ import annotations

from typing import Optional

from pydantic import Field, PrivateAttr

from agent.shared.interfaces.repository_engine import IRepositoryDescriptor, IRepositoryEngine
from agent.shared.interfaces.repository_workspace import IRepositoryWorkspace
from agent.shared.types.repository import ChangeEntry, ChangeMarker, FileConflicts, RepositoryChange, RepositoryDiff
from agent.log import git as logger

from common import Observable
from ...sandbox import Sandbox
from asyncio import sleep
from agent.infra.engines.code_search import get_code_search_engine
from agent.infra.engines.tech_debt import get_tech_debt_engine
from ...code_search.code_search_context import CodeSearchContext
from ...tech_debt.tech_debt_context import TechDebtContext
from agent.shared.exposure import ui_exposed, cli_exposed


class PhysicalRepositoryWorkspace(Observable, IRepositoryWorkspace):
    name: str
    changes: list[RepositoryChange] = Field(default_factory=list)
    conflicts: list[FileConflicts] = Field(default_factory=list)
    pending_merge: bool = False
    pending_stash_merge: bool = False
    # Re-applying the pre-pull stash conflicted (2nd phase): ours = committed, theirs = stash.
    stash_conflict: bool = False
    can_commit: bool = False
    ahead: int = 0
    behind: int = 0
    tech_debt: TechDebtContext
    code_search: CodeSearchContext

    _sandbox: Sandbox = PrivateAttr()
    _descriptor: IRepositoryDescriptor = PrivateAttr()
    _engine: IRepositoryEngine = PrivateAttr()

    def __init__(
        self,
        branch: str,
        descriptor: IRepositoryDescriptor,
        engine: IRepositoryEngine,
        sandbox: Sandbox,
    ) -> None:
        super().__init__(name=branch, tech_debt=TechDebtContext(get_tech_debt_engine(descriptor.path), sandbox),
                         code_search=CodeSearchContext(get_code_search_engine(descriptor.path)))
        self._sandbox = sandbox
        self._descriptor = descriptor
        self._engine = engine
        self.tech_debt._start()
        logger.debug("physical_repo workspace created name=%s path=%s", branch, descriptor.path)

    @ui_exposed
    @cli_exposed
    def get_sandbox(self) -> Sandbox:
        return self._sandbox

    _BACKUP_STASH_NAME = "mrgr/pre-pull"
    _MERGE_STASH_NAME = "mrgr/pre-pull-merge"

    @ui_exposed
    async def abort_merge(self) -> None:
        logger.debug("physical_repo abort_merge name=%s", self.name)
        async with self._engine.lock(self._descriptor.path):
            if await self._descriptor.has_pending_merge():
                await self._descriptor.merge_abort()
            elif await self._descriptor.list_conflict_files():
                # Stash re-apply conflict after a pull: undo the merge and restore
                # the pre-pull local changes from the stash.
                await self._descriptor.reset_to("ORIG_HEAD")
                await self._descriptor.apply_stash(self._BACKUP_STASH_NAME)
                await self._descriptor.remove_stash(self._BACKUP_STASH_NAME)
            await self._do_refresh()

    @ui_exposed
    async def refresh(self) -> None:
        """Public refresh — acquires the lock so it won't race with stage/unstage/etc."""
        async with self._engine.lock(self._descriptor.path):
            await self._do_refresh()

    @ui_exposed
    async def stage(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]:
        logger.debug("physical_repo stage name=%s paths=%s", self.name, paths)
        async with self._engine.lock(self._descriptor.path):
            await self._descriptor.stage(paths)
            await self._do_refresh()
            return self.changes

    @ui_exposed
    async def unstage(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]:
        logger.debug("physical_repo unstage name=%s paths=%s", self.name, paths)
        async with self._engine.lock(self._descriptor.path):
            await self._descriptor.unstage(paths)
            await self._do_refresh()
            return self.changes

    @ui_exposed
    async def revert(self, paths: Optional[list[str]] = None) -> list[RepositoryChange]:
        logger.debug("physical_repo revert name=%s paths=%s", self.name, paths)
        async with self._engine.lock(self._descriptor.path):
            await self._descriptor.revert(paths)
            await self._do_refresh()
            return self.changes

    @ui_exposed
    async def reset(self) -> list[RepositoryChange]:
        logger.debug("physical_repo reset name=%s", self.name)
        async with self._engine.lock(self._descriptor.path):
            await self._descriptor.reset()
            await self._do_refresh()
            return self.changes

    @ui_exposed
    async def commit(self, message: str) -> list[RepositoryChange]:
        logger.debug("physical_repo commit name=%s message=%r", self.name, message)
        async with self._engine.lock(self._descriptor.path):
            resolved = [c.path for c in self.changes if any(e.marker == ChangeMarker.RESOLVED for e in c.entries)]
            if resolved:
                await self._descriptor.stage(resolved)
            await self._descriptor.commit(message)
            await self._do_refresh()
            return self.changes

    @ui_exposed
    async def diff(self, path: str, a: str = "HEAD", staged: bool = False) -> RepositoryDiff:
        return await self._descriptor.diff_file(path, a=a, staged=staged)

    @ui_exposed
    async def push(self, remote: str = "origin") -> None:
        logger.debug("physical_repo push name=%s remote=%s", self.name, remote)
        async with self._engine.lock(self._descriptor.path):
            try:
                await self._descriptor.push(remote)
            finally:
                await self._do_refresh()

    @ui_exposed
    async def pull(self, remote: str = "origin", allow_merge: bool = False) -> None:
        logger.debug("physical_repo pull name=%s remote=%s allow_merge=%s", self.name, remote, allow_merge)
        async with self._engine.lock(self._descriptor.path):
            try:
                if not allow_merge:
                    await self._descriptor.pull(remote, allow_merge=False)
                    return
                # Merge pull: snapshot initial changes into _BACKUP_STASH_NAME without
                # clearing the WC, then stash into _MERGE_STASH_NAME to clean the
                # tree for the merge. _do_refresh uses _BACKUP_STASH_NAME as the
                # merging-state marker and re-applies _MERGE_STASH_NAME after.
                await self._descriptor.save_stash(self._BACKUP_STASH_NAME, keep=True)
                await self._descriptor.save_stash(self._MERGE_STASH_NAME)
                await self._descriptor.pull(remote, allow_merge=True)
            finally:
                await self._do_refresh()

    async def _do_refresh(self) -> None:
        """Refresh changes without acquiring the lock. Must be called while lock is held."""
        if (
            not await self._descriptor.has_pending_merge()
            and await self._descriptor.has_stash(self._BACKUP_STASH_NAME)
            and await self._descriptor.has_stash(self._MERGE_STASH_NAME)
        ):
            await self._descriptor.apply_stash(self._MERGE_STASH_NAME)
            await self._descriptor.remove_stash(self._MERGE_STASH_NAME)
            if not await self._descriptor.list_conflict_files():
                await self._descriptor.remove_stash(self._BACKUP_STASH_NAME)
        raw_changes = await self._descriptor.get_changes()
        conflict_paths = [c.path for c in raw_changes if any(e.marker == ChangeMarker.CONFLICTED for e in c.entries)]
        self.conflicts = [FileConflicts(path=p, regions=await self._descriptor.list_conflict_regions(p)) for p in conflict_paths]
        resolved_paths = {c.path for c in self.conflicts if not c.regions}
        for change in raw_changes:
            if change.path in resolved_paths:
                change.entries = [
                    ChangeEntry(marker=ChangeMarker.RESOLVED, type=e.type) if e.marker == ChangeMarker.CONFLICTED else e
                    for e in change.entries
                ]
        if (
            not await self._descriptor.has_pending_merge()
            and await self._descriptor.has_stash(self._BACKUP_STASH_NAME)
            and not await self._descriptor.has_stash(self._MERGE_STASH_NAME)
            and len(conflict_paths) == len(resolved_paths)
        ):
            await self._descriptor.remove_stash(self._BACKUP_STASH_NAME)
            await self._descriptor.stage(resolved_paths)
            await self._do_refresh()
            return
        self.changes = raw_changes
        has_pending_merge = await self._descriptor.has_pending_merge()
        has_backup_stash = await self._descriptor.has_stash(self._BACKUP_STASH_NAME)
        self.pending_merge = has_pending_merge or has_backup_stash or bool(await self._descriptor.list_conflict_files())
        self.pending_stash_merge = has_pending_merge and has_backup_stash
        self.stash_conflict = not has_pending_merge and has_backup_stash
        has_staged = any(e.marker == ChangeMarker.STAGED for c in self.changes for e in c.entries)
        self.can_commit = ((not self.pending_merge and has_staged) or (self.pending_merge and not any(c.regions for c in self.conflicts)))
        self.ahead, self.behind = await self._descriptor.ahead_behind()
        logger.debug("physical_repo refresh done name=%s count=%d pending_merge=%s", self.name, len(self.changes), self.pending_merge)
