"""Personal knowledge of a team member in a project: what
the member learned and agreed with the user, kept across sessions. One space for now,
`personal-here` (one member, one project); entries carry `space` so the other spaces
(personal, team, shared) can be added later without migrating."""
from __future__ import annotations

import asyncio
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from pydantic import BaseModel, Field

from . import storage
from agent.shared.exposure import ui_exposed

USER = "user"
SYSTEM = "mrgr"
KINDS = ("rule", "preference", "fact", "experience")
# Headings of the seed's "Your knowledge" sections, in KINDS order.
KIND_HEADINGS = {"rule": "Rules", "preference": "Preferences", "fact": "Facts", "experience": "Lessons"}
# Tags: send rules shown when a member sends to the user / a Telegram person, or to a teammate.
TAGS = ("send.user", "send.member")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class KbEntry(BaseModel):
    id: str
    member: str                       # member id whose knowledge it is
    space: str = "personal-here"
    kind: str = "fact"                # rule | preference | fact | experience
    text: str = ""
    why: str = ""
    source: str = ""                  # "user", a member id, or "" (the member's own work)
    source_message: Optional[str] = None  # the user's message it came from
    created_at: str = ""
    updated_at: str = ""
    pinned: bool = False              # goes into every doer seed of the member
    tags: list[str] = Field(default_factory=list)  # TAGS: send rules shown with a held message


class KbChange(BaseModel):
    """What a knowledge line in the chat is about, kept with its message."""
    action: str                       # added | updated | removed | pinned | unpinned
    by: str                           # "user" or a member id: who made this change
    entry: KbEntry                    # as it was then (a removed entry: its last state)


def _tags(tags: list[str]) -> list[str]:
    out = [t.strip().lower() for t in tags if t and t.strip()]
    bad = [t for t in out if t not in TAGS]
    if bad:
        raise ValueError(f"unknown tag {bad[0]!r}; tags: {', '.join(TAGS)}")
    return list(dict.fromkeys(out))


def _kind(kind: str) -> str:
    kind = (kind or "fact").strip().lower()
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    return kind


def pin_tokens(entries: list) -> int:
    """About how many tokens pinned entries take in a doer seed."""
    return sum(len(e.text) + len(e.why) for e in entries) // 4


