"""Tech debt tracked in the project's code (e.g. TODO/FIXME comments).

The code is the single source of truth: the engine discovers items, the
context watches the owner's sandbox and re-scans the whole project (debounced)
on any change, and add/edit/remove go through the engine, which edits the code.
"""
from __future__ import annotations

from common.tracing import traced
import asyncio
import logging
import uuid

from pydantic import Field, PrivateAttr

from common import Observable
from agent.app.sandbox import Sandbox
from agent.app.sandbox_session import SandboxSession
from agent.shared.interfaces.tech_debt_engine import ITechDebtEngine
from agent.shared.types.tech_debt import TECH_DEBT_TAGS, TechDebtItem
from agent.utils.debounce import Debouncer
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

_DEBOUNCE_SECONDS = 1.0


class TechDebtContext(Observable):
    items: list[TechDebtItem] = Field(default_factory=list)
    is_scanning: bool = False
    error: str | None = None

    _engine: ITechDebtEngine = PrivateAttr()
    _session: SandboxSession = PrivateAttr()
    _watch_task: asyncio.Task | None = PrivateAttr(default=None)
    _schedule_refresh: Debouncer = PrivateAttr()  # re-scan once file events settle

    def __init__(self, engine: ITechDebtEngine, sandbox: Sandbox):
        super().__init__()
        self._engine = engine
        # Private session (not registered in sandbox.sessions), like the
        # repository monitors use, so it isn't exposed to clients.
        self._session = SandboxSession(id=str(uuid.uuid4()), engine=sandbox._engine)
        self._schedule_refresh = Debouncer(self.refresh, _DEBOUNCE_SECONDS, spawn=self.create_task)

    # ── public API ───────────────────────────────────────────────────────────

    @ui_exposed
    @traced(kind="background")
    async def refresh(self) -> None:
        """Full re-scan of the project."""
        self.is_scanning = True
        try:
            # rg returns files in nondeterministic order; sort for a stable list.
            items = sorted(await self._engine.scan(), key=lambda i: (i.file, i.line))
            # Assigning always publishes, so skip it when nothing changed.
            if items != self.items:
                self.items = items
            self.error = None
        except Exception as e:
            logger.warning("Tech debt scan failed", exc_info=True)
            self.error = str(e)
        finally:
            self.is_scanning = False

    @ui_exposed
    async def add_item(self, file: str, description: str, line: int = 0, tag: str = "TODO") -> TechDebtItem:
        """Add an item to *file* at *line* (0 = whole file)."""
        engine = self._engine
        line = int(line or 0)
        if line < 0:
            raise ValueError("line must be >= 0 (0 means the whole file)")
        tag = _normalize_tag(tag)
        item = await engine.add(file, line, tag, description)
        await self.refresh()
        return item

    @ui_exposed
    async def edit_item(
        self,
        item_id: str,
        description: str | None = None,
        file: str | None = None,
        line: int | None = None,
        tag: str | None = None,
    ) -> TechDebtItem:
        """Edit an item; changing *file* or *line* moves it."""
        engine = self._engine
        if line is not None and int(line) < 0:
            raise ValueError("line must be >= 0 (0 means the whole file)")
        self._get(item_id)
        item = await engine.edit(
            item_id,
            file=file,
            line=int(line) if line is not None else None,
            tag=_normalize_tag(tag) if tag is not None else None,
            description=description,
        )
        await self.refresh()
        return item

    @ui_exposed
    async def remove_item(self, item_id: str) -> None:
        engine = self._engine
        self._get(item_id)
        await engine.remove(item_id)
        await self.refresh()

    # ── lifecycle ────────────────────────────────────────────────────────────

    def _start(self) -> None:
        """Start monitoring the sandbox root and run the initial scan in the
        background (so opening a large repository isn't blocked on it). Tasks
        are cancelled when this entity is detached from its owner."""
        if self._watch_task is not None:
            return
        self._watch_task = self.create_task(self._file_monitoring_loop())
        self.create_task(self.refresh())

    async def _file_monitoring_loop(self) -> None:
        await self._session.watch_directories(["."], recursive=True)
        root = self._session.directories.get(".")
        if root is None:
            return
        try:
            async for _batch in root.stream_changes(fields=["watch_revision"]):
                self._schedule_refresh()
        finally:
            # The session isn't attached to the entity tree, so stop its watch explicitly.
            await self._session.watch_directories([], recursive=True)

    # ── internals ────────────────────────────────────────────────────────────

    def _get(self, item_id: str) -> TechDebtItem:
        item = next((i for i in self.items if i.id == item_id), None)
        if item is None:
            raise KeyError(f"tech debt item {item_id!r} not found")
        return item


def _normalize_tag(tag: str | None) -> str:
    tag = (tag or "TODO").upper()
    if tag not in TECH_DEBT_TAGS:
        raise ValueError(f"tag must be one of {TECH_DEBT_TAGS}")
    return tag

