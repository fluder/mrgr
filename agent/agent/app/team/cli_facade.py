"""What a team member may do through the `mrgr` CLI (`team` chain root). Bound to the calling
agent session on the server side, so a member can only act as itself; team configuration is
not reachable from here."""
from __future__ import annotations

import asyncio
import difflib
import functools
import os
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from agent.app import attachments as attachments_store
from agent.shared.types.repository import CHAIN_CONFLICT_HINT, ChangeType
from .task_diff import DEFAULT_LINES, lay_out, repo_paths, untouched
from .usage import Tokens
from agent.shared.exposure import cli_exposed

if TYPE_CHECKING:
    from agent.app.project import Project

# Today's commands split between a member's talker and its doers. The talker talks,
# decides and keeps the member's memory; a doer works in its task's folder and talks only to its
# talker (through `mrgr submit`). `task start` / `task switch` are gone for both: a queue item
# names the task and mrgr puts the doer into its folder.
TALKER, DOER = "talker", "doer"
_TASK_ACTIONS = {
    TALKER: {"list", "search", "show", "diff", "new", "assign", "done", "own", "parent", "watch", "unwatch", "comment",
             "rename", "close", "reopen", "pause", "resume", "transfer", "deliver", "withdraw", "reset", "note",
             "description", "tag"},
    DOER: {"list", "search", "show", "diff", "note", "describe", "squash", "split", "move", "drop", "dropped", "restore", "reset"},
}
_KB_ACTIONS = {TALKER: {"list", "search", "add", "update", "remove", "pin", "unpin"}, DOER: {"list", "search"}}
# `mrgr task new` is refused (unless --force) while a task this similar exists: BM25 similarity of
# the new task's id and title to a task's id, title and description, about 1.0 = the same words. Picked
# on real tasks: duplicates scored 0.54-0.92, unrelated new titles at most 0.42.
_DUPLICATE_AT = 0.5
_WHY = {TALKER: "it is work for a doer: `mrgr queue add <task> \"<instruction>\"`",
        DOER: "only your talker does that; say it in your result (`mrgr submit \"…\"`)"}


def session_side(project: "Project", session_id: str) -> Optional[str]:
    """TALKER / DOER for a team member's agent session, None for any other session."""
    team = project.team
    if team is None or team.member_of_session(session_id) is None:
        return None
    return DOER if team.doer_of_session(session_id) is not None else TALKER


def refuse(side: str, what: str) -> PermissionError:
    return PermissionError(f"`{what}` is not for a {side}: {_WHY[side]}")


def _for(*sides: str, cmd: str = ""):
    """The method is open to these sides only."""
    def wrap(fn):
        @functools.wraps(fn)
        async def inner(self, *args, **kwargs):
            if self._side not in sides:
                raise refuse(self._side, cmd or fn.__name__)
            return await fn(self, *args, **kwargs)
        return inner
    return wrap


