"""Agent → backend notifications.

The agent emits every category; the backend applies the user's preferences. Events go to a
persistent outbox first (survives backend outages and agent restarts) and are sent as `notify`
requests on the agent's own connection (no browser session), removed once the backend acks."""
import asyncio
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any, Optional

import agent.settings as settings
from api_interface.schemas.notifications import NotifySchema

logger = logging.getLogger(__name__)

__all__ = ["NotificationCategory", "NotificationOutbox", "outbox"]

_MAX_ITEMS = 100
_MAX_AGE = timedelta(hours=24)
_RETRY_SECONDS = 5.0
_BODY_LIMIT = 200

_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)(\s+#+)?\s*$")
_LIST_ITEM = re.compile(r"^(\s*)[-*+]\s+")
_INLINE_CODE = re.compile(r"(`+)(.+?)\1")
_INLINE = [
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),                  # image -> alt text
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),                   # link -> its text
    (re.compile(r"\*\*([^\s*](?:[^*]*?[^\s*])?)\*\*"), r"\1"),         # **bold**
    (re.compile(r"(?<!\w)__(\S(?:.*?\S)?)__(?!\w)"), r"\1"),         # __bold__
    (re.compile(r"~~(\S(?:.*?\S)?)~~"), r"\1"),                       # ~~strike~~
    (re.compile(r"\*(\S(?:[^*]*?\S)?)\*"), r"\1"),                    # *italic*
    (re.compile(r"(?<!\w)_(\S(?:[^_]*?\S)?)_(?!\w)"), r"\1"),        # _italic_, not snake_case
]


class NotificationCategory(StrEnum):
    TURN_ENDED = "turn_ended"
    TURN_FAILED = "turn_failed"
    HANDIN_READY = "handin_ready"


class NotificationOutbox:
    def __init__(self, path: str):
        self._path = path
        self._items: list[dict] = self._load()
        self._conn = None
        self._wake = asyncio.Event()

    @property
    def pending(self) -> list[dict]:
        return list(self._items)

    def emit(
        self,
        category: str,
        title: str,
        body: str = "",
        *,
        project_path: Optional[str] = None,
        managed_repo_url: Optional[str] = None,
        agent_session_id: Optional[str] = None,
        data: Optional[dict[str, Any]] = None,
    ) -> dict:
        item = NotifySchema(
            id=str(uuid.uuid4()),
            category=str(category),
            title=plain_text(title),
            body=plain_text(body, _BODY_LIMIT),
            project_path=project_path,
            managed_repo_url=managed_repo_url,
            agent_session_id=agent_session_id,
            data=data or {},
            created_at=datetime.now(timezone.utc),
        ).model_dump(mode="json", exclude={"type"})
        self._items.append(item)
        self._trim()
        self._save()
        self._wake.set()
        logger.info("notification queued: %s %r (session=%s)", category, title, agent_session_id)
        return item

    async def run(self, conn) -> None:
        """Sends pending items in order on `conn` whenever it is connected; runs forever."""
        while True:
            self._wake.clear()
            if self._items and getattr(conn, "_transport", None) is not None:
                await self._flush(conn)
            timeout = _RETRY_SECONDS if self._items else None
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                pass

    def _load(self) -> list[dict]:
        try:
            with open(self._path) as f:
                items = json.load(f)
            return items if isinstance(items, list) else []
        except FileNotFoundError:
            return []
        except Exception:
            logger.warning("notification outbox %s unreadable, starting empty", self._path, exc_info=True)
            return []

    def _save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            tmp = self._path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self._items, f)
            os.replace(tmp, self._path)
        except Exception:
            logger.warning("notification outbox not saved", exc_info=True)

    def _trim(self) -> None:
        cutoff = datetime.now(timezone.utc) - _MAX_AGE
        self._items = [i for i in self._items if _parse(i.get("created_at")) >= cutoff][-_MAX_ITEMS:]

    async def _flush(self, conn) -> None:
        for item in list(self._items):
            try:
                # JSON mode: the RPC layer json-dumps a plain model_dump(), which can't hold datetimes.
                await conn.request(NotifySchema.model_validate(item).model_dump(mode="json"), timeout=10.0)
            except Exception as e:
                logger.info("notification %s not delivered yet: %s", item["id"], e)
                return
            self._items = [i for i in self._items if i["id"] != item["id"]]
            self._save()


def plain_text(text: str, limit: int = 0) -> str:
    """Markdown -> plain text for OS notifications (they show markup as typed): markers go, their
    text stays; list items become "- ", blank-line runs collapse. Cut to `limit` chars after."""
    lines: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            heading = _HEADING.match(line)
            line = heading.group(1) if heading else _LIST_ITEM.sub(r"\1- ", line)
            line = _inline_plain(line)
        line = " ".join(line.split())
        if line or (lines and lines[-1]):
            lines.append(line)
    text = "\n".join(lines).strip()
    return (text[:limit].rstrip() + "…") if limit and len(text) > limit else text


def _inline_plain(line: str) -> str:
    """Inline markup off; code spans keep their content untouched."""
    parts = []
    pos = 0
    for m in _INLINE_CODE.finditer(line):
        parts.append(_strip_inline(line[pos:m.start()]))
        parts.append(m.group(2).strip())
        pos = m.end()
    parts.append(_strip_inline(line[pos:]))
    return "".join(parts)


def _strip_inline(text: str) -> str:
    for _ in range(3):  # nested markers (**a *b* c**, ***both***) come off from the inside out
        before = text
        for pattern, repl in _INLINE:
            text = pattern.sub(repl, text)
        if text == before:
            break
    return text


def _parse(value: Optional[str]) -> datetime:
    try:
        dt = datetime.fromisoformat(value)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return datetime.now(timezone.utc)


outbox = NotificationOutbox(os.path.join(settings.LOCAL_STORAGE_FOLDER, "_global", "notifications", "outbox.json"))
