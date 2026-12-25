"""Export and import of a member's knowledge and reminders (knowledge_file.py), for the user.

The same text is the same entry; a timed reminder is the same with the same schedule and text.
Mode "add" takes only what is missing and keeps the member's version of the rest. Mode "replace"
gives the member what the file says: entries that stay keep their id, dates and source, timers
that stay keep their next run. One-off reminders are not in a file and always stay."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import uuid
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from . import knowledge_file, storage
from .knowledge import SYSTEM, USER, KbEntry, _now, pin_tokens
from .knowledge_file import FileEntry, FileTimer, KbFile
from .reminders import Reminder
from .timers import Timer, _iso, _utcnow, check_every
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

MODES = ("add", "replace")


class KbExport(BaseModel):
    text: str                         # the file
    left_out: list[str] = Field(default_factory=list)  # what the file can't hold, one line each


class KbImportPart(BaseModel):
    """An import in numbers, for knowledge or for reminders. now, removed: of the member's; the
    others: of the file's."""
    now: int = 0                      # the member has before the import
    new: int = 0
    same: int = 0                     # already there
    different: int = 0                # already there, not the same in all fields: add keeps it, replace changes it
    removed: int = 0                  # replace: not in the file
    not_taken: list[str] = Field(default_factory=list)  # with the reason (an entry whose pin has no room is taken)


class KbImport(BaseModel):
    """What an import does (ui_kb_import_check) or did (ui_kb_import)."""
    name: str = ""                    # of the file
    state: str = ""                   # of the member's knowledge now; a replace needs the current one
    knowledge: KbImportPart = Field(default_factory=KbImportPart)
    reminders: KbImportPart = Field(default_factory=KbImportPart)
    new_entries: list[FileEntry] = Field(default_factory=list)
    new_events: dict[str, str] = Field(default_factory=dict)   # event -> text; replace: the different ones too
    new_timed: list[FileTimer] = Field(default_factory=list)
    removed_entries: list[FileEntry] = Field(default_factory=list)  # replace: what the member loses
    removed_events: dict[str, str] = Field(default_factory=dict)
    removed_timed: list[FileTimer] = Field(default_factory=list)


@dataclass
class _Plan:
    """The member's state after the import, built aside."""
    result: KbImport
    entries: list[KbEntry] = field(default_factory=list)
    history: list[Reminder] = field(default_factory=list)
    timers: list[tuple[Timer, dict]] = field(default_factory=list)  # the timer and its changes
    changed: bool = False