def _now() -> str:
    """The team's clock: the same stamp (UTC, seconds) as messages, task events and history."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stamped(result, at: str):
    """The command's answer with the stamp it recorded: " at <stamp>" goes into its first line,
    before the first " (", ": " or "; " (else at its end). Other answers are left as they are."""
    if not at or not isinstance(result, str) or not result:
        return result
    if result.startswith("replaced your held "):  # the stamp belongs to what was sent, on the next line
        note, _, sent = result.partition("\n")
        return f"{note}\n{_stamped(sent, at)}"
    first, nl, rest = result.partition("\n")
    cut = min([i for i in (first.find(" ("), first.find(": "), first.find("; ")) if i > 0] or [len(first)])
    return f"{first[:cut]} at {at}{first[cut:]}{nl}{rest}"



def _task_tokens(t, task_id: str) -> Optional[dict]:
    """`mrgr task show`'s token block: the task's meter (all its turns) and its parts (doer items,
    talker and item-less doer turns by member); the rest = turns from before parts were recorded."""
    meter = t.usage.by_task.get(task_id)
    if meter is None:
        return None
    fresh = t.usage.day == datetime.now(timezone.utc).strftime("%Y-%m-%d")
    items = {i.id: i for i in t.queue if i.task == task_id}
    parts = []
    for part, tok in (t.usage.by_task_parts.get(task_id) or {}).items():
        kind, _, member = part.partition(":") if part.startswith(("talker:", "doer:")) else ("item", "", "")
        item = items.get(part) if kind == "item" else None
        parts.append({"part": part, "kind": kind, "member": t._name(item.member if item else member) if (item or member) else "",
                      "state": item.state if item else "", "instruction": item.instruction if item else "",
                      **tok.model_dump(exclude={"guardrails"})})
    split = lambda tok: {"cached": tok.cached, "non_cached": tok.non_cached}
    return {"total": meter.total.total, "today": meter.today.total if fresh else 0, "parts": parts,
            "total_split": split(meter.total), "today_split": split(meter.today) if fresh else split(Tokens()),
            "rest": meter.total.total - sum(p["total"] for p in parts)}

async def _task_show(t, task_id: str, folder: str) -> dict:
    """`mrgr task show`'s answer; the task's files are copied into `folder` ("" = none)."""
    task = t._task(task_id)
    changes = await t.task_changes(task)
    hint = CHAIN_CONFLICT_HINT if any(c["conflicted"] for c in changes) else ""
    files = await asyncio.to_thread(t.task_files, task, folder)
    return {**t.task_info(task), "changes": changes, "conflict_hint": hint, "tokens": _task_tokens(t, task.id),
            "files": files.get("description", []), "history": [
        {"at": h.at, "who": t._party_name(h.actor), "event": h.event, "text": h.text, "files": files.get(i, []),
         "edited_at": h.edited_at}
        for i, h in enumerate(task.history)], "versions": [
        {"at": h.at, "who": t._party_name(h.actor), "text": h.text,
         "files": files.get(i, []) if i is not None else files.get("description", [])}
        for i, h in t._description_versions(task)]}


def _similar_tags_hint(t, tags: list) -> str:
    """For each of `tags` that no task has yet: the similar tags in use, if any."""
    similar = {x: t._similar_tags(x) for x in dict.fromkeys(tags)}
    return "".join(f"\n{x} is a new tag; similar ones in use: {', '.join(s)}" for x, s in similar.items() if s)


class TaskReader:
    """The `team` root for an agent session that is not a team member: it may only read a task of
    its own project's team (`mrgr task show`), as nobody (no member identity, nothing recorded,
    no files copied). The project comes from the calling session on the server, never from args."""

    def __init__(self, project: "Project") -> None:
        self._team = project.team

    def __getattr__(self, name: str):
        # Any other `team` command: the same refusal as before this reader existed.
        if name.startswith("_"):
            raise AttributeError(name)
        raise PermissionError("this agent session is not a team member")

    @cli_exposed
    async def task(self, action: str, task_id: str = "", **kw) -> dict:
        if action != "show" or self._team is None:
            raise PermissionError("this agent session is not a team member")
        return await _task_show(self._team, task_id, "")


class TeamCli:
    _doer, _side = False, TALKER  # set per caller in __init__

    def __init__(self, project: "Project", agent_session_id: str) -> None:
        team = project.team
        member = team.member_of_session(agent_session_id) if team is not None else None
        if member is None:
            raise PermissionError("this agent session is not a team member")
        self._team = team
        self._member_id = member.member_id
        self._session_id = agent_session_id
        self._doer = team.doer_of_session(agent_session_id) is not None  # else its talker
        self._side = DOER if self._doer else TALKER

    @cli_exposed
    async def now(self) -> str:
        """`mrgr now`: the server time, the clock all stamps come from."""
        return _now()

    @cli_exposed
    @_for(TALKER, cmd="mrgr team list")
    async def members(self) -> list[dict]:
        out = []
        for m in self._team.members:
            out.append({"name": m.name, "role": m.role, "on": m.on, "state": self._team.member_state(m),
                        "doer_task": m.doer_task, "inbox": m.inbox, "you": m.member_id == self._member_id})
        for p in self._team._tg_people(self._member_id):
            out.append({"name": p["address"], "role": f"{p['name'] or 'a person'} via Telegram, talks to you",
                        "on": True, "state": "-", "doer_task": None, "inbox": 0, "you": False})
        contact = next((m.name for m in self._team.members if m.member_id == self._team.contact), "")
        for p in await self._team._linked_projects():
            out.append({"name": p["address"], "role": f"other project, contact there: {p['contact'] or 'none'}; only {contact or 'its contact'} writes to it",
                        "on": True, "state": "-", "doer_task": None, "inbox": 0, "you": False})
        return out

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg send")
    async def send(self, to: str, text: str, urgent: bool = False, files: list | None = None) -> str:
        """`files`: attachment ids from upload_finish / attachment_ref."""
        before = self._team.message_seq
        result = await self._team.send_from_member(self._member_id, to, text, urgent=bool(urgent),
                                                   files=[str(f) for f in (files or [])])
        return _stamped(result, self._new_message_at(before))

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg ask")
    async def ask(self, to: str, text: str, advice: str = "", answers: list | None = None, stops_work: bool = False) -> str:
        before = self._team.message_seq
        result = await self._team._ask(self._member_id, to, text, advice, [str(a) for a in (answers or [])], bool(stops_work))
        return _stamped(result, self._new_message_at(before))

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg questions")
    async def questions(self) -> list[dict]:
        return [{"id": m.id, "at": m.at, "text": m.text, **m.question.model_dump()}
                for m in self._team._open_questions() if m.sender == self._member_id]

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg change")
    async def change_question(self, msg_id: str, text: str = "", advice: str | None = None,
                              answers: list | None = None, stops_work: bool = False) -> str:
        return await self._team._change_question(self._member_id, msg_id, text, advice,
                                                 [str(a) for a in (answers or [])], bool(stops_work))

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg withdraw")
    async def withdraw_question(self, msg_id: str) -> str:
        return await self._team._withdraw_question(self._member_id, msg_id)

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg reopen")
    async def reopen_question(self, msg_id: str) -> str:
        return await self._team._reopen_question(self._member_id, msg_id)

    # `mrgr msg send --file` (also `queue add|release --file`, a doer's `submit --file`): the CLI
    # reads the file inside the member's jail and uploads it, so a member sends only what it can
    # read itself (the server never opens a path it names).

    @cli_exposed
    @_for(TALKER, DOER, cmd="mrgr msg send --file")
    async def attachment_ref(self, message_id: str, name: str) -> str:
        """A file the member got (`inbox/<message-id>/<name>`): its id, to forward it without a
        new copy; "" if it isn't one of its messages' files (then the CLI uploads it). A doer's
        files (its task folder's inbox/) are always uploaded."""
        if self._doer:
            return ""
        m = self._team._msgs.get(message_id)
        if m is None:  # older than the in-memory tail: look on disk
            found = await self._team._disk_messages(lambda d: d.get("id") == message_id, 1)
            m = found[0] if found else None
        if m is not None and self._member_id in (m.sender, m.recipient):
            ref = next((i for i, n in attachments_store.inbox_names(m.attachments).items() if n == name), "")
            stored = next((a.id for a in m.attachments if os.path.basename(a.path) == name), ref)
            # Copies made before equal names were told apart have the stored name: if that is
            # another file, the CLI uploads the bytes the member has.
            return ref if ref == stored else ""
        return ""

    @cli_exposed
    @_for(TALKER, DOER, cmd="mrgr msg send --file")
    async def upload_begin(self, name: str, size: int) -> str:
        store = self._team._attachments()
        return (await asyncio.to_thread(store.begin, name, "", int(size), self._member_id)).id

    @cli_exposed
    @_for(TALKER, DOER, cmd="mrgr msg send --file")
    async def upload_append(self, attachment_id: str, data: str) -> int:
        store = self._team._attachments()
        if await asyncio.to_thread(store.owner, attachment_id) != self._member_id:
            raise ValueError(f"unknown attachment {attachment_id!r}")
        return await asyncio.to_thread(store.append, attachment_id, data)

    @cli_exposed
    @_for(TALKER, DOER, cmd="mrgr msg send --file")
    async def upload_finish(self, attachment_id: str) -> str:
        store = self._team._attachments()
        if await asyncio.to_thread(store.owner, attachment_id) != self._member_id:
            raise ValueError(f"unknown attachment {attachment_id!r}")
        return (await asyncio.to_thread(store.finish, attachment_id)).id

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg confirm")
    async def confirm(self, draft_id: str) -> str:
        before = self._team.message_seq
        result = await self._team.confirm_draft(self._member_id, draft_id)
        return _stamped(result, self._new_message_at(before))

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg ack")
    async def ack(self, msg_id: str) -> str:
        return await self._team.ack(self._member_id, msg_id)

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg react")
    async def react(self, msg_id: str, emoji: str) -> str:
        return await self._team.react(msg_id, emoji)  # the team takes the member from the CLI connection

    @cli_exposed
    async def preview(self) -> str:
        if self._doer:
            return ""  # messages go to the talker only
        return await self._team.preview(self._member_id)

    @cli_exposed
    @_for(TALKER, cmd="mrgr queue")
    async def queue(self, action: str, task_id: str = "", text: str = "", item: str = "",
                    priority: int | None = None, brk: bool = False, hold: str = "", kb: list | None = None,
                    now: bool = False, files: list | None = None):
        """`mrgr queue add|list|remove|priority|hold|release`: the member's doer queue (doers.py)."""
        t, me = self._team, self._member_id
        if action == "add":
            cold = t.doer_cold(me, task_id) if task_id != "generic" else False
            had = any(x.member == me and x.task == task_id and x.state == "done" for x in t.queue)
            i = await t.queue_add(me, task_id, text, priority=int(priority or 0), brk=bool(brk), hold=hold,
                                  kb=list(kb or []), files=[str(f) for f in (files or [])])
            note = (f"\nNote: the doer session of {task_id} has gone cold: the item starts a fresh session "
                    "(it can't answer about its earlier work; the task note carries what it kept)." if cold and had else "")
            if i.state == "held":
                return f"queued item {i.id} for task {task_id} at {i.added_at}, held until you release it (`mrgr queue release {i.id} \"…\"`)" + note
            order = [x.id for x in t.queue_of(me)]
            ahead = order.index(i.id) if i.id in order else 0
            if brk:
                return f"queued item {i.id} for task {task_id} at {i.added_at}; it starts now (a running turn is stopped and goes back into the queue)" + note
            when = f"{ahead} ahead of it" if ahead else "next" if t._doer_busy(me) else "starts now"
            return f"queued item {i.id} for task {task_id} at {i.added_at} ({when})" + note
        if action == "list":
            return [{"id": i.id, "task": i.task, "state": i.state, "instruction": i.instruction,
                     "priority": i.priority, "next": i.jump, "interrupted": bool(i.interrupted_at),
                     "hold_reason": i.hold_reason or t._waits_for_task(i), "blocked": i.blocked, "kb": i.kb,
                     "added_at": i.added_at, "started_at": i.started_at} for i in t.queue_of(me)]
        if action == "remove":
            return await t.queue_remove(me, item)
        if action == "priority":
            if priority is None:
                raise ValueError("mrgr queue priority <item> <N> [--break]")
            return await t.queue_priority(me, item, int(priority), brk=bool(brk))
        if action == "hold":
            return await t.queue_hold(me, item, text)
        if action == "kb":
            return await t.queue_kb(me, item, list(kb or []), now=bool(now))
        if action == "stats":
            return dict(t.doer_stats.get(me) or {})
        if action == "release":
            return await t.queue_release(me, item, text, priority=priority, brk=bool(brk),
                                         files=[str(f) for f in (files or [])])
        raise ValueError(f"unknown queue action {action!r}")

    @cli_exposed
    @_for(DOER, cmd="mrgr submit")
    async def submit(self, text: str, blocked: bool = False, files: list | None = None) -> str:
        """`files`: attachment ids the doer uploaded (`mrgr submit --file`)."""
        before = self._team.message_seq
        result = await self._team.submit(self._session_id, text, blocked=bool(blocked),
                                         files=[str(f) for f in (files or [])])
        return _stamped(result, self._new_message_at(before, "recipient"))

    @cli_exposed
    @_for(TALKER, cmd="mrgr notes write")
    async def note(self, text: str) -> str:
        await self._team.write_note(self._member_id, text)
        return f"note saved at {_now()}, {len(text or '')} chars"

    @cli_exposed
    @_for(TALKER, cmd="mrgr notes set|append")
    async def note_section(self, section: str, text: str, append: bool = False) -> str:
        # "section in-work saved, note 80 chars" -> "section in-work saved at <stamp>, note 80 chars"
        done = await self._team.write_note_section(self._member_id, section, text, append=bool(append))
        return done.replace(", note ", f" at {_now()}, note ", 1)

    @cli_exposed
    @_for(TALKER, cmd="mrgr notes log")
    async def note_log(self, text: str) -> str:
        return await self._team.append_note_log(self._member_id, text)

    @cli_exposed
    @_for(TALKER, cmd="mrgr notes history")
    async def note_history(self, search: str = "", since: str = "") -> str:
        return await self._team.notes_history(self._member_id, search=search, since=since)

    @cli_exposed
    @_for(TALKER, cmd="mrgr notes read")
    async def read_note(self) -> str:
        return self._team.read_note(self._member_id)

    @cli_exposed
    @_for(TALKER, cmd="mrgr msg inbox")
    async def inbox(self) -> list[dict]:
        return [{"from": self._team._sender_name(m), "text": self._team._shown_text(m, m.text), "at": m.at, "state": m.state}
                for m in self._team._open_messages()
                if m.recipient == self._member_id and m.state in ("queued", "held") and not self._team._waits_for_link(m)]

    @cli_exposed
    async def kb(self, action: str, entry_id: str = "", text: str = "", kind: str = "", why: str = "",
                 from_user: bool = False, tags: list | None = None):
        """`mrgr kb <action> …`: this member's personal knowledge in this project. The talker is its
        only writer; a doer may read it."""
        if action not in _KB_ACTIONS[self._side]:
            raise refuse(self._side, f"mrgr kb {action}")
        t, me = self._team, self._member_id
        if action == "list":
            return [t.kb_info(e) for e in t._kb_of(me)]
        if action == "search":
            return [t.kb_info(e) for e in t.kb_search(me, text)]
        if action == "add":
            e = await t.kb_add(me, text, kind or "fact", why, from_user=from_user, tags=list(tags or []))
            return f"saved #{e.id} ({e.kind}) — the user sees it in your chat"
        if action == "update":
            e = await t.kb_update(me, entry_id, text, kind, why if why else None,
                                  tags=None if tags is None else [str(x) for x in tags])
            return f"updated #{e.id}"
        if action in ("pin", "unpin"):
            return await t.kb_pin(me, entry_id, action == "pin")
        if action == "remove":
            await t.kb_remove(me, entry_id)
            return f"removed #{entry_id.lstrip('#')}"
        raise ValueError(f"unknown kb action {action!r}")

    @cli_exposed
    @_for(TALKER, cmd="mrgr reminder")
    async def reminder(self, action: str, event: str = "", text: str = "", when: str = "", timer: str = ""):
        """`mrgr reminder <action> …`: this member's per-event notes (reminders.py) and timed
        reminders (timers.py: in/at/every, on/off/remove)."""
        t, me, sid = self._team, self._member_id, self._session_id
        if action == "list":
            return t.reminder_list(me)
        if action == "timers":
            return t.timer_list(me)
        if action in ("in", "at", "every"):
            x = await t.timer_add(me, action, when, text)
            info = t.timer_info(x)
            return f"timed reminder {x.id} set ({info['when']}), next: {info['next']}"
        if action in ("on", "off"):
            x = await t.timer_switch(me, timer, action == "on")
            info = t.timer_info(x)
            return f"timed reminder {x.id} is on, next: {info['next']}" if x.on else f"timed reminder {x.id} is off"
        if action == "remove":
            await t.timer_remove(me, timer)
            return f"removed timed reminder {timer.strip().lstrip('#')}"
        if action == "show":
            return t.reminder_show(me, event, sid)
        if action == "set":
            return await t.reminder_set(me, event, text, sid)
        if action == "events":
            return list(await t.ui_reminder_events())
        raise ValueError(f"unknown reminder action {action!r}")

    @cli_exposed
    @_for(TALKER, cmd="mrgr usage")
    async def usage(self) -> dict:
        """`mrgr usage`: today's token limits (team cached + non-cached, per requester on the total)
        and tokens spent per member (today + total, each as {cached, non_cached}). Read only; "today"
        is the UTC day, meters of an earlier day count 0 today."""
        from .budget import TEAM_CACHED, TEAM_NON_CACHED, status as budget_status
        t = self._team
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        fresh = t.usage.day == day
        st = budget_status(t.settings.budget, t.usage, day)
        names = {TEAM_CACHED: "team cached", TEAM_NON_CACHED: "team non-cached"}
        limits = [{"name": names[k], **line.model_dump()} for k, line in st.team_lines()] + \
                 [{"name": t._name(k), **line.model_dump()} for k, line in st.by_requester.items()]
        split = lambda tok: {"cached": tok.cached, "non_cached": tok.non_cached}
        members = [{"name": t._name(k), "today": split(m.today if fresh else Tokens()), "total": split(m.total)}
                   for k, m in t.usage.by_member.items()]
        members.sort(key=lambda r: (-sum(r["today"].values()), -sum(r["total"].values())))
        return {"day": day, "limits": limits, "members": members, "warn_percent": t.settings.budget.warn_percent}

    @cli_exposed
    @_for(TALKER, cmd="mrgr team settings")
    async def settings(self) -> list[dict]:
        """`mrgr team settings`: every setting's value in effect for this member, and where it comes
        from (default | team | yours = the member's override | project). Read only."""
        from . import settings_decl
        t, me = self._team, self._member_id
        team = None
        if t.team_id:
            try:
                team = t._catalog_team()
            except ValueError:
                team = None
        out = []
        for s in settings_decl.SETTINGS:
            if s.level == "link":
                continue  # one value per linked project, none for the member
            value = t._setting(s.key, me)
            mine, ours = (team.member_overrides.get(me) or {}, team.settings) if team is not None else ({}, {})
            key = next((k for k in (s.key, s.follows) if k in mine or k in ours), s.key)
            if s.level == "project":
                source = "project"
            elif key in mine:
                source = "yours"
            elif key in ours:
                source = "team"
            else:
                source = "default"
            out.append({"key": s.key, "level": s.level, "group": s.group, "name": s.name, "desc": s.desc,
                        "value": value, "default": s.default, "unit": s.unit, "source": source,
                        "at_session_start": s.needs_restart})
        return out

    @cli_exposed
    async def command_reminder(self, command: str) -> str:
        """Printed by the CLI after a successful `mrgr <command>` (cmd.<command> note). Reminders
        are the talker's: a doer gets none."""
        if self._doer:
            return ""
        return self._team.reminder_for_command(self._member_id, command, self._session_id)

    @cli_exposed
    async def task(self, action: str, task_id: str = "", **kw):
        """`mrgr task <action> …` as this member (talker or doer side). A command that
        writes the task's history (or its note) answers with the stamp it recorded."""
        def history_len() -> int:
            try:
                return len(self._team._task(task_id).history)
            except ValueError:
                return 0
        before = history_len() if action not in ("list", "search", "show", "diff", "dropped", "note") else None
        result = await self._task(action, task_id, **kw)
        at = ""
        if before is not None:
            try:
                new = self._team._task(task_id).history[before:]
            except ValueError:
                new = []
            at = new[0].at if new else ""
            if isinstance(result, str) and not self._doer:
                # The member's own events of this command: inline here, not in its inbox (no wake);
                # shown only when it set a reminder for the event.
                lines = [self._team.reminder_for_own_event(self._member_id, e.event, self._session_id)
                         for e in new if e.actor == self._member_id]
                result = "\n".join([result, *(x for x in dict.fromkeys(lines) if x)])
        elif action == "note" and kw.get("text") and isinstance(result, str):
            at = (self._team.task_note_read(self._member_id, task_id or self._own_task()) or {}).get("at") or ""
        return _stamped(result, at)

    def _new_message_at(self, before: int, mine_as: str = "sender") -> str:
        """Stamp of the first message recorded since `before` (the team's message_seq) with this
        member as sender (or recipient: a doer's submit goes from mrgr to its talker)."""
        for m in self._team.messages_since(before):
            if getattr(m, mine_as) == self._member_id:
                return m.at
        return ""

    def _own_task(self) -> str:
        d = self._team.doer_of_session(self._session_id)
        return d[1] if d else ""

    async def _task(self, action: str, task_id: str = "", member: str = "", text: str = "", title: str = "",
                    ref: str = "", parent: str = "", note: str = "", hand_back: bool = False,
                    changes: list | None = None, into: str = "", paths: list | None = None, message: str = "",
                    description: str = "", files: list | None = None, no_story: bool = False,
                    edit: bool = False, remove: bool = False, closed: bool = False, force: bool = False,
                    tags: list | None = None, lines: int = DEFAULT_LINES, stat: bool = False):
        if action in ("start", "switch"):
            raise PermissionError(f"`mrgr task {action}` is gone: " + (
                "a doer works on the task of its queue item only" if self._doer else
                "give the work to your doer with `mrgr queue add <task> \"<instruction>\"`; "
                "it takes the task and works in its folder"))
        if action not in _TASK_ACTIONS[self._side]:
            raise refuse(self._side, f"mrgr task {action}")
        t, me = self._team, self._member_id
        if action == "list":
            return [{**t.task_info(x), "you_hold": x.holder == me} for x in t.tasks if closed or not x.closed]
        if action == "search":
            if not text.strip():
                raise ValueError("search for what? mrgr task search <words>")
            return [{**t.task_info(x), "you_hold": x.holder == me, "score": round(s, 2)}
                    for s, x in t._task_search(text)]
        if action == "show":
            session = t._session(self._session_id)  # copies of the task's files go into the caller's folder
            return await _task_show(t, task_id, session.run_cwd if session is not None else "")
        if action == "diff":
            return await t.task_diff(task_id, (list(changes or []) or [None])[0], list(paths or []), lines, stat)
        if action == "new":
            if bool(parent) == bool(no_story):
                raise ValueError("a task needs a story: pass --parent=<story id>, or --no-story for a task outside "
                                 "any story (e.g. a story itself), not both")
            similar = [(s, x) for s, x in t._task_similar(f"{task_id} {title}") if s >= _DUPLICATE_AT and x.id != parent]
            if similar and not force:
                raise ValueError("similar tasks exist; is it one of them?\n" + "".join(
                    f"  {x.id}{' (closed)' if x.closed else ''}  {s:.2f}  {x.title}\n"
                    + (f"    {reason}\n" if (reason := t._close_reason(x)) else "") for s, x in similar[:5])
                    + "`mrgr task show <id>` shows one; if this is new work, run the command again with --force")
            hint = _similar_tags_hint(t, tags or [])
            task = await t._task_new(me, task_id, title, ref, parent or None, description, files=files, note=note, tags=tags)
            return f"created task {task.id}{hint}"
        if action == "start":
            path = await t.task_start(me, task_id, title, ref, parent or None, description, note=note)
            return f"task {task_id} is your active task; work in {path}"
        if action == "switch":
            path = await t.task_switch(me, task_id)
            return f"task {task_id} is your active task; work in {path}"
        if action == "assign":
            await t.task_assign(me, task_id, member, note)
            return f"assigned task {task_id} to {member}"
        if action == "done":
            return await t.task_done(me, task_id, note, hand_back)
        if action == "own":
            await t.task_own(me, task_id, member)
            return f"{member} owns task {task_id}"
        if action == "parent":
            task = await t.task_parent(me, task_id, parent or None)
            return f"task {task_id} is in {task.parent}" if task.parent else f"task {task_id} has no parent"
        if action in ("watch", "unwatch"):
            await t.task_watch(me, task_id, action == "watch")
            return f"{action}ed task {task_id}"
        if action == "comment" and (edit or remove):
            await t.task_edit_comment(me, task_id, text, remove)
            return f"your comment on task {task_id} {'removed' if remove else 'edited'}"
        if action == "comment":
            await t._task_comment(me, task_id, text, files=files)
            return "comment added"
        if action == "description":
            edit = bool(t._task(task_id).description)
            await t.task_set_description(me, task_id, text, files=files)
            return f"description of task {task_id} {'edited' if edit else 'set'}"
        if action == "tag":
            hint = "" if remove else _similar_tags_hint(t, tags or [])
            await t.task_tag(me, task_id, list(tags or []), remove)
            return f"tags of task {task_id}: {', '.join(t._task(task_id).tags) or 'none'}{hint}"
        if action == "rename":
            await t.task_rename(me, task_id, title)
            return f"task {task_id} renamed to {title!r}"
        if action == "close":
            await t.task_close(me, task_id, note)
            return f"closed task {task_id}"
        if action == "reopen":
            await t.task_reopen(me, task_id, note)
            return f"reopened task {task_id}"
        if action == "pause":
            await t.task_pause(me, task_id, note)
            return f"paused task {task_id}"
        if action == "resume":
            await t.task_resume(me, task_id, note)
            return f"resumed task {task_id}"
        if action == "transfer":
            return await t.task_transfer(me, task_id, member, note)
        if action == "deliver":
            return await t.task_deliver(me, task_id, note)
        if action == "withdraw":
            return await t.task_withdraw(me, task_id, note)
        if action == "drop":
            return await t.task_drop(me, task_id, list(changes or []), note)
        if action == "move":
            return await t.task_move(me, task_id, into, list(changes or []), note)
        one = (list(changes or []) or [""])[0]
        if action == "describe":
            return await t.task_describe(me, task_id, one, text)
        if action == "squash":
            return await t.task_squash(me, task_id, one, into)
        if action == "split":
            return await t.task_split(me, task_id, one, list(paths or []), message)
        if action == "dropped":
            return await t.task_lost(me, task_id)
        if action == "restore":
            return await t.task_restore(me, task_id, list(changes or []))
        if action == "note":
            if self._doer:
                own = t.doer_of_session(self._session_id)[1]
                if (task_id or own) != own:
                    raise PermissionError(f"a doer writes and reads only its own task's note ({own})")
                task_id = own
            if not text:
                return t.task_note_read(me, task_id)
            return await t.task_note_write(me, task_id, text, doer_session=self._session_id if self._doer else "")
        if action == "reset":
            if task_id != "generic":
                raise ValueError("only the generic task is reset: mrgr task reset generic")
            return await t.generic_reset(me)
        raise ValueError(f"unknown task action {action!r}")



class WorkspaceCli:
    """The `workspace` root: read-only view of the user's branch workspace of the calling
    project. The project comes from the calling agent session; no repository, branch or path
    is named by the CLI. Only `diff` is exposed (see api/handlers/cli.py)."""

    def __init__(self, project: "Project") -> None:
        self._project = project

    @cli_exposed
    async def diff(self, paths: list | None = None, lines: int = DEFAULT_LINES, stat: bool = False) -> dict:
        """`mrgr workspace diff`: the saved uncommitted edits in the project workspace (read only)."""
        paths = repo_paths(paths or [])
        if lines < 1:
            raise ValueError("--lines: a whole number above 0")
        container = await self._project.get_container()
        workspace = getattr(container, "workspace", None)
        if workspace is None:
            raise ValueError("this project has no workspace: `mrgr workspace diff` shows the uncommitted edits of a project workspace")
        await workspace.refresh()
        changes = list(workspace.changes or [])
        if not changes:
            return {"none": True}
        selected = changes
        if paths and "." not in paths:
            selected = [c for c in changes if any(c.path == p or c.path.startswith(p + "/") for p in paths)]
        files = [await _workspace_file_diff(workspace, c) for c in selected]
        if missing := untouched(paths, files):
            raise ValueError(f"the workspace changes do not touch {', '.join(missing)}")
        return {"none": False, **await asyncio.to_thread(lay_out, files, lines, stat)}


MAX_COMPARE_BYTES = 1_000_000  # 1 MB (decimal) per side; above it no comparison is run


async def _workspace_file_diff(workspace, change) -> tuple[list[tuple], str]:
    """One changed file as task_diff's read_diff() gives it: entries and a git-style diff text."""
    path = change.path
    d = await workspace.diff(path)
    types = [e.type for e in change.entries]
    return await asyncio.to_thread(_workspace_text_diff, path, d.original or "", d.modified or "", types)


def _workspace_text_diff(path: str, original: str, modified: str, types: list) -> tuple[list[tuple], str]:
    if modified == "" and original != "":
        kind = ChangeType.DELETED
    elif original == "" and modified != "":
        kind = ChangeType.ADDED
    elif not original and not modified:
        kind = (ChangeType.ADDED if ChangeType.ADDED in types
                else ChangeType.DELETED if ChangeType.DELETED in types else ChangeType.MODIFIED)
    else:
        kind = ChangeType.MODIFIED
    original_bytes = len(original.encode("utf-8", "surrogatepass"))
    modified_bytes = len(modified.encode("utf-8", "surrogatepass"))
    if original_bytes > MAX_COMPARE_BYTES or modified_bytes > MAX_COMPARE_BYTES:
        text = f"Too large to compare: {path} ({original_bytes} / {modified_bytes} bytes, limit {MAX_COMPARE_BYTES} bytes)"
        return [(kind, path, 0, 0)], text
    if "\x00" in original or "\x00" in modified:
        text = "\n".join([f"diff --git a/{path} b/{path}", f"Binary files a/{path} and b/{path} differ"])
        return [(kind, path, 0, 0)], text
    fromfile = "/dev/null" if kind == ChangeType.ADDED else f"a/{path}"
    tofile = "/dev/null" if kind == ChangeType.DELETED else f"b/{path}"
    header = [f"diff --git a/{path} b/{path}"]
    if kind == ChangeType.ADDED:
        header.append("new file mode 100644")
    elif kind == ChangeType.DELETED:
        header.append("deleted file mode 100644")
    diff_lines = list(difflib.unified_diff(original.splitlines(), modified.splitlines(),
                                           fromfile=fromfile, tofile=tofile, lineterm=""))
    added = removed = 0
    in_hunk = False
    for line in diff_lines:
        if line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            added += 1
        elif in_hunk and line.startswith("-"):
            removed += 1
    text = "\n".join([*header, *diff_lines])
    return [(kind, path, added, removed)], text
