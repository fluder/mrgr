"""Per-event reminders of a team member: one short note per
(member, event), shown with that event (task events, reviews, messages in a delivery; mrgr
commands after their output; the idle alert about a member holding your tasks). idle.reflection
is the exception: its text replaces the instructions of the idle reflection prompt. The member
keeps it compact itself.

Every write gets the next version of its (member, event); all versions are kept (history,
deletions included as empty text). A write is refused unless the writer has read the current
version: the user's UI passes the version it edited; a member must have seen it in its current
agent session (`mrgr reminder show`, or shown with an event), so a note changed meanwhile by
the user or another session is never overwritten blindly."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel

from . import storage
from .tasks import QUIET_EVENTS, TASK_EVENTS as _TASK_EVENT_KINDS
from agent.shared.exposure import ui_exposed

USER = "user"
# The task events (all kinds but the quiet ones) and a doer's submits to its talker.
TASK_EVENTS = (*(e for e in _TASK_EVENT_KINDS if e not in QUIET_EVENTS), "submitted", "blocked")
COMMANDS = ("task.deliver", "task.transfer", "worktree.commit")
# Starting texts: shown until the member or the user writes the note (an empty write
# switches it off). Ordinary text: the user or the talker rewrites it in words.
DEFAULTS = {
    "task.submitted": "Read the result against what you asked. If something went wrong or surprised you, "
                      "ask the same doer (an item on the same task, while its session is warm) what would have "
                      "prevented it, and save the lesson to your KB (merge into an existing entry if one fits). "
                      "Then report / transfer / deliver as agreed.",
}
EVENTS: tuple[str, ...] = (*(f"task.{e}" for e in TASK_EVENTS), "review", "message.user", "message.member",
                           *(f"cmd.{c}" for c in COMMANDS), "idle.alert", "idle.reflection")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Reminder(BaseModel):
    member: str
    event: str
    text: str = ""                    # "" in history = deleted
    version: int = 0
    updated_by: str = ""              # "user" or a member id
    updated_at: str = ""


class ReminderChange(BaseModel):
    """What a reminder line in the chat is about, kept with its message."""
    action: str                       # added | updated | removed | turned on | turned off
    by: str                           # the member id (the user's own edits get no line)
    type: str                         # "event" (a note per event) | "timed" (timers.py)
    text: str = ""                    # removed: the last text
    event: str = ""                   # event notes
    version: int = 0
    id: str = ""                      # timed reminders
    schedule: str = ""                # "in 2h", "every mon-fri 10:00"
    on: bool = True
    next_at: str = ""                 # UTC ISO; "" while off


def check_event(event: str) -> str:
    event = (event or "").strip()
    if event not in EVENTS:
        raise ValueError(f"unknown event {event!r}; events: {', '.join(EVENTS)}")
    return event


def item_event(kind: str, event: Optional[str], sender: str, is_human: bool) -> str:
    """The reminder event of an inbox item ("" if none)."""
    if kind == "task_event":
        return f"task.{event}" if event in TASK_EVENTS else ""
    if kind == "review":
        return "review"
    if kind == "message":
        if is_human:
            return "message.user"
        if sender != "mrgr":
            return "message.member"
    return ""


class ReminderOps:
    """Mixed into ProjectTeam: reminder storage, the read-before-write guard, commands, UI."""

    @ui_exposed
    def reminder_text(self, member_id: str, event: str) -> str:
        r = self._reminder_current(member_id, event)
        return r.text if r is not None else DEFAULTS.get(event, "")

    # -- members (CLI facade) -------------------------------------------------------------

    @ui_exposed
    def reminder_list(self, member_id: str) -> list[dict]:
        return [{"event": r.event, "version": r.version, "chars": len(r.text), "updated_by": r.updated_by,
                 "updated_at": r.updated_at} for r in self.reminders if r.member == member_id]

    @ui_exposed
    def reminder_show(self, member_id: str, event: str, session_id: Optional[str] = None) -> dict:
        event = check_event(event)
        r = self._reminder_current(member_id, event)
        self._mark_read(member_id, event, session_id)
        return {"event": event, "text": r.text if r else DEFAULTS.get(event, ""), "version": self._visible(r),
                "updated_by": r.updated_by if r else "", "updated_at": r.updated_at if r else ""}

    @ui_exposed
    async def reminder_set(self, member_id: str, event: str, text: str, session_id: Optional[str] = None) -> str:
        event = check_event(event)
        reads = self._reads(member_id, session_id)
        before = self._reminder_current(member_id, event)
        old = before.text if before else DEFAULTS.get(event, "")
        r = await self._reminder_write(member_id, event, text, reads.get(event), member_id)
        self._mark_read(member_id, event, session_id)
        after = self._reminder_current(member_id, event)
        if after is not before and after.text != old:  # written, and not the same text again
            action = "removed" if not after.text else "updated" if old else "added"
            await self._reminder_confirm(member_id, ReminderChange(
                action=action, by=member_id, type="event", event=event, version=after.version,
                text=after.text or old))
        if r is None:
            return f"deleted the reminder of {event}"
        return f"saved the reminder of {event} (version {r.version}, {len(r.text)}/{self._setting("reminder_note_chars", member_id)} characters)"

    @ui_exposed
    def reminder_for_command(self, member_id: str, command: str, session_id: Optional[str] = None) -> str:
        """Printed after a successful `mrgr <command>`; counts as read."""
        return self._reminder_line(member_id, f"cmd.{command}", session_id)

    def reminder_for_own_event(self, member_id: str, event: str, session_id: Optional[str] = None) -> str:
        """The member's own task event, shown in the output of the command that caused it (no
        inbox item, no wake): its task.<event> note, "" when none is set."""
        return self._reminder_line(member_id, f"task.{event}", session_id)

    def _reminder_line(self, member_id: str, event: str, session_id: Optional[str] = None) -> str:
        if event not in EVENTS:
            return ""
        text = self.reminder_text(member_id, event)
        if text:
            self._mark_read(member_id, event, session_id)
            return f"Reminder ({event}): {text}"
        return ""

    async def _reminder_confirm(self, member_id: str, change: ReminderChange) -> None:
        """A line in the user's chat with the member: it changed one of its reminders."""
        from .project_team import SYSTEM
        pm = self._member(member_id)
        await self._add(SYSTEM, USER, f"⏰ {pm.name} {change.action} reminder ({change.event or change.schedule}): "
                        f"{change.text}", read=True, about=[member_id], kind="reminder", reminder=change)

    # -- UI (the user) --------------------------------------------------------------------

    @ui_exposed
    async def ui_reminder_events(self) -> list[str]:
        return list(EVENTS)

    @ui_exposed
    async def ui_reminder_set(self, member_id: str, event: str, text: str, version: int) -> Optional[Reminder]:
        return await self._reminder_write(member_id, event, text, int(version or 0), USER)

    @ui_exposed
    async def ui_reminder_delete(self, member_id: str, event: str, version: int) -> None:
        await self._reminder_write(member_id, event, "", int(version or 0), USER)

    @ui_exposed
    async def ui_reminder_history(self, member_id: str, event: str) -> list[dict]:
        event = check_event(event)
        return [{"version": r.version, "text": r.text, "updated_by": r.updated_by, "updated_at": r.updated_at}
                for r in reversed(self._reminder_history.get(member_id, [])) if r.event == event]

    @ui_exposed
    async def ui_reminder_restore(self, member_id: str, event: str, version: int, current: int) -> Optional[Reminder]:
        event = check_event(event)
        old = next((r for r in self._reminder_history.get(member_id, [])
                    if r.event == event and r.version == int(version)), None)
        if old is None:
            raise ValueError(f"{event} has no version {version}")
        return await self._reminder_write(member_id, event, old.text, int(current or 0), USER)

    # -- storage -------------------------------------------------------------------------

    def _reminder_file(self, member_id: str) -> str:
        return os.path.join(self._root, "reminders", f"{storage.safe_id(member_id)}.json")

    def _reminder_current(self, member_id: str, event: str) -> Optional[Reminder]:
        """The latest version of the note (text "" when deleted), None if it never existed."""
        return next((r for r in reversed(self._reminder_history.get(member_id, [])) if r.event == event), None)

    async def _reminder_write(self, member_id: str, event: str, text: str, seen: Optional[int], by: str) -> Optional[Reminder]:
        self._member(member_id)
        event = check_event(event)
        text = (text or "").strip()
        limit = self._setting("reminder_note_chars", member_id)
        if len(text) > limit:
            raise ValueError(f"the note has {len(text)} characters, the limit is {limit}: compact it "
                             "(drop lines that never helped, merge similar ones, point to the KB)")
        current = self._reminder_current(member_id, event)
        refusal = self._stale(event, current, seen)
        if refusal:
            raise ValueError(refusal)
        if not text and (current is None or not current.text) and not (current is None and event in DEFAULTS):
            return None  # nothing to delete (switching a default off is a write)
        r = Reminder(member=member_id, event=event, text=text, version=(current.version if current else 0) + 1,
                     updated_by=by, updated_at=_now())
        self._reminder_history = {**self._reminder_history,
                                  member_id: [*self._reminder_history.get(member_id, []), r]}
        await self._save_reminders(member_id)
        self._refresh_reminders()
        self._log(member_id, "reminder_set", reminder=event, version=r.version, chars=len(text), by=by)
        return r if text else None

    async def _load_reminders(self) -> None:
        folder = os.path.join(self._root, "reminders")
        names = await asyncio.to_thread(lambda: sorted(os.listdir(folder)) if os.path.isdir(folder) else [])
        history: dict[str, list[Reminder]] = {}
        for name in names:
            if not name.endswith(".json"):
                continue
            data = await asyncio.to_thread(storage.read_json, os.path.join(folder, name), {})
            for r in (data.get("history") or []) if isinstance(data, dict) else []:
                try:
                    r = Reminder(**r)
                except Exception:
                    continue
                if r.event == "cmd.worktree.merge":  # the command's old name
                    r = r.model_copy(update={"event": "cmd.worktree.commit"})
                history.setdefault(r.member, []).append(r)
        self._reminder_history = history
        self._refresh_reminders()

    def _refresh_reminders(self) -> None:
        current = []
        for member_id in sorted(self._reminder_history):
            for event in EVENTS:
                r = self._reminder_current(member_id, event)
                if r is not None and r.text:
                    current.append(r)
        self.reminders = current

    async def _save_reminders(self, member_id: str) -> None:
        async with self._store_lock:
            data = {"history": [r.model_dump() for r in self._reminder_history.get(member_id, [])]}
            await asyncio.to_thread(storage.write_json, self._reminder_file(member_id), data)

    # -- the guard: what the member's current agent session has read ----------------------

    def _reads(self, member_id: str, session_id: Optional[str] = None) -> dict:
        """event -> version the member's current context has seen. A new session or a restarted
        agent process (new generation) has seen nothing."""
        pm = self._member(member_id)
        sid = session_id or pm.session_id or ""
        session = self._session(sid)
        key = (sid, session._engine_generation if session is not None else -1)
        rt = self._rt(member_id)
        if rt.reminder_ctx != key:
            rt.reminder_ctx, rt.reminder_reads = key, {}
        return rt.reminder_reads

    def _mark_read(self, member_id: str, event: str, session_id: Optional[str] = None) -> None:
        r = self._reminder_current(member_id, event)
        self._reads(member_id, session_id)[event] = self._visible(r)

    @staticmethod
    def _visible(current: Optional[Reminder]) -> int:
        """The version a reader sees: 0 when there is no note (never set, or deleted)."""
        return current.version if current is not None and current.text else 0

    def _stale(self, event: str, current: Optional[Reminder], seen: Optional[int]) -> Optional[str]:
        version = self._visible(current)
        if (seen or 0) == version:
            return None
        text = current.text if current is not None else ""
        return (f"{event} changed meanwhile (now version {version}): read it and merge your change.\n"
                f"Current text:\n{text or '(deleted)'}")

    def _item_reminders(self, member_id: str, events: list[str]) -> list[str]:
        """One note per event for a batch of items (`events` aligned with the items): the note
        goes with the first item of its event, "" elsewhere. Shown notes count as read."""
        out, seen = [], set()
        for event in events:
            text = ""
            if event and event not in seen:
                seen.add(event)
                text = self.reminder_text(member_id, event)
                if text:
                    self._mark_read(member_id, event)
            out.append(text)
        return out
