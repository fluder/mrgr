"""Doers and the member queue.

A member has its talker (today's member session, `_sessions`) and one doer session per task it
worked on (`_doers`: member -> task -> agent session id). A doer is an agent session of its own,
working in the task's folder; its `mrgr` CLI acts as the member, `mrgr worktree` on its task.
The member's queue says what its doer does: items run one at a time, in the order added; the
doer ends an item with `mrgr submit`, the result reaches the talker as a task event.

Continue or fresh: see `_doer_session`. A paused doer has no process; its next item
resumes its ACP session in a new one (session/resume: the harness's transcripts stay in the
agent's home, not hidden in the jail). Idle longer than the idle-restart setting, rotated, reset, or a failed
resume: a fresh session with the doer seed."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional

from pydantic import BaseModel, Field

from agent.app.agent.agent_session import AgentSession, TabSettings
from agent.shared.types import Attachment, PromptEventType
from . import storage
from .usage import turn_context, turn_record
from agent.shared.exposure import ui_exposed

if TYPE_CHECKING:
    from .project_team import ProjectMember

logger = logging.getLogger(__name__)

SYSTEM = "mrgr"
SUBMIT_REMINDERS = 2    # turns that end without `mrgr submit` are reminded this many times
KEEP_FINISHED = 200     # finished items kept in queue.json (the UI lists the latest ones)
FINISHED = ("done", "removed", "failed")  # the states an item never leaves: only these are cut
GENERIC = "generic"     # the member's builtin task: not on the board, no hand-in, scratch folder
RESET_START_WAIT = 120  # seconds a reset of the generic task waits for an item that is just starting


def _entry(event: str, text: str) -> dict:
    return {"at": _now(), "event": event, "text": text}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class QueueItem(BaseModel):
    id: str
    member: str                    # member id whose doer runs it
    task: str
    instruction: str
    state: str = "queued"          # queued | running | held | done | removed | failed
    added_at: str = ""
    added_by: str = ""             # member id or "user"
    started_at: str = ""
    finished_at: str = ""
    session_id: str = ""           # the doer session it ran in
    fresh: bool = False            # it started a fresh doer session (seeded), else continued one
    result: str = ""               # the doer's submit text (or why it ended without one)
    priority: int = 0              # higher runs first; equal ones in the order added
    jump: bool = False             # added / moved with --break: runs next, before any priority
    interrupted_at: str = ""       # its turn was broken: the next start continues it
    breaks: int = 0                # how many times its turn was broken
    # Hold: a held item doesn't start until the talker releases it.
    hold_reason: str = ""          # why it is held: the talker's reason, or the doer's question
    blocked: bool = False          # held by the doer's `submit --blocked` (else by the talker)
    question: str = ""             # the doer's last blocked text
    answer: str = ""               # the talker's release text, sent with the item's next start
    resume_blocked: bool = False   # released after a blocked submit: the answer goes into its session
    history: list[dict] = Field(default_factory=list)  # {at, event, text}: held / blocked / released
    kb: list[str] = Field(default_factory=list)  # KB entry ids the talker attached
    # Files the talker gave with `queue add|release --file` (attachments.py store); the doer gets
    # read-only copies in its task folder's inbox/<item-id>/ (ignored there: never handed in).
    files: list[Attachment] = Field(default_factory=list)


class _DoerRuntime:
    """Scheduler state of one doer session (not persisted: an agent restart starts it fresh)."""

    def __init__(self) -> None:
        self.seeded_generation = -1    # engine generation its seed went to
        self.seed_index = 0
        self.idle_since: Optional[float] = None
        self.fresh_next = False        # rotation due: the next item starts a fresh session
        self.reminders = 0             # submit reminders sent for the running item
        self.note_seen = ""            # note_at of the task note this session last got (or wrote)
        self.kb_sent: set[str] = set() # KB entries this session already got (each once)
        self.kb_pending: list[str] = []  # attached to its running item: go with its next prompt
        self.folder_clean = False      # generic: its folder was just reset, the next fresh start needn't do it again
        self.item = ""                 # the item its turns work for (usage), from the item's start until a turn
                                       # ends with it no longer running (a submit or break mid-turn still counts)


class DoerOps:
    """Mixin of ProjectTeam."""

    @ui_exposed
    def doer_of_session(self, session_id: str) -> Optional[tuple[str, str]]:
        """(member id, task id) if the agent session is a doer."""
        for member_id, tasks in self._doers.items():
            for task_id, sid in tasks.items():
                if sid == session_id:
                    return member_id, task_id
        return None

    @ui_exposed
    def doer_cold(self, member_id: str, task_id: str) -> bool:
        """The task's doer session can't continue its context (none, no ACP session to resume, its
        agent changed, idle past the limit, rotation due): the next item starts fresh. A paused
        doer has no process; it is warm while it can be resumed (see `_doer_session`)."""
        session = self._session((self._doers.get(member_id) or {}).get(task_id))
        if session is None or not session._acp_session_id:
            return True
        cm = self._catalog_member(member_id)
        if cm.backend and cm.backend != session.tab_settings.backend:
            return True
        return bool(self._doer_stale(session, self._doer_rt(session.id)))

    # -- commands (talker, doer, UI) -------------------------------------------------------

    @ui_exposed
    async def queue_add(self, member_id: str, task_id: str, instruction: str, by: str = "",
                        priority: int = 0, brk: bool = False, hold: str = "", kb: Optional[list[str]] = None,
                        files: Optional[list[str]] = None) -> QueueItem:
        instruction = (instruction or "").strip()
        if not instruction:
            raise ValueError("an item needs an instruction: mrgr queue add <task> \"<what to do>\"")
        hold = (hold or "").strip()
        if hold and brk:
            raise ValueError("an item added on hold can't --break: release it with --break later")
        kb_ids = self._kb_ids(member_id, kb or [])
        await self._doer_task(member_id, task_id)
        attached = await self._item_files(member_id, files or [])
        if self._follow_up(member_id, task_id):
            self._count(member_id, "follow_ups")
        item = QueueItem(id=uuid.uuid4().hex[:8], member=member_id, task=task_id, instruction=instruction,
                         added_at=_now(), added_by=by or member_id, priority=int(priority or 0), jump=bool(brk),
                         kb=kb_ids, files=attached,
                         **({"state": "held", "hold_reason": hold, "history": [_entry("held", hold)]} if hold else {}))
        self.queue = [*self.queue, item]
        await self._save_queue()
        self._log(member_id, "queue_add", item=item.id, task=task_id, chars=len(instruction),
                  priority=item.priority, brk=item.jump)
        if brk:
            await self._break_running(member_id, item.id)
        self._kick_doer(member_id)
        return item

    @ui_exposed
    async def queue_priority(self, member_id: str, item_id: str, priority: int, brk: bool = False) -> str:
        """`mrgr queue priority <item> <N> [--break]`."""
        item = self._item(member_id, item_id)
        if item.state not in ("queued", "running"):
            raise ValueError(f"item {item.id} is already {item.state}")
        jump = item.jump or (brk and item.state == "queued")
        self._put_item(item.model_copy(update={"priority": int(priority), "jump": jump}))
        await self._save_queue()
        self._log(member_id, "queue_priority", item=item.id, priority=int(priority), brk=bool(brk))
        if brk and item.state == "queued" and await self._break_running(member_id, item.id):
            return f"item {item.id} has priority {int(priority)} and starts now (the running turn is stopped)"
        self._kick_doer(member_id)
        return f"item {item.id} has priority {int(priority)}"

    @ui_exposed
    def queue_of(self, member_id: str) -> list[QueueItem]:
        """The member's open items in the order they run (the running one first, held ones last)."""
        order = {i.id: n for n, i in enumerate(self.queue)}
        mine = [i for i in self.queue if i.member == member_id and i.state in ("queued", "running", "held")]
        return sorted(mine, key=lambda i: ({"running": 0, "queued": 1}.get(i.state, 2), *self._rank(i, order[i.id])))

    @ui_exposed
    async def queue_kb(self, member_id: str, item_id: str, ids: list[str], now: bool = False) -> str:
        """`mrgr queue kb <item> <id>… [--now]`: more KB entries for an item. Not started:
        they go with its start; running: with the doer's next prompt, or `--now` into the running
        turn."""
        item = self._item(member_id, item_id)
        if item.state not in ("queued", "held", "running"):
            raise ValueError(f"item {item.id} is already {item.state}")
        new = [i for i in self._kb_ids(member_id, ids) if i not in item.kb]
        if not new:
            return f"item {item.id} already has these entries"
        self._put_item(item.model_copy(update={"kb": [*item.kb, *new]}))
        await self._save_queue()
        self._log(member_id, "queue_kb", item=item.id, ids=new, now=bool(now))
        if item.state != "running":
            return f"attached {', '.join('#' + i for i in new)} to item {item.id}: they go with its start"
        session = self._session(item.session_id)
        rt = self._doer_rt(item.session_id)
        rt.kb_pending = list(dict.fromkeys([*rt.kb_pending, *new]))
        if now and session is not None:
            entries = self._kb_for(member_id, rt, [])
            if entries:
                text = self._render_for(member_id, "doer_kb.md.j2", kb=entries, item=item.id)
                if await session.steer(text):
                    return f"attached {', '.join('#' + i for i in new)} to item {item.id}: pushed into the running turn"
                rt.kb_sent -= {e["id"] for e in entries}
                rt.kb_pending = list(dict.fromkeys([*rt.kb_pending, *(e["id"] for e in entries)]))
        return f"attached {', '.join('#' + i for i in new)} to running item {item.id}: they reach the doer with its next prompt"

    @ui_exposed
    async def queue_hold(self, member_id: str, item_id: str, reason: str) -> str:
        """`mrgr queue hold <item> "<reason>"`: the item doesn't start until released."""
        reason = (reason or "").strip()
        if not reason:
            raise ValueError("say why it is held: mrgr queue hold <item> \"<reason>\"")
        item = self._item(member_id, item_id)
        if item.state == "running":
            raise ValueError(f"item {item.id} is running: wait for its result, or `mrgr queue remove` it")
        if item.state not in ("queued", "held"):
            raise ValueError(f"item {item.id} is already {item.state}")
        self._put_item(item.model_copy(update={"state": "held", "hold_reason": reason, "jump": False,
                                               "history": [*item.history, _entry("held", reason)]}))
        await self._save_queue()
        self._log(member_id, "queue_hold", item=item.id, task=item.task)
        return f"item {item.id} is held: {reason}"

    @ui_exposed
    async def queue_release(self, member_id: str, item_id: str, text: str, priority: Optional[int] = None,
                            brk: bool = False, files: Optional[list[str]] = None) -> str:
        """`mrgr queue release <item> "<reason or answer>" [--priority=N] [--break]`: the
        item may run again; the text goes to the doer with it."""
        text = (text or "").strip()
        item = self._item(member_id, item_id)
        if item.state != "held":
            raise ValueError(f"item {item.id} is not held (it is {item.state})")
        if item.task != GENERIC:
            self._refuse_paused(self._task(item.task))
        if not text:
            raise ValueError("the release needs its text: " + ("the answer to the doer's question" if item.blocked
                             else "why it is released / what changed") + ": mrgr queue release <item> \"<text>\"")
        attached = await self._item_files(member_id, files or [], have=len(item.files))
        update = {"state": "queued", "answer": text, "hold_reason": "", "resume_blocked": item.blocked,
                  "files": [*item.files, *attached],
                  "blocked": False, "jump": bool(brk), "history": [*item.history, _entry("released", text)]}
        if priority is not None:
            update["priority"] = int(priority)
        self._put_item(item.model_copy(update=update))
        await self._save_queue()
        self._log(member_id, "queue_release", item=item.id, task=item.task, chars=len(text), brk=bool(brk))
        if brk and await self._break_running(member_id, item.id):
            return f"released item {item.id}; it starts now (the running turn is stopped)"
        self._kick_doer(member_id)
        return f"released item {item.id}"

    @ui_exposed
    async def queue_remove(self, member_id: str, item_id: str) -> str:
        item = self._item(member_id, item_id)
        if item.state not in ("queued", "held", "running"):
            raise ValueError(f"item {item.id} is already {item.state}")
        running = item.state == "running"
        self._put_item(item.model_copy(update={"state": "removed", "finished_at": _now()}))
        await self._save_queue()
        self._log(member_id, "queue_remove", item=item.id, running=running)
        if running:
            session = self._session(item.session_id)
            if session is not None and session.is_streaming:
                await session.interrupt()  # its turn end starts the next item
            return f"removed item {item.id}; its running turn is stopped"
        return f"removed item {item.id}"

    @ui_exposed
    async def submit(self, session_id: str, text: str, blocked: bool = False,
                     files: Optional[list[str]] = None) -> str:
        """`mrgr submit` from a doer: the running item is done, its result goes to the talker.
        `--blocked`: it can't go on without an answer / access: the item is held with the
        doer's text, the talker gets the question, the doer takes the next item."""
        doer = self.doer_of_session(session_id)
        if doer is None:
            raise ValueError("`mrgr submit` is for doer sessions: this session is your talker "
                             "(add work with `mrgr queue add <task> \"…\"`)")
        member_id, task_id = doer
        item = self._running_item(session_id)
        if item is None:
            raise ValueError("no queue item is running in this session")
        text = (text or "").strip()
        if not text:
            raise ValueError("submit needs the result: mrgr submit \"<what was done, verified, what is left>\""
                             if not blocked else "say what you need: mrgr submit --blocked \"<question / missing access>\"")
        if task_id != GENERIC and not blocked:
            # The open resolve belongs to the task's folder: the item can't end in the middle of it.
            # `--blocked` may: the resolve stays open, the doer goes on with it in the same session
            # once the answer comes back.
            await self._refuse_while_resolving(next((t for t in self.tasks if t.id == task_id), None), "`mrgr submit`")
        files = list(dict.fromkeys(files or []))
        await self._check_member_files(member_id, files)  # the doer's own uploads only
        if blocked:
            await self._block_item(item, text, files)
            return f"item {item.id} is on hold until your talker answers; end your turn now"
        await self._finish_item(item, "done", text, files)
        return f"submitted item {item.id}" + (f" with {len(files)} file(s)" if files else "") + "; end your turn now"

    @ui_exposed
    async def generic_reset(self, member_id: str, by: str = "") -> str:
        """`mrgr task reset generic` (talker, doer, the user): clean folder + fresh doer session now;
        a running item goes back into the queue. The work runs after this call returns, so a doer
        resetting itself gets its answer before its process is closed."""
        mark = (GENERIC, member_id)  # the reset's own mark: no item starts until the folder is replaced
        if mark in self._doer_starting:
            return "the generic task is already being reset"

        async def put_back() -> tuple[Optional[AgentSession], Optional[QueueItem]]:
            sid = (self._doers.get(member_id) or {}).get(GENERIC)
            session, item = self._session(sid), self._running_item(sid) if sid else None
            if item is not None:
                self._put_item(item.model_copy(update={"state": "queued", "session_id": "", "started_at": ""}))
                await self._save_queue()
            return session, item

        self._doer_starting.add(mark)
        try:
            _, item = await put_back()
            self._log(member_id, "generic_reset_asked", by=by or member_id, item=item.id if item else "")
        except BaseException:
            self._doer_starting.discard(mark)
            self._kick_doer(member_id)
            raise

        async def later() -> None:
            gave_up, waited = False, 0.0
            try:
                await asyncio.sleep(0.5)
                while member_id in self._doer_starting:  # an item was just starting: let it finish that
                    if waited >= RESET_START_WAIT:
                        gave_up = True
                        raise TimeoutError(f"an item is still starting after {RESET_START_WAIT} s")
                    await asyncio.sleep(0.1)
                    waited += 0.1
                session, _ = await put_back()  # also an item that started meanwhile
                if session is not None:
                    if session.is_streaming:
                        await session.interrupt()
                    await session.stop_engine()
                    rt = self._doer_rt(session.id)
                    rt.folder_clean = True
                    rt.fresh_next = True  # its next item: a fresh session (not resumed)
                await self._reset_generic_folder(member_id)
            except Exception:
                logger.warning("team: generic reset of %s failed", member_id, exc_info=True)
            finally:
                self._doer_starting.discard(mark)
            self._kick_doer(member_id)
            if gave_up:
                await self._add(sender=SYSTEM, recipient=member_id, kind="task_event", task=GENERIC, text=(
                    f"The generic task was not reset: an item was still starting after {RESET_START_WAIT} s. "
                    "Its folder is unchanged. Try again with `mrgr task reset generic`."))
                self._kick(member_id)

        self.create_task(later())
        return ("the generic task is being reset: clean folder at the current branch, fresh doer session"
                + (f"; item {item.id} goes back into the queue" if item else ""))

    # -- state ---------------------------------------------------------------------------

    def _doer_rt(self, session_id: str) -> _DoerRuntime:
        rt = self._doer_runtime.get(session_id)
        if rt is None:
            rt = self._doer_runtime[session_id] = _DoerRuntime()
        return rt

    # -- internals -------------------------------------------------------------------------

    async def _doer_task(self, member_id: str, task_id: str):
        """The task a doer of the member may work on; an unheld task is taken (like task start)."""
        if task_id == GENERIC:
            return self._generic_task(member_id)
        task = self._task(task_id)
        if task.closed:
            raise ValueError(f"task {task_id} is closed")
        if task.delivered and not self._returned(task):
            raise ValueError(f"task {task_id} is delivered and waits for the user's review")
        self._refuse_paused(task)
        if task.holder and task.holder != member_id:
            raise ValueError(f"task {task_id} is held by {self._name(task.holder)}: ask them to transfer it to you")
        if task.holder != member_id:
            task = await self._hold(member_id, task)
        return task

    def _doer_files(self, item: QueueItem, folder: str) -> list[dict]:
        """Read-only copies of the item's files in the doer's task folder, `inbox/<item-id>/`
        (an `inbox/.gitignore` of `*` keeps them out of handed-in changes); template rows.
        Blocking (file copies)."""
        if not item.files or not folder:
            return []
        from agent.app import attachments as attachments_store
        from agent.app.agent.agent_session import PromptFile
        from .tasks import _ignore_inbox
        if not _ignore_inbox(folder):
            return []
        store, out = self._attachments(), []
        for a in item.files:
            try:
                path = store.deliver(a, folder, item.id)
            except (OSError, ValueError):
                logger.warning("team: copying attachment %s for item %s failed", a.id, item.id, exc_info=True)
                continue
            out.append(PromptFile(attachment=a, path=path))
        return attachments_store.prompt_file_list(out, set())

    def _doer_busy(self, member_id: str) -> bool:
        for sid in (self._doers.get(member_id) or {}).values():
            session = self._session(sid)
            if session is not None and session.is_streaming:
                return True
        return any(i.member == member_id and i.state == "running" for i in self.queue)

    async def _doer_session(self, pm: "ProjectMember", task) -> tuple[AgentSession, bool]:
        """The doer session of (member, task) and whether it is fresh (needs the seed) or continues
        its context. The one place that decides continue vs fresh: its process if it
        still runs, else a new process that resumes the session (ACP session/resume of the harness's
        transcript in the agent's home). Fresh (a new ACP session) when
        idle over the limit, rotated, reset, moved, its agent changed, or the resume failed."""
        member_id = pm.member_id
        await self._get_container()  # before _worktree_path: it reads the repository's state
        folder = self._worktree_path(task)
        if not folder and task.id != GENERIC:  # the generic folder is made below
            raise RuntimeError(f"task {task.id} has no folder")
        sid = (self._doers.get(member_id) or {}).get(task.id)
        session = self._session(sid)
        missing = not os.path.isdir(folder)
        if missing and task.id != GENERIC:
            # Its folder went missing: made anew on its last handed-in change before the doer runs in it.
            await self._doer_worktree(await self._get_container(), member_id, task.id)
            self._log(member_id, "doer_folder_recreated", task=task.id, path=folder)
        if session is None:
            if task.id == GENERIC:
                task = await self._reset_generic_folder(member_id)
                folder = self._worktree_path(task)
            session = await self._new_doer_session(pm, task, folder)
            await session._get_infra_session()
            return session, True
        rt = self._doer_rt(session.id)
        if missing and task.id == GENERIC:
            rt.fresh_next, rt.folder_clean = True, False  # a fresh start makes a new generic folder at the branch
            self._log(member_id, "doer_folder_missing", task=task.id, path=folder)
        cm = self._catalog_member(member_id)
        if session.cwd != folder:  # a new folder (the generic task reset, a task from before fixed folders)
            reason = "folder"
        elif cm.backend and cm.backend != session.tab_settings.backend:
            reason = "agent changed"
        elif not session._acp_session_id:
            reason = "no session"
        else:
            reason = self._doer_stale(session, rt)
        if not reason:
            if session._infra_session is not None and session._engine_generation == rt.seeded_generation and not missing:
                return session, False  # its process still runs (e.g. items one after another)
            self._apply_doer_settings(pm, session)
            if session._infra_session is None or not session._resumed or missing:
                # A new process resumes its ACP session (a recreated folder: the old process still sat in the lost one).
                await session.restart_engine()
            try:
                await session._get_infra_session()
            except Exception:
                logger.info("team: resuming doer %s failed", session.id, exc_info=True)
            if session._infra_session is not None and session._resumed:
                rt.seeded_generation = session._engine_generation
                self._log(member_id, "doer_resumed", task=task.id, session_id=session.id,
                          acp_session=session._acp_session_id)
                return session, False
            reason = "resume failed"
        await session.stop_engine()
        rt.fresh_next = False
        session._acp_session_id = None  # the next process starts a new ACP session
        if task.id == GENERIC:
            # Every fresh generic doer starts on a clean folder at the current branch.
            if rt.folder_clean and session.cwd == folder:
                rt.folder_clean = False
            else:
                task = await self._reset_generic_folder(member_id)
                folder = self._worktree_path(task)
        session.cwd = folder
        self._apply_doer_settings(pm, session)
        await session._persist()
        await session.restart_engine()
        await session._get_infra_session()
        self._log(member_id, "doer_fresh", task=task.id, session_id=session.id, reason=reason)
        return session, True

    def _doer_stale(self, session: AgentSession, rt: _DoerRuntime) -> str:
        """Why the doer session can't continue its context ("" = it can, in its process or resumed)."""
        if rt.fresh_next:
            return "rotation"
        ttl = self._setting("idle_restart_minutes", session.member_id) * 60
        idle = self._doer_idle_seconds(session, rt)
        if ttl and (idle is None or idle > ttl):
            return "idle"
        return ""

    def _doer_idle_seconds(self, session: AgentSession, rt: _DoerRuntime) -> Optional[float]:
        """Seconds since the doer's last turn ended; after an agent restart: since its last item
        ended, was blocked or broken, else started (None: unknown)."""
        if rt.idle_since is not None:
            return asyncio.get_running_loop().time() - rt.idle_since
        ended = max((at for i in self.queue if i.session_id == session.id
                     for at in (i.started_at, i.finished_at, i.interrupted_at,
                                *(h.get("at", "") for h in i.history if h.get("event") == "blocked"))), default="")
        try:
            return (datetime.now(timezone.utc) - datetime.fromisoformat(ended)).total_seconds() if ended else None
        except ValueError:
            return None

    def _doer_others(self, session: AgentSession, task) -> list[str]:
        """Names of the other members who held the task since the doer's last item started, in order."""
        since = max((i.started_at for i in self.queue if i.session_id == session.id), default="")
        return [self._name(a) for a in dict.fromkeys(
            e.actor for e in task.history
            if e.event in ("started", "transferred") and e.at > since and e.actor != session.member_id)]

    async def _doer_worktree(self, container, member_id: str, task_id: str):
        """The worktree the doer of (member, task) works in: its task's, in container."""
        task = self._generic_task(member_id) if task_id == GENERIC else self._task(task_id)
        if not task.worktree:
            raise ValueError(f"task {task_id} has no worktree yet")
        return await container.repo.task_worktree(task.worktree, task.id, self._name(member_id), hand_in=task_id != GENERIC)

    def _doer_context(self, member_id: str, task_id: str) -> dict:
        task = (self._generic_task(member_id) if task_id == GENERIC
                else next((t for t in self.tasks if t.id == task_id), None))
        return {"name": self._name(member_id), "doer": True, "generic": task_id == GENERIC,
                "active": {"id": task_id, "title": task.title if task else "",
                           "path": self._worktree_path(task) if task else ""},
                "held": []}

    def _doer_context_size(self, session: AgentSession, rt: _DoerRuntime, member_id: str) -> dict:
        engine = session._infra_session
        used, window = (getattr(engine, "context_usage", None) if engine is not None else None) or (0, 0)
        rotate_at = self._setting("rotate_tokens", member_id) * 1000
        rotate_percent = self._setting("rotate_percent", member_id)
        if window > 0:
            return {"context_tokens": used, "context_source": "reported",
                    "rotate_at": min(rotate_at, window * rotate_percent // 100)}
        chars = sum(len(e.sent or e.content or "") + (e.tool_output_chars or len(e.tool_output or ""))
                    for e in session.all_items[rt.seed_index:])
        return {"context_tokens": chars // 4, "context_source": "estimate", "rotate_at": rotate_at}

    def _doer_working(self, member_id: str, task_id: str) -> bool:
        """The member's doer of the task is in a turn, or has an item of it running."""
        sid = (self._doers.get(member_id) or {}).get(task_id)
        session = self._session(sid)
        return session is not None and (session.is_streaming or self._running_item(session.id) is not None)

    async def _load_queue(self) -> None:
        data = await asyncio.to_thread(storage.read_json, os.path.join(self._root, "queue.json"), [])
        items = []
        for d in data or []:
            try:
                item = QueueItem(**d)
            except Exception:
                continue
            if item.state == "running":
                item = item.model_copy(update={"state": "queued"})  # its process is gone: it starts again
                self._doer_rt(item.session_id).idle_since = asyncio.get_running_loop().time()  # it worked until now
            items.append(item)
        self.queue = items

    async def _save_queue(self) -> None:
        finished = [i for i in self.queue if i.state in FINISHED]
        if len(finished) > KEEP_FINISHED:
            drop = {i.id for i in finished[:-KEEP_FINISHED]}
            self.queue = [i for i in self.queue if i.id not in drop]
        if not self._root:
            return
        await asyncio.to_thread(storage.write_json, os.path.join(self._root, "queue.json"),
                                [i.model_dump() for i in self.queue])

    def _put_item(self, item: QueueItem) -> None:
        """Items are values: replace them so the change reaches the UI."""
        self.queue = [item if i.id == item.id else i for i in self.queue]
        # The member's doer_task: the task of its running item (member state counts the doer).
        running = next((i.task for i in self.queue if i.member == item.member and i.state == "running"), None)
        pm = next((m for m in self.members if m.member_id == item.member), None)
        if pm is not None and pm.doer_task != running:
            pm.doer_task = running

    def _item(self, member_id: str, item_id: str) -> QueueItem:
        key = (item_id or "").strip().lstrip("#")
        for i in self.queue:
            if i.id == key and i.member == member_id:
                return i
        raise ValueError(f"no queue item {item_id!r} of yours (see `mrgr queue list`)")

    async def _item_files(self, member_id: str, files: list[str], have: int = 0) -> list[Attachment]:
        """The talker's files for an item (`queue add|release --file`): checked like `msg send
        --file` (its own uploads or files of its messages), uploads stored under a new key."""
        files = list(dict.fromkeys(files))
        if not files:
            return []
        from agent.app import attachments as attachments_store
        attachments_store.check_count(have + len(files))
        await self._check_member_files(member_id, files)
        return await asyncio.to_thread(self._attachments().attach, files, uuid.uuid4().hex[:12])

    def _restore_doers(self) -> None:
        """At team restore: hook the doer sessions that still exist, forget the others."""
        for member_id, tasks in list(self._doers.items()):
            for task_id, sid in list(tasks.items()):
                session = self._session(sid)
                if session is None:
                    tasks.pop(task_id, None)
                    continue
                if session.member_kind != "doer":
                    session.member_kind = "doer"
                    self.create_task(session._persist())
                self._attach_doer(member_id, task_id, session)
        for member_id in {i.member for i in self.queue if i.state == "queued"}:
            self._kick_doer(member_id)

    def _kb_ids(self, member_id: str, ids: list[str]) -> list[str]:
        out = []
        for raw in ids:
            for part in str(raw).replace(",", " ").split():
                out.append(self._kb_entry(member_id, part).id)  # raises for an unknown id
        return list(dict.fromkeys(out))

    def _kb_for(self, member_id: str, rt: _DoerRuntime, item_ids: list[str]) -> list[dict]:
        """KB entries for the doer's next prompt: pinned ones, the item's, those attached while it
        ran, minus what this session already got (each entry is sent to a session once)."""
        pinned = [e.id for e in self._kb_of(member_id) if e.pinned]
        want = [i for i in dict.fromkeys([*pinned, *item_ids, *rt.kb_pending]) if i not in rt.kb_sent]
        rt.kb_pending = []
        entries = []
        for i in want:
            try:
                entries.append(self.kb_info(self._kb_entry(member_id, i)))
            except ValueError:
                continue  # removed meanwhile
        rt.kb_sent |= {e["id"] for e in entries}
        if entries:
            self._count(member_id, "kb_sent", len(entries))
        return entries

    def _follow_up(self, member_id: str, task_id: str) -> bool:
        """A new item on a task right after its doer submitted, with the session still warm: the
        talker asks that doer more about its work (counted)."""
        mine = [i for i in self.queue if i.member == member_id and i.task == task_id]
        if not mine or mine[-1].state != "done":
            return False
        return not self.doer_cold(member_id, task_id)

    def _count(self, member_id: str, key: str, n: int = 1) -> None:
        stats = dict(self.doer_stats.get(member_id) or {})
        stats[key] = stats.get(key, 0) + n
        self.doer_stats = {**self.doer_stats, member_id: stats}
        self.create_task(self._persist())

    @staticmethod
    def _rank(item: QueueItem, added: int) -> tuple:
        return (not item.jump, -item.priority, added)

    def _waits_for_task(self, item: QueueItem) -> str:
        """Why a queued item can't start: its task is not in the list ("" when it is)."""
        if item.state != "queued" or item.task == GENERIC or any(t.id == item.task for t in self.tasks):
            return ""
        return "its task is not in the list of tasks (see the agent log): it starts when the task is back"

    def _next_item(self, member_id: str) -> Optional[QueueItem]:
        """The item the doer takes next: a --break item first, then by priority, then as added.
        Items of a paused task wait in the queue until it is resumed, those of a task that is not
        in the list (its file can't be read) until it is back."""
        paused = {t.id for t in self.tasks if t.paused}
        for i in self.queue:
            if i.member == member_id and self._waits_for_task(i) and i.id not in self._taskless_items:
                self._taskless_items.add(i.id)
                logger.error("team: queue item %s waits: its task %s is not in the list of tasks", i.id, i.task)
        queued = [(n, i) for n, i in enumerate(self.queue)
                  if i.member == member_id and i.state == "queued" and i.task not in paused and not self._waits_for_task(i)]
        return min(queued, key=lambda p: self._rank(p[1], p[0]))[1] if queued else None

    async def _break_running(self, member_id: str, by_item: str) -> bool:
        """Stop the doer's running item: it goes back into the queue with its own
        priority and continues later where it was; the --break item is taken first."""
        running = next((i for i in self.queue if i.member == member_id and i.state == "running"), None)
        if running is None:
            return False
        self._put_item(running.model_copy(update={"state": "queued", "interrupted_at": _now(),
                                                  "breaks": running.breaks + 1}))
        await self._save_queue()
        self._log(member_id, "queue_break", item=running.id, by_item=by_item, task=running.task)
        session = self._session(running.session_id)
        if session is not None and session.is_streaming:
            await session.interrupt()  # its turn end starts the next item
        return True

    def _running_item(self, session_id: str) -> Optional[QueueItem]:
        return next((i for i in self.queue if i.state == "running" and i.session_id == session_id), None)

    async def _finish_item(self, item: QueueItem, state: str, result: str,
                           files: Optional[list[str]] = None) -> None:
        self._put_item(item.model_copy(update={"state": state, "result": result, "finished_at": _now()}))
        await self._save_queue()
        self._log(item.member, "queue_" + state, item=item.id, task=item.task, chars=len(result))
        if state == "done":
            self._count(item.member, "done")
        how = {"done": "submitted", "failed": "failed"}.get(state, state)
        text = f"Doer item {item.id} {how}.\nInstruction: {item.instruction}\n\nResult:\n{result}"
        await self._add(sender=SYSTEM, recipient=item.member, text=text, kind="task_event",
                        task=item.task, event="submitted", files=files)
        self._kick(item.member)

    async def _block_item(self, item: QueueItem, text: str, files: Optional[list[str]] = None) -> None:
        self._put_item(item.model_copy(update={"state": "held", "blocked": True, "hold_reason": text, "question": text,
                                               "history": [*item.history, _entry("blocked", text)]}))
        await self._save_queue()
        self._log(item.member, "queue_blocked", item=item.id, task=item.task, chars=len(text))
        self._count(item.member, "blocked")
        msg = (f"Doer item {item.id} is blocked: it is on hold until you release it.\nInstruction: {item.instruction}\n\n"
               f"The doer needs:\n{text}\n\nAnswer with `mrgr queue release {item.id} \"<answer>\"` "
               f"(it continues in the same doer session), or `mrgr queue remove {item.id}`.")
        await self._add(sender=SYSTEM, recipient=item.member, text=msg, kind="task_event",
                        task=item.task, event="blocked", files=files)
        self._kick(item.member)

    def _kick_doer(self, member_id: str) -> None:
        self.create_task(self._run_doer(member_id))

    async def _run_doer(self, member_id: str) -> None:
        """Start the member's next item, unless its doer works (one doer at a time)."""
        if member_id in self._doer_starting:
            return
        try:
            pm = self._member(member_id)
        except ValueError:
            return
        if not pm.on or self._doer_busy(member_id) or (GENERIC, member_id) in self._doer_starting:
            return
        item = self._next_item(member_id)
        if item is None:
            return
        self._doer_starting.add(member_id)
        try:
            try:
                task = await self._doer_task(member_id, item.task)
                session, fresh = await self._doer_session(pm, task)
            except Exception as e:
                logger.warning("team: doer of %s for %s failed to start", member_id, item.task, exc_info=True)
                await self._finish_item(item, "failed", f"the doer could not start: {e}")
                self._kick_doer(member_id)
                return
            if (self._next_item(member_id) or item).id != item.id or self._item(member_id, item.id).state != "queued":
                # A break / priority change / removal came while the session started: pick again.
                self._kick_doer(member_id)
                return
            item = self._item(member_id, item.id)
            rt = self._doer_rt(session.id)
            rt.reminders = 0
            rt.item = item.id
            task = self._generic_task(member_id) if task.id == GENERIC else self._task(task.id)  # its note now
            # The task note: in every seed; on a continued session only when it changed
            # since this session last got (or wrote) it. The latest comments: seed only.
            note_changed = bool(task.note_at) and task.note_at != rt.note_seen
            comments, older = self._last_comments(task, member_id) if fresh and task.id != GENERIC else ([], 0)
            ctx = {"member": self._ctx(pm)["member"], "task": {"id": task.id, "title": task.title,
                                                               "description": task.description if fresh else ""},
                   "note": task.note if (fresh or note_changed) else "", "note_at": task.note_at,
                   "note_by": self._party_name(task.note_by) if task.note_by else "",
                   "comments": comments, "older_comments": older,
                   "note_limit": self._setting("task_note_tokens", member_id),
                   "folder": session.cwd, "instruction": item.instruction, "item": item.id,
                   "others": [] if fresh or task.id == GENERIC else self._doer_others(session, task),
                   "generic": task.id == GENERIC,
                   "marked_vaults": any(v.agents_allowed for v in self._project.vaults.values()),
                   "deploy_envs": sorted(e.name for e in self._project.deployment.envs.values()
                                         if e.allows_worktree_deploy),
                   "manage_envs": sorted(e.name for e in self._project.deployment.envs.values()
                                         if e.allows_agent_manage_explicitly)}
            used: list[str] = []
            # Fresh: the seed with the item's own instruction (also for a broken item whose session
            # went cold); a continued broken item gets the short "interrupted" prompt.
            # A released item: its answer goes with it. Blocked before and its session still
            # warm: only the answer goes in (doer_released); cold: the seed with instruction,
            # question and answer; held by the talker before it ran: with the instruction.
            if fresh:
                rt.kb_sent = set()
            ctx["kb"] = self._kb_for(member_id, rt, item.kb)
            ctx["files"] = await asyncio.to_thread(self._doer_files, item, session.cwd)
            ctx["release"] = ({"answer": item.answer, "question": item.question if item.resume_blocked else ""}
                              if item.answer else None)
            template = ("doer_seed.md.j2" if fresh else
                        "doer_interrupted.md.j2" if item.interrupted_at else
                        "doer_released.md.j2" if item.resume_blocked else "doer_item.md.j2")
            text = self._render_for(member_id, template, used=used, interrupted_at=item.interrupted_at, **ctx)
            rt.note_seen = task.note_at
            if fresh:
                rt.seeded_generation = session._engine_generation
                rt.seed_index = len(session.all_items)
                rt.fresh_next = False
            item = item.model_copy(update={"state": "running", "started_at": _now(), "session_id": session.id,
                                           "fresh": fresh, "jump": False, "interrupted_at": "", "answer": "",
                                           "resume_blocked": False})
            self._put_item(item)
            await self._save_queue()
            self._log(member_id, "doer_start", item=item.id, task=task.id, session_id=session.id, fresh=fresh,
                      resumed=template == "doer_interrupted.md.j2", chars=len(text),
                      templates=self._template_versions(member_id, used))
            await self._close_paused(member_id, keep=session.id)
            try:
                await session._start_prompt(text, None, [], None, title=f"Item {item.id}: {_short(item.instruction)}")
                if self._item(member_id, item.id).state != "running" and session.is_streaming:
                    await session.interrupt()  # broken / removed while its prompt was being sent
            except Exception as e:
                await self._finish_item(item, "failed", f"the doer turn could not start: {e}")
                self._kick_doer(member_id)
        finally:
            self._doer_starting.discard(member_id)

    async def _new_doer_session(self, pm: "ProjectMember", task, folder: str) -> AgentSession:
        cm = self._catalog_member(pm.member_id)
        if not cm.backend:
            raise RuntimeError(f"{pm.name} has no agent chosen (Settings → Teams)")
        container = await self._get_container()
        branch = self.branch or container.workspace.name
        session_id = str(uuid.uuid4())
        project = self._project
        session = AgentSession(
            id=session_id, name=f"{pm.name} · {task.id}", cwd=folder, workspace=branch, member_id=pm.member_id,
            member_kind="doer",
            tab_settings=TabSettings(backend=cm.backend, model=cm.doer_model or cm.model,
                                     effort=cm.doer_effort or cm.effort),
            storage_session=project._storage.create_session(session_id), project=project.location,
        )
        await session._persist()
        project.agent_sessions = [*project.agent_sessions, session]
        self._doers.setdefault(pm.member_id, {})[task.id] = session_id
        self._attach_doer(pm.member_id, task.id, session)
        await self._persist()
        session.start_in_background()
        self._log(pm.member_id, "doer_created", task=task.id, session_id=session_id)
        return session

    def _apply_doer_settings(self, pm: "ProjectMember", session: AgentSession) -> None:
        cm = self._catalog_member(pm.member_id)
        if not cm.backend:
            return
        want = (cm.backend, cm.doer_model or cm.model, cm.doer_effort or cm.effort)
        ts = session.tab_settings
        if want != (ts.backend, ts.model, ts.effort):
            session.tab_settings = ts.model_copy(update={"backend": want[0], "model": want[1], "effort": want[2]})

    def _attach_doer(self, member_id: str, task_id: str, session: AgentSession) -> None:
        session._container_getter = self._get_container
        session._worktree_getter = lambda container, mid=member_id, tid=task_id: self._doer_worktree(container, mid, tid)
        session._turn_end_hook = self._on_doer_turn_end
        session._member_context = lambda mid=member_id, tid=task_id: self._doer_context(mid, tid)
        session._member_memory_hook = lambda info, mid=member_id: self._on_member_memory(mid, info)

    async def _on_doer_turn_end(self, session: AgentSession, prompt, stop_reason, failure, interrupted) -> None:
        doer = self.doer_of_session(session.id)
        if doer is None:
            return
        member_id, task_id = doer
        rt = self._doer_rt(session.id)
        rt.idle_since = asyncio.get_running_loop().time()
        await self._record_doer_usage(member_id, task_id, session, prompt, rt)
        await self._budget_check()
        size = self._doer_context_size(session, rt, member_id)
        self._log(member_id, "doer_turn_end", task=task_id, session_id=session.id, stop_reason=stop_reason or "",
                  interrupted=bool(interrupted), **size)
        if size["context_tokens"] > size["rotate_at"]:
            rt.fresh_next = True  # rotation: its next item starts a fresh session with the seed
            self._log(member_id, "doer_rotate_due", task=task_id, session_id=session.id)
        item = self._running_item(session.id)
        if item is not None:
            if failure:
                await self._finish_item(item, "failed", f"the doer turn failed: {failure}")
            elif interrupted:
                # Stopped by someone else than `queue remove` (e.g. the user): the talker hears it.
                await self._finish_item(item, "failed", "the doer turn was stopped before `mrgr submit`"
                                        + (f"; its last text: {_short(self._final_text(prompt), 1500)}"
                                           if self._final_text(prompt) else ""))
            elif rt.reminders < SUBMIT_REMINDERS:
                rt.reminders += 1
                text = self._render_for(member_id, "doer_submit_reminder.md.j2", item=item.id,
                                        instruction=item.instruction, kb=self._kb_for(member_id, rt, []))
                self._log(member_id, "doer_submit_reminder", item=item.id, attempt=rt.reminders)
                try:
                    await session._start_prompt(text, None, [], None, title="Submit reminder")
                    return
                except Exception:
                    logger.warning("team: submit reminder for %s failed", member_id, exc_info=True)
            else:
                final = self._final_text(prompt)
                await self._finish_item(item, "done", "(ended without `mrgr submit`) " + (final or "no final text"))
        if self._running_item(session.id) is None:
            rt.item = ""  # later turns of this session (self-started) work for no item
        if self._running_item(session.id) is None and not any(
                i.member == member_id and i.task == task_id and i.state == "queued" for i in self.queue):
            # Paused: its process goes; the next item on the task resumes the session (_doer_session).
            self.create_task(self._close_doer_process(member_id, session, "paused"))
        self._kick_doer(member_id)

    async def _record_doer_usage(self, member_id: str, task_id: str, session: AgentSession, prompt,
                                 rt: _DoerRuntime) -> None:
        try:
            events = getattr(prompt, "events", None) or []
            done = next((e for e in reversed(events) if e.type == PromptEventType.DONE), None)
            usage = getattr(done, "usage", None) if done is not None else None
            out_chars = sum(len(e.content or "") for e in events if e.type == PromptEventType.TEXT)
            in_chars = len(getattr(prompt, "sent", None) or getattr(prompt, "text", "") or "")
            record = turn_record(_now(), member_id, task_id, member_id, usage, (in_chars // 4, out_chars // 4),
                                 context=turn_context(session._infra_session, done))
            record["kind"] = "doer"
            record["item"] = rt.item
            await self._store_usage(record)
        except Exception:
            logger.warning("team: doer usage record for %s failed", member_id, exc_info=True)

    # -- the generic task ------------ -----------------------------------------------------

    def _generic_task(self, member_id: str):
        """The member's generic task: a task object of its own (not in `tasks`, so not on the board)."""
        from .tasks import TeamTask
        note = self._generic_notes.get(member_id) or {}
        return TeamTask(id=GENERIC, title="Generic: small work, no delivery", owner=member_id, holder=member_id,
                        worktree=self._generic.get(member_id), note=note.get("note") or "",
                        note_at=note.get("at") or "", note_by=note.get("by") or "")

    def _note_seen(self, session_id: str, note_at: str) -> None:
        if self.doer_of_session(session_id) is not None:
            self._doer_rt(session_id).note_seen = note_at

    async def _reset_generic_folder(self, member_id: str):
        """Drop the generic folder with everything in it and make it anew at the current branch.
        Only while its doer has no process (nothing runs in the folder)."""
        container = await self._get_container()
        old = self._generic.get(member_id)
        if old:
            path = container.repo.task_folder(old)
            try:
                await container.repo.discard_task_worktree(old)
            except Exception:
                logger.warning("team: dropping the generic worktree %s of %s failed", old, member_id, exc_info=True)
            if os.path.isdir(path):
                await asyncio.to_thread(shutil.rmtree, path, True)  # its DROPPED.txt: nothing runs in it
        wt_id = f"g{uuid.uuid4().hex[:15]}"
        await container.repo.create_task_worktree(self.branch or container.workspace.name, wt_id)
        self._generic[member_id] = wt_id
        await self._persist()
        self._log(member_id, "generic_reset", worktree=wt_id, dropped=old or "")
        return self._generic_task(member_id)

    # -- paused processes ------------------------------------------------------------------

    async def _close_paused(self, member_id: str, keep: str) -> None:
        """One doer process per member: the others' paused processes are closed (their sessions are
        resumed in a new process when their task gets an item again)."""
        for sid in (self._doers.get(member_id) or {}).values():
            session = self._session(sid)
            if sid == keep or session is None or session.is_streaming or session._infra_session is None:
                continue
            await self._close_doer_process(member_id, session, "other doer")

    async def _close_doer_process(self, member_id: str, session: AgentSession, reason: str) -> None:
        if reason == "paused" and (session.is_streaming or self._running_item(session.id) is not None
                                   or member_id in self._doer_starting or (GENERIC, member_id) in self._doer_starting):
            return  # it got work meanwhile, or a reset closes it
        try:
            await session.stop_engine()
        except Exception:
            logger.warning("team: closing doer process %s failed", session.id, exc_info=True)
            return
        self._log(member_id, "doer_closed", session_id=session.id, reason=reason)

    async def _release_doer(self, member_id: str, task_id: str) -> None:
        """The member stops holding the task (a transfer): its doer's process for it goes now, so
        its jail no longer mounts the task's folder, where the next holder works. When the task comes
        back, the session continues by the usual rules (_doer_session); its next prompt says who
        had the task meanwhile."""
        session = self._session((self._doers.get(member_id) or {}).get(task_id))
        if session is None:
            return
        await self._close_doer_process(member_id, session, "transferred")

    async def _stop_doers(self, member_id: str) -> None:
        """The member stops working here: its doers stop, their items wait in the queue."""
        for sid in list((self._doers.pop(member_id, None) or {}).values()):
            self._doer_runtime.pop(sid, None)
            session = self._session(sid)
            if session is None:
                continue
            item = self._running_item(sid)
            if item is not None:
                self._put_item(item.model_copy(update={"state": "queued", "session_id": ""}))
            try:
                if session.is_streaming:
                    await session.interrupt()
                await self._project.destroy_agent_session(session.id)
            except Exception:
                logger.warning("team: stopping doer session %s failed", sid, exc_info=True)
        await self._save_queue()


def _short(text: str, limit: int = 80) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"