class KnowledgeImportOps:
    """Mixed into ProjectTeam: a member's knowledge to and from a file. UI only: no member reaches it."""

    @ui_exposed
    async def ui_kb_export(self, member_id: str) -> KbExport:
        name = self._member(member_id).name
        entries = [_file_entry(e) for e in self._kb_of(member_id)]
        events = {r.event: r.text for r in self.reminders if r.member == member_id}
        timers = [(t.label(), t.kind, _file_timer(t))
                  for t in self._timers.get(member_id, [])]
        return await asyncio.to_thread(_export, name, entries, events, timers)

    @ui_exposed
    async def ui_kb_import_check(self, member_id: str, text: str, mode: str = "add") -> KbImport:
        """What ui_kb_import would do now with this file and mode ("add" | "replace"); changes nothing."""
        file = await asyncio.to_thread(knowledge_file.read, text)
        return self._import_plan(member_id, file, mode).result

    @ui_exposed
    async def ui_kb_import(self, member_id: str, text: str, mode: str = "add", state: str = "") -> KbImport:
        """`state`: from the check the user saw; "replace" is refused when it is no longer the current one."""
        file = await asyncio.to_thread(knowledge_file.read, text)
        async with self._store_lock:
            # No await from here until the new state is in memory: nothing can change in between.
            # That is why these few small files are written without a thread.
            pm = self._member(member_id)
            plan = self._import_plan(member_id, file, mode)
            if mode == "replace" and state != plan.result.state:
                raise ValueError("The knowledge changed meanwhile. Look at the numbers again.")
            if not plan.changed:
                return plan.result
            self._import_save(member_id, plan)
        await self._import_line(pm, "You imported knowledge", mode, plan.result)
        return plan.result

    # -- the file a member was added with ----------------------------------------------------

    async def _start_knowledge(self, member_id: str) -> None:
        """Give a member that has nothing here yet the knowledge it was added with. Saved once, even
        if empty: its files in this project say that it was done. After an error the next start of
        the agent tries again."""
        try:
            if self._has_knowledge(member_id):
                return
            path = storage.member_knowledge_file(self.team_id, member_id)
            if not os.path.isfile(path):
                return
            file = await asyncio.to_thread(lambda: knowledge_file.read(storage.read_text(path)))
            async with self._store_lock:  # no await inside, as in ui_kb_import
                if self._has_knowledge(member_id):
                    return
                pm = self._member(member_id)
                plan = self._import_plan(member_id, file, "add")
                self._import_save(member_id, plan)
            await self._import_line(pm, f"{pm.name} starts with knowledge", "add", plan.result)
        except Exception as e:
            logger.warning("team: %s starts without its knowledge file", member_id, exc_info=True)
            self._log(member_id, "kb_start_error", error=str(e))

    def _has_knowledge(self, member_id: str) -> bool:
        """It has, or had, knowledge or reminders in this project."""
        return (bool(self._kb_of(member_id) or self._reminder_history.get(member_id) or self._timers.get(member_id))
                or any(os.path.exists(f(member_id)) for f in (self._kb_file, self._reminder_file, self._timer_file)))

    # -- the new state ---------------------------------------------------------------------

    async def _import_line(self, pm, what: str, mode: str, result: KbImport) -> None:
        entries, reminders = _counts(result.knowledge, mode), _counts(result.reminders, mode)
        self._log(pm.member_id, "kb_import", mode=mode, knowledge=entries, reminders=reminders)
        source = f' from "{result.name}"' if result.name else ""
        await self._add(SYSTEM, USER, f"📌 {what}{source} ({mode}): entries: {entries}; reminders: {reminders}",
                        read=True, about=[pm.member_id], kind="knowledge")

    def _import_save(self, member_id: str, plan: _Plan) -> None:
        """Files first, all or none, then memory. Blocking and without an await on purpose."""
        storage.write_json_all({
            self._kb_file(member_id): [e.model_dump() for e in plan.entries],
            self._reminder_file(member_id): {"history": [r.model_dump() for r in plan.history]},
            self._timer_file(member_id): {"timers": [t.model_copy(update=u).model_dump() for t, u in plan.timers]},
        })
        self.knowledge = [*(e for e in self.knowledge if e.member != member_id), *plan.entries]
        self._reminder_history = {**self._reminder_history, member_id: plan.history}
        for timer, changes in plan.timers:  # the same objects: one may be firing just now
            for key, value in changes.items():
                setattr(timer, key, value)
        self._timers = {**self._timers, member_id: [t for t, _ in plan.timers]}
        self._refresh_reminders()
        self._timers_view()
        self._arm_timers()

    def _import_plan(self, member_id: str, file: KbFile, mode: str) -> _Plan:
        self._member(member_id)
        if mode not in MODES:
            raise ValueError(f"unknown import mode {mode!r}")
        plan = _Plan(KbImport(name=file.name, state=self._import_state(member_id)))
        self._plan_entries(plan, member_id, file.knowledge, mode == "replace")
        self._plan_events(plan, member_id, file.events, mode == "replace")
        self._plan_timed(plan, member_id, file.timed, mode == "replace")
        parts = (plan.result.knowledge, plan.result.reminders)
        plan.changed = any(p.new or p.removed or (mode == "replace" and p.different) for p in parts)
        return plan

    def _import_state(self, member_id: str) -> str:
        """Changes with everything a replace could overwrite or remove."""
        data = [[[e.id, e.kind, e.text, e.why, e.pinned, e.tags] for e in self._kb_of(member_id)],
                [[r.event, r.version] for r in self.reminders if r.member == member_id],
                [[t.id, t.on] for t in self._timers.get(member_id, []) if t.kind in ("every", "weekly")]]
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()[:16]

    def _plan_entries(self, plan: _Plan, member_id: str, wanted: list[FileEntry], replace: bool) -> None:
        part, now = plan.result.knowledge, _now()
        mine = self._kb_of(member_id)
        part.now = len(mine)
        first = {e.text.strip(): e for e in reversed(mine)}
        texts = {w.text: w for w in reversed(wanted)}  # the first of a text counts
        changed: dict[str, KbEntry] = {}  # id -> its new version
        budget = self._setting("pinned_kb_tokens", member_id)
        # Pins that stay are not weighed again: a file the member has already changes nothing.
        unpinned = {text for text, w in texts.items() if not w.pinned} if replace else set()
        pinned = [e for e in mine if e.pinned and (not replace or e.text.strip() in texts)
                  and not (e.text.strip() in unpinned and first[e.text.strip()] is e)]
        added, seen = [], set()
        for i, w in enumerate(wanted, 1):
            if w.text in seen:
                part.not_taken.append(f"Entry {i}: twice in the file")
                continue
            seen.add(w.text)
            old = first.get(w.text)
            if w.pinned and (replace or old is None) and not (old is not None and old.pinned):
                if pin_tokens(pinned) + pin_tokens([w]) > budget:
                    part.not_taken.append(f"Entry {i}: taken without its pin, pinned entries have room for {budget} tokens")
                    w = w.model_copy(update={"pinned": False})
                else:
                    pinned.append(w)
            if old is None:
                part.new += 1
                plan.result.new_entries.append(w)
                added.append(KbEntry(id=uuid.uuid4().hex[:6], member=member_id, created_at=now, updated_at=now,
                                     **w.model_dump()))
                continue
            fields = w.model_dump(exclude={"text"})
            if old.model_dump(include=set(fields)) == fields:
                part.same += 1
            else:
                part.different += 1
                if replace:
                    changed[old.id] = old.model_copy(update={**fields, "updated_at": now})
        kept = [e for e in mine if not replace or e.text.strip() in texts]
        staying = {e.id for e in kept}
        plan.result.removed_entries = [_file_entry(e) for e in mine if e.id not in staying]
        part.removed = len(plan.result.removed_entries)
        plan.entries = [*(changed.get(e.id, e) for e in kept), *added]

    def _plan_events(self, plan: _Plan, member_id: str, wanted: dict[str, str], replace: bool) -> None:
        part, now = plan.result.reminders, _now()
        limit = self._setting("reminder_note_chars", member_id)
        mine = {r.event: r.text for r in self.reminders if r.member == member_id}
        part.now += len(mine)
        write: dict[str, str] = {}
        for event, text in wanted.items():
            old = mine.get(event, "")
            if text == old:
                part.same += 1
            elif len(text) > limit:
                part.not_taken.append(f"Reminder {event}: {len(text)} characters, the limit is {limit}")
            elif not old:
                part.new += 1
                write[event] = text
            else:
                part.different += 1
                if replace:
                    write[event] = text
        plan.result.new_events = dict(write)
        gone = {event: text for event, text in mine.items() if event not in wanted} if replace else {}
        plan.result.removed_events = gone
        part.removed += len(gone)
        plan.history = list(self._reminder_history.get(member_id, []))
        for event, text in [*write.items(), *((event, "") for event in gone)]:
            current = self._reminder_current(member_id, event)
            plan.history.append(Reminder(member=member_id, event=event, text=text, updated_by=USER, updated_at=now,
                                         version=(current.version if current else 0) + 1))

    def _plan_timed(self, plan: _Plan, member_id: str, wanted: list[FileTimer], replace: bool) -> None:
        part, now = plan.result.reminders, _utcnow()
        limit = self._setting("reminder_note_chars", member_id)
        most = self._setting("timers_per_member", member_id)
        mine = self._timers.get(member_id, [])
        part.now += len(mine)
        same = {_key(t.spec, t.text): t for t in reversed(mine) if t.kind in ("every", "weekly")}
        keys = {_key(w.every, w.text) for w in wanted}
        kept = [t for t in mine if not replace or t.kind not in ("every", "weekly") or _key(t.spec, t.text) in keys]
        staying = {t.id for t in kept}
        plan.result.removed_timed = [_file_timer(t) for t in mine if t.id not in staying]
        part.removed += len(plan.result.removed_timed)
        changes: dict[str, dict] = {}  # id -> what changes
        added, seen = [], set()
        for i, w in enumerate(wanted, 1):
            key = _key(w.every, w.text)
            old = same.get(key)
            if key in seen:
                part.not_taken.append(f"Timed reminder {i}: twice in the file")
            elif old is not None and old.on == w.enabled:
                part.same += 1
            elif old is not None:
                part.different += 1
                if replace:
                    changes[old.id] = {"on": w.enabled, "next_at": _iso(self._timer_next(old, now)) if w.enabled else ""}
            elif len(w.text) > limit:
                part.not_taken.append(f"Timed reminder {i}: {len(w.text)} characters, the limit is {limit}")
            elif len(kept) + len(added) >= most:
                part.not_taken.append(f"Timed reminder {i}: no room, {most} timed reminders are the limit")
            else:
                part.new += 1
                plan.result.new_timed.append(w)
                t = Timer(id=uuid.uuid4().hex[:6], member=member_id, kind=check_every(w.every), spec=w.every, text=w.text,
                          on=w.enabled, created_at=_iso(now), created_by=USER)
                t.next_at = _iso(self._timer_next(t, now)) if t.on else ""
                added.append(t)
            seen.add(key)
        plan.timers = [*((t, changes.get(t.id, {})) for t in kept), *((t, {}) for t in added)]