class KnowledgeOps:
    """Mixed into ProjectTeam: personal knowledge storage, commands, prompt context."""

    @ui_exposed
    async def kb_add(self, member_id: str, text: str, kind: str = "fact", why: str = "",
                     from_user: bool = False, by_user: bool = False, tags: Optional[list[str]] = None) -> KbEntry:
        pm = self._member(member_id)
        text = (text or "").strip()
        if not text:
            raise ValueError("empty entry")
        source, message = "", None
        if by_user:
            source = USER
        elif from_user:
            last = await self._last_user_message(member_id)
            if last is None:
                raise ValueError("the user hasn't written to you yet: save it without --from-user")
            source, message = USER, last.id
        now = _now()
        entry = KbEntry(id=uuid.uuid4().hex[:6], member=member_id, kind=_kind(kind), text=text,
                        why=(why or "").strip(), source=source, source_message=message,
                        created_at=now, updated_at=now, tags=_tags(tags or []))
        self.knowledge = [*self.knowledge, entry]
        await self._save_knowledge(member_id)
        self._log(member_id, "kb_add", id=entry.id, kind=entry.kind, source=source, by_user=by_user)
        if not by_user:
            self._count(member_id, "kb_saved")
        await self._kb_confirm(pm, entry, "added", by_user)
        return entry

    @ui_exposed
    async def kb_update(self, member_id: str, entry_id: str, text: str = "", kind: str = "", why: Optional[str] = None,
                        by_user: bool = False, tags: Optional[list[str]] = None) -> KbEntry:
        """`tags`: None keeps them, a list replaces them ([""] clears)."""
        pm = self._member(member_id)
        old = self._kb_entry(member_id, entry_id)
        update = {"updated_at": _now()}
        if (text or "").strip():
            update["text"] = text.strip()
        if (kind or "").strip():
            update["kind"] = _kind(kind)
        if why is not None and (why.strip() or by_user):
            update["why"] = why.strip()
        if tags is not None:
            update["tags"] = _tags(tags)
        entry = old.model_copy(update=update)
        self.knowledge = [entry if e.id == old.id and e.member == member_id else e for e in self.knowledge]
        await self._save_knowledge(member_id)
        self._log(member_id, "kb_update", id=entry.id, by_user=by_user)
        if not by_user:
            self._count(member_id, "kb_saved")
        await self._kb_confirm(pm, entry, "updated", by_user)
        return entry

    @ui_exposed
    async def kb_remove(self, member_id: str, entry_id: str, by_user: bool = False) -> None:
        pm = self._member(member_id)
        entry = self._kb_entry(member_id, entry_id)
        self.knowledge = [e for e in self.knowledge if not (e.id == entry.id and e.member == member_id)]
        await self._save_knowledge(member_id)
        self._log(member_id, "kb_remove", id=entry.id, by_user=by_user)
        await self._kb_confirm(pm, entry, "removed", by_user)

    @ui_exposed
    async def kb_pin(self, member_id: str, entry_id: str, on: bool = True) -> str:
        """`mrgr kb pin|unpin <id>` (talker): pinned entries go into every doer seed, within
        the pinned budget; already seeded doers get a newly pinned one with their next item."""
        pm = self._member(member_id)
        entry = self._kb_entry(member_id, entry_id)
        if on and not entry.pinned:
            used = pin_tokens([e for e in self._kb_of(member_id) if e.pinned])
            size = pin_tokens([entry])
            budget = self._setting("pinned_kb_tokens", member_id)
            if used + size > budget:
                raise ValueError(f"pinned entries would take about {used + size} tokens; the budget is "
                                 f"{budget}: unpin one (`mrgr kb unpin <id>`) or attach this one "
                                 "to items instead (`mrgr queue add … --kb=<id>`)")
        self.knowledge = [e.model_copy(update={"pinned": bool(on)}) if e.id == entry.id and e.member == member_id
                          else e for e in self.knowledge]
        await self._save_knowledge(member_id)
        self._log(member_id, "kb_pin" if on else "kb_unpin", id=entry.id)
        entry = self._kb_entry(member_id, entry_id)
        await self._kb_confirm(pm, entry, "pinned" if on else "unpinned")
        return f"#{entry.id} is pinned: it goes into every doer seed" if on else f"#{entry.id} is not pinned any more"

    @ui_exposed
    def kb_search(self, member_id: str, query: str) -> list[KbEntry]:
        words = [w for w in re.findall(r"\w+", (query or "").lower()) if len(w) > 1]
        scored = []
        for e in self._kb_of(member_id):
            hay = f"{e.text} {e.why} {e.kind}".lower()
            score = sum(hay.count(w) for w in words)
            if score:
                scored.append((score, e))
        scored.sort(key=lambda x: -x[0])
        return [e for _, e in scored]

    # -- prompts -------------------------------------------------------------------------

    @staticmethod
    def kb_info(e: KbEntry) -> dict:
        return {"id": e.id, "kind": e.kind, "text": e.text, "why": e.why,
                "from_user": e.source == USER, "updated_at": e.updated_at, "pinned": e.pinned,
                "tags": list(e.tags)}

    # -- UI (the user) --------------------------------------------------------------------

    @ui_exposed
    async def ui_kb_add(self, member_id: str, text: str, kind: str = "fact", why: str = "") -> None:
        await self.kb_add(member_id, text, kind, why, by_user=True)

    @ui_exposed
    async def ui_kb_update(self, member_id: str, entry_id: str, text: str, kind: str, why: str = "") -> None:
        await self.kb_update(member_id, entry_id, text, kind, why, by_user=True)

    @ui_exposed
    async def ui_kb_remove(self, member_id: str, entry_id: str) -> None:
        await self.kb_remove(member_id, entry_id, by_user=True)

    # -- storage -------------------------------------------------------------------------

    def _kb_file(self, member_id: str) -> str:
        return os.path.join(self._root, "kb", f"{storage.safe_id(member_id)}.json")

    def _kb_of(self, member_id: str) -> list[KbEntry]:
        return [e for e in self.knowledge if e.member == member_id]

    def _kb_entry(self, member_id: str, entry_id: str) -> KbEntry:
        entry_id = (entry_id or "").strip().lstrip("#")
        for e in self.knowledge:
            if e.member == member_id and e.id == entry_id:
                return e
        raise ValueError(f"no knowledge entry {entry_id!r}")

    async def _kb_confirm(self, pm, entry: KbEntry, verb: str, by_user: bool = False) -> None:
        """A line in the user's chat with the member: every change of its knowledge, by it or the user."""
        actor = "You" if by_user else pm.name
        await self._add(SYSTEM, USER, f"📌 {actor} {verb} ({entry.kind}): {entry.text}", read=True,
                        about=[pm.member_id], kind="knowledge",
                        kb=KbChange(action=verb, by=USER if by_user else pm.member_id, entry=entry.model_copy()))

    def _kb_context(self, member_id: str) -> dict:
        """Entries for templates: rules and preferences first; all up to kb_seed_chars characters,
        the rest as titles only. `rules` (the persona reminder) has its own limit."""
        order = {k: i for i, k in enumerate(KINDS)}
        entries = sorted(self._kb_of(member_id), key=lambda e: (order.get(e.kind, 9), e.created_at))
        full, more = self._kb_fit(entries, self._setting("kb_seed_chars", member_id))
        rules, _ = self._kb_fit([e for e in entries if e.kind in ("rule", "preference")],
                                self._setting("reminder_rules_chars", member_id))
        groups = []
        for kind in KINDS:
            of_kind = [e for e in full if e.kind == kind]
            if of_kind:
                groups.append({"kind": kind, "title": KIND_HEADINGS[kind],
                               "entries": [self.kb_info(e) for e in of_kind]})
        return {"entries": [self.kb_info(e) for e in full], "groups": groups,
                "more": [{"id": e.id, "kind": e.kind, "title": e.text.splitlines()[0][:80]} for e in more],
                "rules": [self.kb_info(e) for e in rules], "count": len(entries)}

    @staticmethod
    def _kb_fit(entries: list[KbEntry], cap: int) -> tuple[list[KbEntry], list[KbEntry]]:
        """(the entries that fit into cap characters, the others)."""
        full, more, used = [], [], 0
        for e in entries:
            size = len(e.text) + len(e.why) + 40
            if used + size <= cap:
                full.append(e)
                used += size
            else:
                more.append(e)
        return full, more

    async def _load_knowledge(self) -> None:
        entries: list[KbEntry] = []
        folder = os.path.join(self._root, "kb")
        names = await asyncio.to_thread(lambda: sorted(os.listdir(folder)) if os.path.isdir(folder) else [])
        for name in names:
            if not name.endswith(".json"):
                continue
            for e in await asyncio.to_thread(storage.read_json, os.path.join(folder, name), []):
                try:
                    entries.append(KbEntry(**e))
                except Exception:
                    continue
        self.knowledge = entries

    async def _save_knowledge(self, member_id: str) -> None:
        async with self._store_lock:
            data = [e.model_dump() for e in self.knowledge if e.member == member_id]
            await asyncio.to_thread(storage.write_json, self._kb_file(member_id), data)

    # -- commands (members via the CLI facade, the user via ui_* methods) ---------------

    async def _last_user_message(self, member_id: str):
        last = next((m for m in reversed(self.all_messages)
                     if m.sender == USER and m.recipient == member_id and m.state == "delivered"), None)
        if last is None:  # older than the in-memory tail: look on disk
            found = await self._disk_messages(lambda d: d.get("sender") == USER and d.get("recipient") == member_id
                                              and d.get("state") == "delivered", 1)
            last = found[0] if found else None
        return last
