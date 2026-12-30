"""Clones of managed repositories that are running or finished, shared by every UI session:
a page reloaded meanwhile finds its clone (with its progress, or how it ended) here again."""
from __future__ import annotations

import asyncio
import logging
import os
import re
import signal
import uuid
from typing import Awaitable, Optional, TypeVar

from pydantic import Field, PrivateAttr

from common import Observable, ObservableRoot, mask_url_credentials
from agent.infra.engines.repository.jj.cli import clone_followers
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

T = TypeVar("T")

_CLAIMED_STAYS = 10.0  # seconds a claimed done clone stays listed, for the claims of other open pages


def _shown(text: str) -> str:
    """text without the login and the query of the URLs in it (either may hold a token)."""
    return re.sub(r"(://[^\s'\"?]*)\?[^\s'\"]*", r"\1", mask_url_credentials(text))


class CloneJob(Observable):
    id: str
    repo_url: str
    # cloning | done | failed | cancelled
    status: str = Field(default="cloning")
    # "" (starting) | receiving | resolving | checkout
    phase: str = Field(default="")
    progress: Optional[int] = Field(default=None)  # percent of the phase; None: no figure
    error: Optional[str] = Field(default=None)  # why a failed clone failed

    _pid: Optional[int] = PrivateAttr(default=None)  # the jj process (leader of its process group)
    _cancelled: bool = PrivateAttr(default=False)
    _claimed: bool = PrivateAttr(default=False)

    @ui_exposed
    def cancel(self) -> bool:
        """Stop the clone: its processes are killed, the half-made repository removed, no project
        is made. False: it is not running any more (the status says how it ended)."""
        if self.status != "cloning":
            return False
        self._cancelled = True
        return self._pid is None or self._kill()  # not started yet: killed as it starts

    @ui_exposed
    def claim(self) -> bool:
        """Take a finished clone off the list. True only for the first caller: the one that
        creates the project entry of a done clone. A done clone leaves the list a moment later:
        other open pages report it too and get False."""
        if self.status == "cloning" or self._claimed:
            return False
        self._claimed = True
        if self.status == "done":
            asyncio.get_running_loop().call_later(_CLAIMED_STAYS, clone_catalog._remove, self)
        else:
            clone_catalog._remove(self)
        return True

    def _kill(self) -> bool:
        try:
            os.killpg(self._pid, signal.SIGKILL)
            return True
        except ProcessLookupError:
            return False


class CloneCatalog(ObservableRoot):
    jobs: dict[str, CloneJob] = Field(default_factory=dict)

    async def run(self, repo_url: str, opening: Awaitable[T]) -> T:
        """Await opening (opening the managed repository of repo_url); a clone of repo_url running
        meanwhile (whoever started it) shows here as a job until claimed. The opening goes on
        when the caller is gone (page reload)."""
        for earlier in list(self.jobs.values()):
            if earlier._claimed and earlier.repo_url == repo_url:  # must not answer for this opening
                self._remove(earlier)
        job = CloneJob(id=uuid.uuid4().hex, repo_url=repo_url)
        task = asyncio.ensure_future(self._follow(job, opening))
        task.add_done_callback(lambda t: t.cancelled() or t.exception())  # nobody may await it
        return await asyncio.shield(task)

    def _remove(self, job: CloneJob) -> None:
        self.jobs = {k: v for k, v in self.jobs.items() if k != job.id}

    def _report(self, job: CloneJob, pid: int, phase: str, percent: Optional[int]) -> None:
        job._pid = pid
        if job._cancelled:
            job._kill()
            return
        if job.id not in self.jobs:  # shown once a clone runs; replaces how an earlier one ended
            self.jobs = {**{k: v for k, v in self.jobs.items() if v.repo_url != job.repo_url}, job.id: job}
        job.phase, job.progress = phase, percent

    async def _follow(self, job: CloneJob, opening: Awaitable[T]) -> T:
        if job.repo_url in clone_followers:  # a clone of this URL is followed already: open after it, as its job shows it
            return await opening
        clone_followers[job.repo_url] = lambda pid, phase, percent: self._report(job, pid, phase, percent)
        try:
            result = await opening
        except BaseException as e:
            clone_followers.pop(job.repo_url, None)
            if job._cancelled:
                job.status = "cancelled"
                raise RuntimeError(f"clone of {_shown(job.repo_url)!r} cancelled") from None
            job.status, job.error = "failed", _shown(str(e))
            raise
        clone_followers.pop(job.repo_url, None)
        job.status = "done"
        return result


clone_catalog = CloneCatalog(jobs={})