def _file_entry(e: KbEntry) -> FileEntry:
    return FileEntry(kind=e.kind, text=e.text.strip(), why=e.why.strip(), pinned=e.pinned, tags=list(e.tags))


def _file_timer(t: Timer) -> FileTimer:
    return FileTimer(every=t.spec, text=t.text, enabled=t.on)


def _key(every: str, text: str) -> tuple[str, str]:
    return " ".join(every.split()), text.strip()


def _counts(part: KbImportPart, mode: str) -> str:
    """'12 new, 3 already there, 1 kept as it was': the numbers that aren't 0."""
    names = ((part.new, "new"), (part.same, "already there"), (part.removed, "removed"),
             (part.different, "changed" if mode == "replace" else "different, kept as they were"),
             (len(part.not_taken), "not taken as in the file"))
    return ", ".join(f"{n} {what}" for n, what in names if n) or "none"


def _export(name: str, entries: list[FileEntry], events: dict[str, str], timers: list[tuple[str, str, FileTimer]]) -> KbExport:
    """Blocking. Each part is read back: one that doesn't come back the same is left out."""
    file, left_out = KbFile(name=name), []

    def fits(part: KbFile) -> bool:
        try:
            return knowledge_file.read(knowledge_file.write(part)) == part
        except ValueError:
            return False

    for e in entries:
        if any(e.text == x.text for x in file.knowledge):
            left_out.append(f"Entry there twice: {e.text[:80]}")
        elif fits(KbFile(knowledge=[e])):
            file.knowledge.append(e)
        else:
            left_out.append(f"Entry: {e.text[:80]}")
    for event, text in events.items():
        if fits(KbFile(events={event: text})):
            file.events[event] = text
        else:
            left_out.append(f"Reminder {event}: {text[:80]}")
    for label, kind, t in timers:
        if kind in ("in", "at"):
            left_out.append(f"One-off reminder ({label}): {t.text[:80]}")
        elif any(_key(t.every, t.text) == _key(x.every, x.text) for x in file.timed):
            left_out.append(f"Reminder there twice ({label}): {t.text[:80]}")
        elif fits(KbFile(timed=[t])):
            file.timed.append(t)
        else:
            left_out.append(f"Reminder ({label}): {t.text[:80]}")
    if not (file.knowledge or file.events or file.timed):
        raise ValueError("There is nothing to export.")
    text = knowledge_file.write(file)
    if len(text.encode("utf-8", "replace")) > knowledge_file.MAX_BYTES:
        raise ValueError("The knowledge is too large for a file (more than 1 MB).")
    return KbExport(text=text, left_out=left_out)
