"""The team of one project: which team works here, its members' sessions, the inbox and the
scheduler that prompts members between their turns (team PoC)."""
from __future__ import annotations

import asyncio
import copy
import hashlib
import heapq
import itertools
import json
import logging
import os
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Iterator, Optional

from pydantic import BaseModel, Field, PrivateAttr

from common import Observable, mask_url_credentials
from agent.app.agent import prompts
from agent.app.agent.agent_session import AgentSession, PromptFile, TabSettings
from agent.app.agent.find_text import find_text
from agent.app.agent.history_store import WINDOW
from agent.shared.types import Attachment, ContextRef, ContextRefType, IncomingItem, PromptEventType
from agent.app import attachments as attachments_store
from . import message_log, note_log, note_sections, project_links as project_links_module, settings_decl, storage
from .catalog import TeamCatalog
from .project_links import LinkableProject, ProjectLink, contact_of, linkable_project
from .knowledge import KbChange, KbEntry, KnowledgeOps
from .knowledge_import import KnowledgeImportOps
from .reminders import Reminder, ReminderChange, ReminderOps, item_event
from .tasks import TaskOps, TeamTask
from .doers import DoerOps, QueueItem
from .timers import TimerOps
from .telegram import TG, TelegramOps, is_human, tg_emoji
from .project_messages import PROJECT, ProjectMessageOps, is_project, project_names, quoted
from .questions import AnswerTo, Question, QuestionOps, checked_text
from .budget import TEAM, TEAM_CACHED, TEAM_NON_CACHED, Budget, BudgetStatus, paused, status as budget_status
from .usage import TeamUsage, turn_context, turn_record
from agent.shared.exposure import ui_exposed

if TYPE_CHECKING:
    from agent.app.project import Project
    from agent.app.session import Session

logger = logging.getLogger(__name__)

USER = "user"
SYSTEM = "mrgr"
ACK_EMOJI = "✅"  # a silent `msg ack` of a person's message shows them this
# Messages kept on disk (messages.jsonl is compacted to this past twice as many lines).
_MAX_MESSAGES = 5000
# The UI gets only the last CHAT_SHOWN messages of each member chat.
CHAT_SHOWN = 25
# In memory: per member the last _TAIL messages of its chat with the user and of its own
# conversation (sent or got), plus every open message (message_log.is_open).
_TAIL = 50
_MAX_PINS = 50  # pinned messages of one member chat
_PIN_CHARS = 200  # of its text, in a pin
_SEED_QUESTIONS = 10  # open questions named in a talker's seed


def in_member_chat(m: "TeamMessage", member_id: str) -> bool:
    """Whether the message shows in the user's chat with this member (direct messages both ways,
    system messages about it, Telegram people and linked projects talking to it). Task events and review copies are
    not shown there, whoever sent them: the member still gets them."""
    if m.kind in ("task_event", "review"):
        return False
    return ((m.sender == USER and m.recipient == member_id) or (m.sender == member_id and m.recipient == USER)
            or (m.sender == SYSTEM and member_id in m.about)
            or (m.sender.startswith((TG, PROJECT)) and m.recipient == member_id)
            or (m.sender == member_id and m.recipient.startswith((TG, PROJECT))))


def _pin_text(m: "TeamMessage") -> str:
    """The beginning of the message; without text the name of its first file or shared context."""
    names = [m.text, *(a.name for a in m.attachments), *(os.path.basename(p.rstrip("/")) for p in m.context_files),
             *(r.label for r in m.context_refs)]
    return next((t.strip()[:_PIN_CHARS] for t in names if t and t.strip()), "Message")


def _load_pins(saved: Any) -> dict[str, list["Pin"]]:
    """The saved pins per member, by number; damaged ones are left out."""
    out: dict[str, list[Pin]] = {}
    for member_id, pins in (saved.items() if isinstance(saved, dict) else ()):
        good: dict[int, Pin] = {}
        for p in (pins if isinstance(pins, list) else ()):
            try:
                pin = Pin.model_validate(p)
            except ValueError:
                continue
            good[pin.n] = pin
        if good:
            out[member_id] = [good[n] for n in sorted(good)]
    return out


def _is_member(party: str) -> bool:
    return party != SYSTEM and not is_human(party) and not is_project(party)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cap(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + " …"


def _log_failed_write(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception():
        logger.error("team: messages not saved", exc_info=task.exception())


def _emoji(text: str) -> str:
    """A reaction: one emoji (sequences, flags, keycaps like 1️⃣ included), never a word like ok."""
    text = (text or "").strip()
    keycap = len(text) > 1 and text[0] in "0123456789#*" and text[1] in "\ufe0f\u20e3"
    if (not text or len(text) > 16 or any(c.isspace() for c in text)
            or any(c.isascii() or c.isalnum() for c in (text[1:] if keycap else text))):
        raise ValueError(f"a reaction is one emoji, not {text!r}")
    return text


def _member_path(path: str, folder: str) -> str:
    """A file the user shared, as a member can read it: its jail shows only its own folder, which
    holds the same repository, so a path in another checkout becomes the same file in `folder`."""
    if not folder or not os.path.isabs(path) or path == folder or path.startswith(folder.rstrip("/") + "/"):
        return path
    root = os.path.dirname(path)
    while root != os.path.dirname(root):
        if any(os.path.isdir(os.path.join(root, d)) for d in (".jj", ".git")):
            return os.path.join(folder, os.path.relpath(path, root))
        root = os.path.dirname(root)
    return path


def _catalog() -> TeamCatalog:
    from . import catalog as catalog_module
    return catalog_module.team_catalog


def _links() -> project_links_module.ProjectLinks:
    return project_links_module.project_links


class TeamSettings(BaseModel):
    """The team's settings in this project (level "project" in settings_decl.py). The Sessions
    settings live with the team (catalog); values saved here before are ignored (no migration)."""
    rounds_limit: int = 6         # messages between two members without a message from the user
    idle_alert_seconds: int = 600  # idle holding others' tasks this long: their owners hear
    budget: Budget = Field(default_factory=Budget)  # daily token limits + warning threshold (budget.py)


class Reaction(BaseModel):
    by: str                       # "user" or a member id (like TeamMessage.sender)
    emoji: str
    at: str


class TeamMessage(BaseModel):
    id: str
    sender: str                   # "user", "mrgr", "tg:<telegram id>", "project:<key>" or a member id
    recipient: str                # "user", "tg:<telegram id>", "project:<key>" or a member id
    party_name: str = ""          # to or from a linked project: the name of its member
    text: str
    at: str
    state: str = "queued"         # queued | delivered | held | paused (a daily token limit is reached) |
                                  # dropped (never delivered: the link to the other project was switched off)
    read: bool = True             # messages to the user: seen in its chat
    about: list[str] = Field(default_factory=list)  # system messages: the members they concern
    kind: str = "message"         # message | task_event | review | knowledge | reminder
    task: Optional[str] = None
    event: Optional[str] = None   # task events: assigned, done, delivered, …
    urgent: bool = False          # sent with `mrgr msg send --urgent`: interrupts a running turn
    attachments: list[Attachment] = Field(default_factory=list)  # files (attachments.py store)
    context_files: list[str] = Field(default_factory=list)  # paths the user shared (references, no copies)
    context_refs: list[ContextRef] = Field(default_factory=list)  # terminals, browsers, services the user shared
    reactions: list[Reaction] = Field(default_factory=list)  # one per (by, emoji); `mrgr msg react` or the UI
    kb: Optional[KbChange] = None               # knowledge lines: the change they show
    reminder: Optional[ReminderChange] = None   # reminder lines: the same
    question: Optional[Question] = None         # a member's question to the user
    answer_to: Optional[AnswerTo] = None        # the user's answer: the question it belongs to
    n: int = 0                    # its number in the project's messages: only grows, never changes


class Pin(BaseModel):
    """A pinned message of a member chat, with what the page shows of it before the message is loaded."""
    id: str
    n: int                        # TeamMessage.n
    sender: str
    at: str
    text: str                     # its beginning; without text what it carries, never empty


class ProjectMember(Observable):
    member_id: str
    name: str = ""
    role: str = ""
    on: bool = True
    session_id: Optional[str] = None
    state: str = "idle"           # off | idle | working | error
    error: Optional[str] = None
    inbox: int = 0                # items waiting for delivery
    next_reminder_at: str = ""    # UTC ISO of its next timed reminder ("" = none), see timers.py
    next_reminder_text: str = ""  # its first characters
    unread: int = 0               # its messages to the user, not seen yet
    chat: list[str] = Field(default_factory=list)  # ids of the messages its chat shows, oldest first
    pins: list[Pin] = Field(default_factory=list)  # the pinned messages of its chat, oldest message first
    questions: list[str] = Field(default_factory=list)  # ids of its open questions: those that stop work first, then oldest first
    last_rotation: Optional[str] = None
    active_task: Optional[str] = None
    doer_task: Optional[str] = None  # the task of its doer's running item (set in DoerOps._put_item), None if none
    # Its agent's own memory: hidden (in its jail) | unknown (agent not in memory_paths.json) |
    # no_jail (sessions run without a sandbox); see AgentSession._member_memory.
    memory_isolation: str = ""
    doer_sessions_listed: int = 5  # finished doer sessions in its Doer view (setting)
    # What its jail hides (home-relative, "~/..."; folders end with "/").
    memory_hidden: list[str] = Field(default_factory=list)
    # Its Telegram bot here (telegram.py): the token only as a mask, and who may use it.
    telegram_token: str = ""
    telegram_ids: list[int] = Field(default_factory=list)


class _Draft:
    """A member's first message of a turn to one recipient, held until it confirms or fixes it."""

    def __init__(self, to: str, text: str, urgent: bool, files: list[str], question: Optional[Question] = None) -> None:
        self.id = uuid.uuid4().hex[:6]
        self.to = to          # the address as the member gave it
        self.text = text
        self.urgent = urgent
        self.files = files
        self.question = question


class _Runtime:
    """Scheduler state of one member session (not persisted: a restart starts clean)."""

    def __init__(self) -> None:
        self.seeded_generation = -1
        self.seed_index = 0               # all_items length when the context was (re)seeded
        self.reminder_at = 0              # context tokens (_context_tokens) at the last reminder / end of the seed
        self.turns_since_note = 0
        self.idle_prompted = False
        self.idle_prompt_token: Optional[object] = None  # idle prompt scheduled (debounce), None if not
        self.delivering = False
        self.sent_to: set = set()         # people the member wrote to itself during its turn
        self.drafts: dict = {}            # party -> _Draft: its first message of the turn to them, held
        self.cleared: set = set()         # parties its messages go to directly this turn (draft sent)
        self.owed: dict = {}              # party -> ids of the messages it got from them, not answered yet
        self.acked: set = set()           # ids of delivered messages it marked handled (`msg ack`, `msg react`)
        self.reminded: set = set()        # draft / message ids its one send reminder named already
        self.rotate_phase: Optional[str] = None   # None | "requested" | "noting"
        self.last_batch: set = set()      # ids of the messages in the request in flight
        self.retries = 0                  # redeliveries after the agent's session was lost
        self.rotate_reason = "manual"
        self.previewed: set = set()       # queued messages already shown in its `mrgr` output
        self.quiet: set = set()           # queued messages that don't wake it: they go with its next delivery
        self.interrupting = False         # its turn was interrupted for an urgent message
        self.interrupt_pending = False    # … or will be, once its running tool call finishes
        self.batch_requester = ""         # who the turn in flight works for (usage meter); "" = mrgr
        self.batch_task = ""              # the one task its batch's messages name ("" = member overhead)
        self.idle_token: Optional[object] = None  # its current idle stretch (owner alert armed), None while working
        self.steering: Optional[asyncio.Task] = None  # soft-steers new items into its running turn
        self.soft = False                 # its turn was cancelled at a tool boundary to take new items
        self.soft_at: Optional[float] = None  # loop time of its last soft cancel
        self.guard: dict = {}             # kind -> chars of mrgr's own text injected since its last usage record
        self.idle_since: Optional[float] = None  # loop time its last turn ended (idle restart)
        self.reminder_ctx: tuple = ()     # (session id, engine generation) the reads below belong to
        self.reminder_reads: dict = {}    # event -> reminder version its current context has seen
        self.reactions: list = []         # teammates' reactions to its messages since its last delivery (never wake it)


async def _no_worktree(container) -> None:
    return None


class ProjectTeam(TaskOps, DoerOps, KnowledgeOps, KnowledgeImportOps, ReminderOps, TimerOps, TelegramOps, ProjectMessageOps, QuestionOps, Observable):
    team_id: Optional[str] = None
    team_name: str = ""
    branch: Optional[str] = None
    settings: TeamSettings = Field(default_factory=TeamSettings)
    members: list[ProjectMember] = Field(default_factory=list)
    contact: Optional[str] = None  # id of the member that writes to linked projects; None: no working member
    picked_contact: Optional[str] = None  # the contact the user picked; None: automatic
    links: list[ProjectLink] = Field(default_factory=list)  # links to other projects that are on (project_links.py)
    project_names: dict[str, str] = Field(default_factory=dict)  # "project:<key>" -> its name, also of links that are off
    # Sent to the UI: the messages of each member chat (ProjectMember.chat has their ids), the open
    # questions (ProjectMember.questions) and the paused ones (counted per member). The server reads all_messages (the in-memory tail) and
    # changes them through _add / _update_messages (then _persist_messages).
    messages: list[TeamMessage] = Field(default_factory=list)
    tasks: list[TeamTask] = Field(default_factory=list)
    knowledge: list[KbEntry] = Field(default_factory=list)
    reminders: list[Reminder] = Field(default_factory=list)          # current notes (reminders.py)
    usage: TeamUsage = Field(default_factory=TeamUsage)               # token meters (usage.py)
    budget: BudgetStatus = Field(default_factory=BudgetStatus)        # today's limited budgets (budget.py)
    telegram_people: dict[str, str] = Field(default_factory=dict)   # "tg:<id>" -> their Telegram name
    queue: list[QueueItem] = Field(default_factory=list)              # members' doer items (doers.py)
    # Per member: is learning happening? items done / blocked, follow-up items asked
    # of a doer after its submit, KB entries saved by the talker, KB entries sent to doers.
    doer_stats: dict[str, dict[str, int]] = Field(default_factory=dict)

    _msgs: dict = PrivateAttr(default_factory=dict)          # id -> TeamMessage in memory, oldest first
    _open: set = PrivateAttr(default_factory=set)            # ids of open messages (message_log.is_open)
    _tails: dict = PrivateAttr(default_factory=dict)         # ("chat"|"convo", member id) -> deque of ids
    _refs: dict = PrivateAttr(default_factory=dict)          # id -> number of tails holding it
    _seq: int = PrivateAttr(default=0)                       # the newest message's number (TeamMessage.n)
    _seq_of: dict = PrivateAttr(default_factory=dict)        # id -> its number, of the messages in memory
    _msg_records: list = PrivateAttr(default_factory=list)   # log records not written yet
    _msg_lock: Any = PrivateAttr(default=None)
    _persist_lock: Any = PrivateAttr(default_factory=asyncio.Lock)
    _project_lock: Any = PrivateAttr(default=None)           # one send to a linked project at a time: keeps their order
    _store_lock: Any = PrivateAttr(default=None)  # one save of knowledge and reminders at a time, the newest state last
    _log_lines: int = PrivateAttr(default=0)
    _project: Any = PrivateAttr(default=None)
    _root: str = PrivateAttr(default="")
    _off: set = PrivateAttr(default_factory=set)
    _sessions: dict = PrivateAttr(default_factory=dict)       # member_id -> session id
    _runtime: dict = PrivateAttr(default_factory=dict)        # member_id -> _Runtime
    _starting: dict = PrivateAttr(default_factory=dict)       # member_id -> task: its starting knowledge (once per run)
    _active: dict = PrivateAttr(default_factory=dict)         # member_id -> active task id
    _pairs: dict = PrivateAttr(default_factory=dict)          # frozenset({a, b}) -> count
    _container: Any = PrivateAttr(default=None)
    _container_lock: Any = PrivateAttr(default=None)
    _budget_timer: Any = PrivateAttr(default=None)            # wakes at the next UTC day while work is paused
    _telegram: dict = PrivateAttr(default_factory=dict)       # member_id -> {"token", "ids"}
    _tg_pollers: dict = PrivateAttr(default_factory=dict)     # member_id -> (token, task)
    _tg_msg_ids: dict = PrivateAttr(default_factory=dict)     # message id -> its Telegram message id (runtime)
    _reminder_history: dict = PrivateAttr(default_factory=dict)  # member_id -> [Reminder], all versions
    _timers: dict = PrivateAttr(default_factory=dict)         # member_id -> [Timer] (timers.py)
    _timer_task: Any = PrivateAttr(default=None)
    _timer_wake: Any = PrivateAttr(default=None)
    _task_kv: Any = PrivateAttr(default=None)                 # the key-value engine with the tasks (task_store.py)
    _unread_tasks: set = PrivateAttr(default_factory=set)     # keys whose file holds no readable task: never written
    _task_index: Any = PrivateAttr(default=None)              # (tasks' id/title/description, Bm25) for task search
    _doers: dict = PrivateAttr(default_factory=dict)          # member_id -> {task id: doer session id}
    _doer_runtime: dict = PrivateAttr(default_factory=dict)   # doer session id -> _DoerRuntime
    _taskless_items: set = PrivateAttr(default_factory=set)   # queued items whose task is missing, once logged
    _doer_starting: set = PrivateAttr(default_factory=set)    # members whose next item is being started
    _generic: dict = PrivateAttr(default_factory=dict)        # member_id -> worktree id of its generic task
    _generic_notes: dict = PrivateAttr(default_factory=dict)  # member_id -> {note, at, by}: its generic task's note

    _pins: dict = PrivateAttr(default_factory=dict)  # member_id -> its pins; those of a removed member stay

    # -- lifecycle -----------------------------------------------------------------------

    @classmethod
    async def restore(cls, project: "Project") -> "ProjectTeam":
        team = cls()
        team._project = project
        team._root = storage.project_root(project.location)
        team._container_lock = asyncio.Lock()
        data = await asyncio.to_thread(storage.read_json, os.path.join(team._root, "project_team.json"), {})
        team.team_id = data.get("team_id")
        team.branch = data.get("branch")
        team._off = set(data.get("off") or [])
        team.picked_contact = data.get("contact")
        team._sessions = dict(data.get("sessions") or {})
        team._active = dict(data.get("active") or {})
        team._doers = {m: dict(t or {}) for m, t in (data.get("doers") or {}).items()}
        team._generic = dict(data.get("generic") or {})
        team._generic_notes = dict(data.get("generic_notes") or {})
        team._pins = _load_pins(data.get("pins"))
        team.doer_stats = {k: dict(v) for k, v in (data.get("doer_stats") or {}).items()}
        team._telegram = dict(data.get("telegram") or {})
        team.telegram_people = dict(data.get("telegram_people") or {})
        try:
            team.settings = TeamSettings(**(data.get("settings") or {}))
        except Exception:
            team.settings = TeamSettings()
        team._msg_lock, team._project_lock = asyncio.Lock(), asyncio.Lock()
        team._store_lock = asyncio.Lock()
        msgs, team._log_lines = await asyncio.to_thread(message_log.load, team._root)
        archived = await asyncio.to_thread(message_log.archived_to, team._root)
        for i, m in enumerate(msgs):
            if i % 250 == 0:
                await asyncio.sleep(0)  # not all in one piece on the event loop
            try:
                msg = TeamMessage(**m)
                # A question kept past the compaction: its neighbours are in the archive only.
                team._remember(msg, tails=msg.question is None or msg.n > archived)
            except Exception:
                continue
        await team._load_tasks()
        await team._load_knowledge()
        await team._load_reminders()
        await team._load_timers()
        await team._load_queue()
        team.usage = await asyncio.to_thread(team._load_usage)
        team._refresh_members()
        team._refresh_links()
        _catalog_listeners.append(team._refresh_members)
        _live_teams.append(team)
        from agent.app.repository.managed.managed_repository import ManagedRepository
        from agent.app.repository.managed import managed_repository_workspace as mrw
        mrw.review_listeners.append(team._on_review)
        mrw.delivery_times.append(team._delivered_at)
        ManagedRepository.update_review_times(project.managed_repo_url)  # opened before the tasks were loaded
        try:
            for member_id, session_id in list(team._sessions.items()):
                session = team._session(session_id)
                if session is None:
                    continue
                if os.path.isdir(os.path.join(session.cwd, ".jj")):
                    # Older layout (the member worked in one session worktree): start it afresh in
                    # a member folder holding task worktrees. Its conversation stays in the inbox log.
                    team.create_task(team._stop_and_forget(member_id))
                    continue
                if session.member_kind != "talker":
                    # Sessions from before the talker's jail: run it in its own folder now.
                    session.member_kind = "talker"
                    team.create_task(team._make_talker(session))
                team._attach(member_id, session)
            # Messages still queued (e.g. across an agent restart) are delivered now.
            for pm in team.members:
                if pm.on and team._queued(pm.member_id):
                    team._kick(pm.member_id)
            team._restore_doers()
            team._arm_timers()
            # Last: a notice due now needs the members and their sessions. It sets the budget before it first
            # yields, so the deliveries started above already see it.
            await team._budget_check()
        except BaseException:  # the load was stopped (project closed): stop what was started too
            await team._on_detached()
            raise
        return team

    async def _on_detached(self) -> None:
        from agent.app.repository.managed import managed_repository_workspace as mrw
        if self._on_review in mrw.review_listeners:
            mrw.review_listeners.remove(self._on_review)
        if self._delivered_at in mrw.delivery_times:
            mrw.delivery_times.remove(self._delivered_at)
        if self._refresh_members in _catalog_listeners:
            _catalog_listeners.remove(self._refresh_members)
        if self in _live_teams:
            _live_teams.remove(self)
        await super()._on_detached()

    @property
    def all_messages(self) -> list[TeamMessage]:
        """The messages in memory, oldest first: each member's recent tail and every open message
        (older ones are only on disk, message_log.py); `messages` is what the UI gets."""
        return list(self._msgs.values())

    @ui_exposed
    async def older_items(self, member_id: str, before: int, limit: int = WINDOW) -> dict:
        """Up to `limit` messages of the member's chat numbered under `before` (TeamMessage.n), oldest
        first, as plain dicts, and whether there are older ones: {"items": [...], "more": bool}."""
        self._member(member_id)
        limit = min(max(limit, 1), WINDOW)
        found = await asyncio.to_thread(self._read_older, member_id, before, limit + 1)
        return {"items": [m.model_dump(mode="json") for m in found[:limit][::-1]], "more": len(found) > limit}

    @ui_exposed
    async def newer_items(self, member_id: str, after: int, limit: int = WINDOW) -> dict:
        """Up to `limit` messages of the member's chat numbered over `after`, as older_items gives them, and
        whether there are newer ones; if not, the last one is the newest of the chat."""
        self._member(member_id)
        limit = min(max(limit, 1), WINDOW)
        found = await asyncio.to_thread(self._read_newer, member_id, after, limit + 1)
        # Not stored yet. Nothing is awaited from here on: what comes after the answer reaches the page as a change.
        after = found[-1].n if found else after
        found += sorted((m for m in self.all_messages if m.n > after and in_member_chat(m, member_id)), key=lambda m: m.n)
        return {"items": [m.model_dump(mode="json") for m in found[:limit]], "more": len(found) > limit}

    @ui_exposed
    async def find_text(self, member_id: str, text: str, session: "Session" = None) -> Optional[dict]:
        """The numbers (TeamMessage.n) of the messages of the member's chat that show `text`, newest first, and
        whether there are more: {"hits": [...], "more": bool}; None if a newer search ended this one (find_text.py)."""
        self._member(member_id)
        live = [m for m in self.all_messages if in_member_chat(m, member_id)]
        return await find_text(session, member_id, self._rows_back(member_id, live), text)

    @ui_exposed
    def messages_since(self, seq: int) -> list[TeamMessage]:
        """Messages added after `message_seq` was `seq`, oldest first."""
        out = []
        for m in reversed(self._msgs.values()):
            if self._seq_of.get(m.id, 0) <= seq:
                break
            out.append(m)
        return out[::-1]

    @property
    def message_seq(self) -> int:
        return self._seq

    @ui_exposed
    def member_state(self, pm: ProjectMember) -> str:
        """The member as a whole: off | working | idle | error. Working = its talker's turn OR a running
        doer item; pm.state stays the talker's own state."""
        if not pm.on or pm.state == "off":
            return "off"
        if pm.state == "working" or pm.doer_task:
            return "working"
        return pm.state

    @ui_exposed
    def member_of_session(self, session_id: str) -> Optional[ProjectMember]:
        """The member whose talker or doer (doers.py) the agent session is."""
        member_id = next((mid for mid, sid in self._sessions.items() if sid == session_id), None)
        if member_id is None:
            member_id = (self.doer_of_session(session_id) or (None, None))[0]
        if member_id is None:
            return None
        try:
            return self._member(member_id)
        except ValueError:
            return None

    # -- configuration (UI) --------------------------------------------------------------

    @ui_exposed
    async def configure(
        self, team_id: Optional[str], on_members: list[str], branch: Optional[str] = None,
        reminder_tokens: Optional[int] = None, rotate_tokens: Optional[int] = None, tail_items: Optional[int] = None,
        rounds_limit: int = 6, session: "Session" = None, budget: Optional[dict] = None,
        idle_restart_minutes: Optional[int] = None, time_zone: Optional[str] = None,
        idle_prompt_minutes: Optional[int] = None, rotate_percent: Optional[int] = None,
        idle_alert_seconds: Optional[int] = None,
    ) -> None:
        """Assign a team to this project (or none), choose its members here, its branch and limits.
        reminder_tokens … rotate_percent and time_zone are ignored: the Sessions settings live with
        the team (TeamCatalog.set_setting), time zone is no setting any more (UTC)."""
        rounds = settings_decl.validate("rounds_limit", rounds_limit)
        alert = (settings_decl.validate("idle_alert_seconds", idle_alert_seconds) if idle_alert_seconds is not None
                 else self.settings.idle_alert_seconds)
        new_budget = Budget(**budget) if budget is not None else self.settings.budget
        settings_decl.validate("budget_warn_percent", new_budget.warn_percent)
        if team_id and not self._project.managed_repo_url:
            raise ValueError("teams work only in cloned (managed) projects")
        catalog = _catalog()
        team = catalog.team(team_id) if team_id else None
        if team_id != self.team_id:
            # A different team: the old team's members stop working here.
            for member_id in list(self._sessions):
                await self._stop_member(member_id)
            self._sessions = {}
            self._runtime = {}
        if branch is None and session is not None and getattr(session.container, "workspace", None) is not None:
            branch = session.container.workspace.name
        branch_changed = bool(self.branch and branch and branch != self.branch)
        self.team_id = team_id
        self.branch = branch or self.branch
        ids = {m.id for m in team.members} if team else set()
        self._off = ids - set(on_members or [])
        self.settings = TeamSettings(rounds_limit=rounds, idle_alert_seconds=alert, budget=new_budget)
        for member_id in list(self._sessions):
            if member_id in self._off or member_id not in ids or branch_changed:
                await self._stop_member(member_id)
        await catalog._set_usage(team_id, self._label(), bool(team_id))
        self._refresh_members()
        await self._persist()
        await self._budget_check()  # a raised limit releases paused work

    @ui_exposed
    async def linkable_projects(self, repo_urls: list[str]) -> list[LinkableProject]:
        """Those of the user's projects (repository URLs) this one can be linked to: the other cloned
        ones with a team. None of them is loaded for it."""
        found = [await linkable_project(url) for url in dict.fromkeys(repo_urls)
                 if url != self._project.managed_repo_url]
        return [p for p in found if p is not None]

    @ui_exposed
    async def set_link(self, repo_url: str, on: bool) -> None:
        """Let the contacts of this project and another one write to each other, or stop it (one switch
        for both directions). Off always works, also when the other project or its team is gone."""
        if on:
            await self._check_linkable(repo_url)
            await _links().set_on(self._project.managed_repo_url, repo_url, True)
            _refresh_all_links()
            from agent.app.project_catalog import load_project
            self._own_task(load_project(repo_url))  # messages go only to a loaded project
        else:
            await self._link_off(repo_url)

    @ui_exposed
    async def set_link_limit(self, repo_url: str, limit: int) -> None:
        """How many messages the two projects may exchange without the user. Raises SettingError for
        a value out of range."""
        if not any(repo_url in link.projects for link in self.links):
            await self._check_linkable(repo_url)
        await _links().set_limit(self._project.managed_repo_url, repo_url, limit)

    @ui_exposed
    async def set_contact(self, member_id: Optional[str]) -> None:
        """Pick the member that writes to linked projects (None = the one called Lead, else the first
        working one)."""
        if member_id and not self._member(member_id).on:
            raise ValueError(f"{self._member(member_id).name} is switched off in this project")
        self.picked_contact = member_id or None
        self._refresh_members()
        await self._persist()

    # -- messages (UI) -------------------------------------------------------------------

    @ui_exposed
    async def send_message(self, member_id: str, text: str, attachments: Optional[list[str]] = None,
                           context_files: Optional[list[str]] = None,
                           context_refs: Optional[list[ContextRef]] = None,
                           answer_to: Optional[str] = None, click: Optional[int] = None,
                           seen_text: Optional[str] = None) -> str:
        """The user writes to a member; `attachments`: ids uploaded via Project.begin_attachment;
        `context_files` / `context_refs`: the context shared with the message, as in AgentSession.run_prompt.
        `answer_to`: id of the member's question it answers, which closes it. `click`: `text` is one
        of its answers, clicked on this version of the question. Returns "sent", or for a click that
        sent nothing "closed" (not open any more) or "changed" (another version by now). A typed
        answer is always sent; it needs `seen_text`, the question's text the user answers: if that
        is not its text any more, the question stays open."""
        context_refs = [ContextRef.model_validate(r) for r in (context_refs or [])]
        asked = self._question(member_id, answer_to) if answer_to else None
        if click is not None:
            if asked is None or attachments or context_files or context_refs:
                raise ValueError("a click answers a question, without files or context")
            if asked.question.state != "open":
                return "closed"
            if asked.question.version != click:
                return "changed"
            if (text or "").strip() not in asked.question.answers:
                raise ValueError(f"{text!r} is not an answer of question {answer_to}")
            seen_text = asked.text
        elif asked is not None:
            seen_text = checked_text(seen_text)
            if not seen_text:
                raise ValueError("a typed answer needs seen_text: the text of the question the user answers")
        # No await that yields from here until _add has closed the question: a second click finds it closed.
        msg = await self._human_message(USER, member_id, text, files=attachments, context_files=context_files,
                                        context_refs=context_refs, answer_to=answer_to, seen_text=seen_text)
        return "sent" if msg is not None else ""  # "": nothing to send

    # -- messages (members, via the CLI facade) -----------------------------------------

    @ui_exposed
    async def send_from_member(self, member_id: str, to: str, text: str, urgent: bool = False,
                               files: Optional[list[str]] = None) -> str:
        """The first message of a turn to each recipient is held as a draft, shown with the member's
        send rules (KB entries tagged send.user / send.member); it confirms it (`confirm_draft`) or
        sends a fixed text, which replaces the draft and goes out. Later ones go out directly."""
        text = (text or "").strip()
        files = [f for f in (files or []) if f]
        if not text and not files:
            raise ValueError("empty message")
        party = self._send_party(member_id, to)
        if is_project(party):
            self._check_project_message(member_id, to, text, urgent)
        await self._check_member_files(member_id, files)
        return await self._hold_or_send(member_id, party, to, text, urgent, files)

    async def _hold_or_send(self, member_id: str, party: str, to: str, text: str, urgent: bool, files: list[str],
                            question: Optional[Question] = None) -> str:
        rt = self._rt(member_id)
        if party in rt.cleared:
            return await self._send_now(member_id, to, text, urgent, files, question)
        old = rt.drafts.pop(party, None)
        if old is not None:
            rt.cleared.add(party)
            self._log(member_id, "draft_replaced", draft=old.id)
            sent = await self._send_now(member_id, to, text, urgent, files, question)
            if question is None and old.question is None:
                return f"draft {old.id} replaced, {sent}"
            what = "question" if old.question is not None else "message"
            return f'replaced your held {what} "{_cap(" ".join(old.text.split()), 80)}", it was NOT sent\n{sent}'
        draft = rt.drafts[party] = _Draft(to, text, urgent, files, question)
        tag = "send.user" if is_human(party) else "send.member"
        rules = [e.text for e in self._kb_of(member_id) if tag in e.tags]
        self._log(member_id, "draft_held", draft=draft.id, rules=len(rules))
        held = self._render_for(member_id, "msg_draft.md.j2", id=draft.id, to=self._name(party), address=to.strip(),
                                tag=tag, rules=rules, question=question is not None)
        self._guard(member_id, "draft", len(held))
        return held

    @ui_exposed
    async def confirm_draft(self, member_id: str, draft_id: str) -> str:
        """`mrgr msg confirm <id>`: the member sends its held draft as it is."""
        rt = self._rt(member_id)
        party, draft = next(((p, d) for p, d in rt.drafts.items() if d.id == (draft_id or "").strip()), (None, None))
        if draft is None:
            raise ValueError(f"no draft {draft_id!r} waiting" + (f" (yours: {', '.join(d.id for d in rt.drafts.values())})"
                                                                  if rt.drafts else ""))
        del rt.drafts[party]
        rt.cleared.add(party)
        self._log(member_id, "draft_confirmed", draft=draft.id)
        try:
            return await self._send_now(member_id, draft.to, draft.text, draft.urgent, draft.files, draft.question)
        except ValueError:
            if is_project(party):  # nothing went out: it can be confirmed again
                rt.cleared.discard(party)
                rt.drafts.setdefault(party, draft)
            raise

    async def _send_drafts(self, member_id: str, why: str) -> None:
        """Its held drafts go out as they are (a held message is never lost)."""
        rt = self._rt(member_id)
        drafts, rt.drafts = rt.drafts, {}
        for party, draft in drafts.items():
            try:
                await self._send_now(member_id, draft.to, draft.text, draft.urgent, draft.files, draft.question)
                self._log(member_id, "draft_autosent", draft=draft.id, why=why)
            except Exception as e:
                logger.warning("team: draft %s of %s not sent", draft.id, member_id, exc_info=not is_project(party))
                self._log(member_id, "draft_failed", draft=draft.id, why=why, error=str(e))
                if is_project(party):  # it reads that in its next turn
                    msg_id = uuid.uuid4().hex[:12]
                    rt.quiet.add(msg_id)
                    await self._add(SYSTEM, member_id, f"Your message to {draft.to.strip()} was not sent: "
                                                       f"{str(e).removeprefix('not sent: ')}\n\n{draft.text}", msg_id=msg_id)

    def _send_party(self, member_id: str, to: str) -> str:
        """The recipient's party (user, tg:<id>, project:<key>, member id); refused as `msg send` would be."""
        to = (to or "").strip()
        if to.lower() == USER:
            return USER
        if to.lower().startswith(TG):
            party = self._tg_party(to)
            self._tg_target(member_id, party)
            return party
        if to.lower().startswith(PROJECT):
            return self._project_party(member_id, to)
        target = self._member_by_name(to)
        if target.member_id == member_id:
            raise ValueError("that's you")
        if not target.on:
            raise ValueError(f"{target.name} is off in this project")
        return target.member_id

    async def _send_now(self, member_id: str, to: str, text: str, urgent: bool, files: list[str],
                        question: Optional[Question] = None) -> str:
        sender = self._member(member_id)
        if (to or "").strip().lower() == USER:
            msg = await self._add(member_id, USER, text, read=False, files=files, question=question)
            self._rt(member_id).sent_to.add(USER)
            self._notify_user(sender, text)
            await self._handled_by_reply(member_id, USER)
            return f"question {msg.id} sent to user" if question is not None else "sent to user"
        if (to or "").strip().lower().startswith(TG):
            party = self._tg_party(to)
            self._tg_target(member_id, party)  # refused before the message is recorded
            msg = await self._add(member_id, party, text, files=files)
            await self._tg_send(member_id, party, text, msg.attachments, msg_id=msg.id)
            self._rt(member_id).sent_to.add(party)
            await self._handled_by_reply(member_id, party)
            return f"sent to {self._name(party)} via Telegram"
        if (to or "").strip().lower().startswith(PROJECT):
            return await self._send_to_project(member_id, to, text, urgent, files)
        target = self._member_by_name(to)
        if target.member_id == member_id:
            raise ValueError("that's you")
        if not target.on:
            raise ValueError(f"{target.name} is off in this project")
        key = frozenset((member_id, target.member_id))
        count = self._pairs.get(key, 0) + 1
        self._pairs[key] = count
        limit = self.settings.rounds_limit
        if count > limit:
            await self._add(member_id, target.member_id, text, state="held", urgent=urgent, files=files)
            if count == limit + 1:
                notice = self._render_for(member_id, "rounds_limit.md.j2", a=sender.name, b=target.name, count=count - 1, limit=limit)
                await self._add(SYSTEM, USER, notice, read=False, about=[member_id, target.member_id])
                self._notify_user(sender, notice, separate=True)
            held = f"held: you and {target.name} exchanged {limit} messages without the user; it is delivered when the user writes to one of you"
            self._guard(member_id, "rounds_limit", len(held))
            return held
        await self._add(member_id, target.member_id, text, urgent=urgent, files=files)
        self._rt(member_id).sent_to.add(target.member_id)
        await self._handled_by_reply(member_id, target.member_id)
        self._kick(target.member_id)
        return f"sent to {target.name}" + (" (urgent: interrupts its turn)" if urgent else "")

    @ui_exposed
    async def mark_read(self, member_id: str) -> None:
        unread = {m.id for m in self._open_messages()
                  if m.recipient == USER and not m.read and (m.sender == member_id or member_id in m.about)}
        changed = bool(unread)
        if changed:
            self._update_messages(unread, read=True)
            await self._persist_messages()
            self._update_counts()

    @ui_exposed
    async def rotate(self, member_id: str, reason: str = "manual") -> None:
        """Restart the member's session: it writes its state note first, then gets a fresh context."""
        pm = self._member(member_id)
        session = self._session(pm.session_id)
        if session is None:
            return
        rt = self._rt(member_id)
        rt.rotate_reason = reason
        if session.is_streaming or rt.delivering:
            rt.rotate_phase = "requested"
            return
        await self._request_note(member_id, session, reason)

    @ui_exposed
    def running_members(self, member_ids: Optional[list[str]] = None) -> list[str]:
        """Members working here whose session has a running agent process (it read its settings at
        start); member_ids narrows it down."""
        out = []
        for pm in self.members:
            if not pm.on or (member_ids and pm.member_id not in member_ids):
                continue
            session = self._session(pm.session_id)
            if session is not None and session._infra_session is not None:
                out.append(pm.member_id)
        return out

    # -- mid-turn messages (members, via the CLI facade) --------------------------------

    _PREVIEW_COPY_WAIT = 1.5  # seconds: the `mrgr` command waits 2 s for its preview

    @ui_exposed
    async def preview(self, member_id: str) -> str:
        """Appended to the output of each `mrgr` command the member runs during its turn: messages
        queued for it since, each shown once. They stay queued (delivered after the turn) unless
        it acks them or replies to their sender."""
        pm = self._member(member_id)
        session = self._session(pm.session_id)
        if session is None or not session.is_streaming:
            return ""
        rt = self._rt(member_id)
        new = [m for m in self._queued(member_id) if m.id not in rt.previewed]
        if not new:
            return ""
        files: dict[str, list[PromptFile]] = {}
        if any(m.attachments for m in new):
            try:
                files = await asyncio.wait_for(asyncio.to_thread(
                    self._member_files, member_id, [m for m in new if m.attachments]), self._PREVIEW_COPY_WAIT)
            except TimeoutError:
                return ""  # the copy goes on: a later command shows them, or the delivery after the turn
            # Meanwhile the turn may have ended, or they were acked or shown by another command.
            ids = {m.id for m in new}
            new = [m for m in self._queued(member_id) if m.id in ids and m.id not in rt.previewed]
            if not new or not session.is_streaming:
                return ""
        rt.previewed |= {m.id for m in new}
        self._log(member_id, "preview", items=len(new))
        notice = self._inbox_notice(new, files, member_id)
        self._guard_items(member_id, "mid_turn", len(notice), new)
        return notice

    @ui_exposed
    async def ack(self, member_id: str, msg_id: str) -> str:
        """The member handled a queued message (seen in a preview): it isn't delivered again."""
        msg = self._msgs.get((msg_id or "").strip())
        msg = msg if msg is not None and msg.recipient == member_id else None
        if msg is None or msg.state in ("held", "dropped"):
            raise ValueError(f"no message {msg_id!r} waiting for you")
        rt = self._rt(member_id)
        if msg.state != "queued":
            if any(msg.id in ids for ids in rt.owed.values()):
                rt.acked.add(msg.id)  # needs no answer: not reminded at its turn end
                self._log(member_id, "handled", how="ack", items=1)
                return f"message {msg.id} marked handled"
            return f"message {msg.id} was already delivered to you: nothing to do"
        rt.acked.add(msg.id)
        await self._mark_handled(member_id, {msg.id}, "ack")
        return f"message {msg.id} marked handled"

    @ui_exposed
    async def react(self, msg_id: str, emoji: str) -> str:
        """Put an emoji reaction on a chat message, or take it off (the same emoji again). From the
        UI: the user's, on any message. From the CLI (`mrgr msg react`): the calling
        member's (taken from the CLI connection), on a message it sent or got. Added by the user (or
        a Telegram person), it wakes the members of the message; a member's reaction never wakes
        anyone: they see it with their next delivery. On a message it got it counts as `ack` (taking
        it off again doesn't undo that), unless Telegram was to show it and didn't."""
        from agent.app.deployment.deploy_caller import _caller_session_id
        caller = _caller_session_id.get()
        by = USER
        if caller:
            pm = self.member_of_session(caller)
            if pm is None or self.doer_of_session(caller) is not None:
                raise PermissionError("only a member's talker reacts to messages")
            by = pm.member_id
        emoji = _emoji(emoji)
        msg_id = (msg_id or "").strip()
        msg = self._msgs.get(msg_id)
        if msg is not None and by != USER and by not in (msg.sender, msg.recipient, *msg.about):
            msg = None
        if msg is None:
            if msg_id and await self._disk_messages(lambda d: d.get("id") == msg_id, 1):
                raise ValueError(f"message {msg_id} is too old to react to (only a chat's latest messages)")
            raise ValueError(f"no message {msg_id!r} to react to")
        mine = await self._toggle_reaction(by, msg, emoji)
        done = f"{'removed' if mine else 'reacted'} {emoji} {'from' if mine else 'to'} message {msg.id}"
        shown = True
        if by != USER and (msg.sender.startswith(TG) or msg.recipient.startswith(TG)):
            shown = await self._tg_react(by, msg)
            if not mine and not shown:
                done += " (not shown in Telegram: the message still needs an answer or `mrgr msg ack`)"
            elif not mine and tg_emoji(emoji) != emoji.replace("\ufe0f", ""):
                done += f" (in Telegram {tg_emoji(emoji)}: {emoji} is not a Telegram reaction)"
        if by != USER and (is_project(msg.sender) or is_project(msg.recipient)):
            done += " (seen in this project only)"
        if (not mine and shown and msg.recipient == by and msg.kind == "message" and msg.sender != SYSTEM
                and msg.state not in ("held", "dropped")):
            await self.ack(by, msg.id)
        return done

    @ui_exposed
    async def pin_message(self, member_id: str, n: int) -> None:
        """Pin a message (TeamMessage.n) of the member's chat, however old; pinned already: nothing changes."""
        pm = self._member(member_id)
        if type(n) is not int:  # True would be message 1
            raise ValueError(f"not a message number: {n!r}")
        if any(p.n == n for p in pm.pins):
            return
        async with self._msg_lock:  # a message shown just now may still be on its way to the disk
            found = await asyncio.to_thread(self._read_older, member_id, n + 1, 1)
        if not found or found[0].n != n:
            raise ValueError(f"no message number {n!r} in the chat with {pm.name}")
        m = found[0]
        await self._save_pins(member_id, n, Pin(id=m.id, n=m.n, sender=m.sender, at=m.at, text=_pin_text(m)))

    @ui_exposed
    async def unpin_message(self, member_id: str, n: int) -> None:
        """Take the pin off a message; not pinned: nothing changes."""
        self._member(member_id)
        if type(n) is not int:
            raise ValueError(f"not a message number: {n!r}")
        await self._save_pins(member_id, n, None)

    async def _save_pins(self, member_id: str, n: int, pin: Optional[Pin]) -> None:
        """Put the pin of message `n` in its place (None: take it off) and save. A task of its own, as in
        _persist_messages: a cancelled caller must not undo what the thread still writes."""
        await asyncio.shield(asyncio.create_task(self._write_pins(member_id, n, pin)))

    async def _write_pins(self, member_id: str, n: int, pin: Optional[Pin]) -> None:
        async with self._persist_lock:  # changed under the lock: no other save can write a pin that is taken back
            before = self._pins.get(member_id, [])
            if (pin is not None) == any(p.n == n for p in before):
                return
            if pin and len(before) >= _MAX_PINS:
                raise ValueError(f"{_MAX_PINS} messages are pinned in this chat already: unpin one first")
            self._set_pins(member_id, sorted([p for p in before if p.n != n] + ([pin] if pin else []), key=lambda p: p.n))
            try:
                await self._persist_locked()
            except BaseException:
                self._set_pins(member_id, before)
                raise

    def _set_pins(self, member_id: str, pins: list[Pin]) -> None:
        self._pins[member_id] = pins
        for pm in self.members:
            if pm.member_id == member_id:
                pm.pins = list(pins)

    async def _toggle_reaction(self, by: str, msg: TeamMessage, emoji: str) -> bool:
        """Adds `by`'s emoji to the message, or takes it off if there; True if taken off."""
        mine = [r for r in msg.reactions if r.by == by and r.emoji == emoji]
        excerpt = _cap(" ".join(msg.text.split()), 60)
        # The user's or a Telegram person's reaction wakes the members of the message (a system
        # item); a teammate's (and a member's own ack) waits silently for their next delivery.
        notice = f'{self._name(by)} reacted {emoji} to message {msg.id}' + (
            f" from {self._sender_name(msg)}:{self._shown_text(msg, excerpt)}" if is_project(msg.sender) else f' "{excerpt}"')
        parties = [p for p in dict.fromkeys((msg.sender, msg.recipient)) if p != by and _is_member(p)]
        if mine:
            reactions = [r for r in msg.reactions if r not in mine]
            for rt in self._runtime.values():  # taken back before it was seen
                rt.reactions = [r for r in rt.reactions if (r["id"], r["emoji"], r["by"]) != (msg.id, emoji, self._name(by))]
            for party in parties if is_human(by) else []:
                waiting = {m.id for m in self._open_messages() if m.recipient == party and m.state == "queued"
                           and m.sender == SYSTEM and m.event == "reaction" and m.text == notice}
                if waiting:
                    await self._mark_handled(party, waiting, "reaction_removed")
        else:
            reactions = [*msg.reactions, Reaction(by=by, emoji=emoji, at=_now())]
            for party in parties:
                if not is_human(by):
                    self._rt(party).reactions.append({"by": self._name(by), "emoji": emoji, "id": msg.id, "text": excerpt})
        self._update_messages({msg.id}, reactions=reactions)
        await self._persist_messages()
        if not mine and is_human(by):
            for party in parties:
                await self._add(SYSTEM, party, notice, event="reaction")
                self._kick(party)
        if not is_human(by):
            self._log(by, "react", items=1)
        return bool(mine)

    async def _react_silent_acks(self, member_id: str) -> None:
        """At its turn end: each message from the user or a Telegram person it acked gets its ✅,
        unless it reacted to it or wrote to that person after the message came (then that says it)."""
        for msg_id in self._rt(member_id).acked:
            msg = self._msgs.get(msg_id)
            if msg is None or not is_human(msg.sender) or any(r.by == member_id for r in msg.reactions):
                continue
            if any(m.sender == member_id and m.recipient == msg.sender and m.at >= msg.at for m in self._msgs.values()):
                continue
            await self._toggle_reaction(member_id, msg, ACK_EMOJI)
            if msg.sender.startswith(TG):
                await self._tg_react(member_id, msg)

    @ui_exposed
    async def write_note(self, member_id: str, text: str) -> None:
        self._member(member_id)
        text = text or ""
        limit = self._setting("note_chars", member_id)
        size, before = len(text), len(self.read_note(member_id))
        if size > limit and size > before:
            raise ValueError(
                f"your state note would be {size} characters; the limit is {limit}: keep the present in the "
                f"note and move older lines to your log with `mrgr notes log \"<line>\"` "
                "(`mrgr notes history` reads the log; its latest lines come with your seed)")
        await asyncio.to_thread(storage.write_text, os.path.join(self._root, "notes", f"{storage.safe_id(member_id)}.md"), text)
        self._rt(member_id).turns_since_note = 0
        self._log(member_id, "note", chars=len(text))

    def _notes_log_path(self, member_id: str) -> str:
        return note_log.path(self._root, member_id)

    async def append_note_log(self, member_id: str, text: str) -> str:
        """`mrgr notes log <line>`: append one UTC-stamped line to the member's notes history."""
        self._member(member_id)
        line = note_log.line_text(text)
        if not line:
            raise ValueError("nothing to log: `mrgr notes log \"<line>\"` needs a line of text")
        record = {"at": _now(), "text": line}
        await asyncio.to_thread(note_log.append, self._notes_log_path(member_id), record)
        self._log(member_id, "note_log", chars=len(line))
        return f"log line saved at {record['at']}"

    async def notes_history(self, member_id: str, search: str = "", since: str = "") -> str:
        """`mrgr notes history [--search=<words>] [--since=<day>]`: newest log lines, oldest first."""
        self._member(member_id)
        since = note_log.validate_since(since)
        got = await asyncio.to_thread(
            note_log.history, self._notes_log_path(member_id), search, since,
            self._setting("notes_history_lines", member_id), self._setting("notes_history_chars", member_id))
        hint = "(older lines omitted; narrow with --since=<YYYY-MM-DD> or --search=<words>)"
        if got["lines"]:
            return "\n".join(got["lines"]) + (f"\n{hint}" if got["omitted"] else "")
        if not got["any"]:
            return "no log lines yet"
        if not got["matched"]:
            return "no log lines match"
        return "no log lines shown (the output limit is too small)" + (f"\n{hint}" if got["omitted"] else "")

    @ui_exposed
    async def write_note_section(self, member_id: str, section: str, text: str, append: bool = False) -> str:
        """`mrgr notes set|append <section>`: change one section of the state note, the rest stays.
        Answers briefly (never the note itself)."""
        name = note_sections.section_name(section)
        note = self.read_note(member_id)
        if append:
            note, done = note_sections.append_line(note, name, text), f"line added to section {name}"
        else:
            note, what = note_sections.set_section(note, name, text)
            done = f"section {name} {what}"
        await self.write_note(member_id, note)
        return f"{done}, note {len(note)} chars"

    @ui_exposed
    def read_note(self, member_id: str) -> str:
        return storage.read_text(os.path.join(self._root, "notes", f"{storage.safe_id(member_id)}.md"))

    async def _persist(self) -> None:
        async with self._persist_lock:  # two saves at once could end with the older one on disk
            await self._persist_locked()

    async def _persist_locked(self) -> None:
        data = {"team_id": self.team_id, "branch": self.branch, "off": sorted(self._off),
                "sessions": self._sessions, "settings": self.settings.model_dump(), "active": self._active,
                "telegram": self._telegram, "telegram_people": self.telegram_people, "doers": self._doers,
                "generic": self._generic, "generic_notes": self._generic_notes, "doer_stats": self.doer_stats,
                "pins": {m: [p.model_dump() for p in pins] for m, pins in self._pins.items()}}
        if self.picked_contact:
            data["contact"] = self.picked_contact
        await asyncio.to_thread(storage.write_json, os.path.join(self._root, "project_team.json"), copy.deepcopy(data))

    async def _persist_messages(self) -> None:
        """Append the changes made since the last call to messages.jsonl (message_log.py). A task of its
        own: a cancelled caller must not free the lock while the thread still writes."""
        task = asyncio.create_task(self._write_messages())
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            task.add_done_callback(_log_failed_write)  # nobody waits for its error any more
            raise

    async def _write_messages(self) -> None:
        async with self._msg_lock:
            records, self._msg_records = self._msg_records, []
            if records:
                await asyncio.to_thread(message_log.append, self._root, records)
                self._log_lines += len(records)
            if self._log_lines > 2 * _MAX_MESSAGES:
                before = self._log_lines
                try:
                    self._log_lines = await asyncio.to_thread(message_log.compact, self._root, _MAX_MESSAGES)
                except (OSError, ValueError):  # tried again at the next save
                    logger.warning("team: messages log not compacted", exc_info=True)
                    return
                logger.info("team: messages log compacted, %d -> %d lines", before, self._log_lines)

    def _label(self) -> str:
        loc = (self._project.managed_repo_url or self._project.path or "").rstrip("/")
        name = loc.rsplit("/", 1)[-1].rsplit(":", 1)[-1]
        return name[:-4] if name.endswith(".git") else (name or loc)

    def _catalog_team(self):
        return _catalog().team(self.team_id)

    def _catalog_member(self, member_id: str):
        return _catalog().member(self.team_id, member_id)

    def _setting(self, key: str, member_id: Optional[str] = None):
        """The value in effect (settings_decl.py): a project setting from this project; a team
        setting = the member's override, else the team's value, else the declared default."""
        decl = settings_decl.setting(key)
        if decl.level == "project":
            if key == "budget_warn_percent":
                return self.settings.budget.warn_percent
            return getattr(self.settings, key)
        if not self.team_id:
            return decl.default
        return _catalog().setting_value(self.team_id, key, member_id)

    def _refresh_links(self) -> None:
        """This project's links that are on, the objects the other projects' teams hold too."""
        links = _links().links_of(self._project.managed_repo_url)
        if [id(link) for link in links] != [id(link) for link in self.links]:
            self.links = links
        mine = self._project.managed_repo_url
        names = project_names(mine, _links().others(mine)) if mine else {}
        if names != self.project_names:
            self.project_names = names

    def _refresh_members(self) -> None:
        """Rebuild the member list from the catalog (names, order) and this project's settings."""
        team = None
        if self.team_id:
            try:
                team = _catalog().team(self.team_id)
            except ValueError:
                team = None
        self.team_name = team.name if team else ""
        existing = {m.member_id: m for m in self.members}
        before = {m.member_id: m.on for m in self.members}
        members = []
        for cm in (team.members if team else []):
            pm = existing.get(cm.id) or ProjectMember(member_id=cm.id)
            pm.name = cm.name
            pm.role = cm.role
            pm.on = cm.id not in self._off
            pm.session_id = self._sessions.get(cm.id)
            pm.active_task = self._active.get(cm.id)
            pm.doer_sessions_listed = self._setting("doer_sessions_listed", cm.id)
            if pm.pins != (pins := self._pins.get(cm.id, [])):
                pm.pins = list(pins)
            self._tg_apply(pm)
            if not pm.on:
                pm.state = "off"
            elif pm.state == "off":
                pm.state = "idle"
            members.append(pm)
        self.members = members
        contact = contact_of(team, self._off, self.picked_contact)
        self.contact = contact.id if contact else None
        self._move_to_contact()
        for pm in members:
            if pm.member_id not in self._starting:
                self._starting[pm.member_id] = self.create_task(self._start_knowledge(pm.member_id))
        if before != {m.member_id: m.on for m in members}:
            self._ui_messages()  # the UI's share is per member chat; questions only of members that are on
        self._timers_view()
        self._update_counts()
        # Members removed from the team (in Settings) stop working here.
        current = {m.member_id for m in members}
        for member_id in [mid for mid in {*self._sessions, *self._doers} if mid not in current]:
            self.create_task(self._stop_and_forget(member_id))
        self._project.deployment._end_ssh_of_removed(current)
        self._tg_sync()

    async def _stop_and_forget(self, member_id: str) -> None:
        await self._stop_member(member_id)
        await self._persist()

    async def _stop_member(self, member_id: str) -> None:
        await self._stop_doers(member_id)
        if member_id in self._runtime:
            await self._send_drafts(member_id, "stopped")
        session_id = self._sessions.pop(member_id, None)
        self._runtime.pop(member_id, None)
        session = self._session(session_id)
        if session is None:
            return
        try:
            if session.is_streaming:
                await session.interrupt()
            await self._project.destroy_agent_session(session.id)
        except Exception:
            logger.warning("team: stopping member session %s failed", session_id, exc_info=True)

    def _update_counts(self) -> None:
        inbox: dict[str, int] = {}
        unread: dict[str, int] = {}
        for m in self._open_messages():  # both counts are of open messages only
            if m.state in message_log.OPEN_STATES:
                inbox[m.recipient] = inbox.get(m.recipient, 0) + 1
            if m.recipient == USER and not m.read:
                for member_id in {m.sender, *m.about}:
                    if in_member_chat(m, member_id):
                        unread[member_id] = unread.get(member_id, 0) + 1
        for pm in self.members:
            pm.inbox = inbox.get(pm.member_id, 0)
            pm.unread = unread.get(pm.member_id, 0)

    def _update_messages(self, ids: set, **changes) -> None:
        """Change messages by id (in memory; _persist_messages writes it). Messages are values:
        replace them (and the UI list) so the change reaches the UI; mutating one in place would
        not be sent."""
        for msg_id in ids:
            m = self._msgs.get(msg_id)
            if m is None:
                continue
            m = self._msgs[msg_id] = m.model_copy(update=changes)
            self._msg_records.append({"u": msg_id, "set": m.model_dump(include=set(changes))})
            if self._is_open(m):
                self._open.add(msg_id)
            else:
                self._open.discard(msg_id)
                self._forget_if_unused(msg_id)
        self._ui_messages()

    def _open_messages(self) -> list[TeamMessage]:
        """Messages still to be delivered or read by the user, and all questions, oldest first."""
        return [m for m in self._msgs.values() if m.id in self._open]

    def _queued(self, member_id: str) -> list[TeamMessage]:
        """A member's messages that can be delivered now, oldest first."""
        return [m for m in self._open_messages()
                if m.recipient == member_id and m.state == "queued" and not self._waits_for_link(m)]

    @staticmethod
    def _is_open(m: TeamMessage) -> bool:
        return message_log.is_open(m.state, m.recipient, m.read, m.question is not None)

    def _tail_keys(self, m: TeamMessage) -> list[tuple]:
        chats = [("chat", c) for c in dict.fromkeys((m.sender, m.recipient, *m.about)) if in_member_chat(m, c)]
        convo = [("convo", p) for p in dict.fromkeys((m.sender, m.recipient)) if _is_member(p)]
        return chats + convo

    def _remember(self, m: TeamMessage, tails: bool = True) -> None:
        """Keep a new message in memory (in its tails, open or not); forget what falls out.
        tails=False: not in its tails, only as an open message."""
        self._seq = m.n
        self._seq_of[m.id] = self._seq
        self._msgs[m.id] = m
        if self._is_open(m):
            self._open.add(m.id)
        self._refs[m.id] = 0
        for key in self._tail_keys(m) if tails else []:
            tail = self._tails.setdefault(key, deque())
            tail.append(m.id)
            self._refs[m.id] += 1
            if len(tail) > _TAIL:
                old = tail.popleft()
                self._refs[old] -= 1
                self._forget_if_unused(old)
        self._forget_if_unused(m.id)

    def _forget_if_unused(self, msg_id: str) -> None:
        if self._refs.get(msg_id, 0) <= 0 and msg_id not in self._open:
            self._msgs.pop(msg_id, None)
            self._refs.pop(msg_id, None)
            self._seq_of.pop(msg_id, None)

    def _readdress(self, msg_id: str, member_id: str) -> None:
        """Give a waiting message to another member: it moves to that member's tails, at its place."""
        before = self._tail_keys(self._msgs[msg_id])
        self._update_messages({msg_id}, recipient=member_id)
        after = self._tail_keys(self._msgs[msg_id])
        for key in [k for k in before if k not in after and msg_id in self._tails.get(k, ())]:
            self._tails[key].remove(msg_id)
            self._refs[msg_id] -= 1
        for key in [k for k in after if k not in before]:
            tail = self._tails.setdefault(key, deque())
            tail.insert(sum(self._seq_of[i] < self._seq_of[msg_id] for i in tail), msg_id)
            self._refs[msg_id] += 1

    def _drop_message(self, msg_id: str) -> None:
        """Take back a new message that could not be saved."""
        for tail in self._tails.values():
            if msg_id in tail:
                tail.remove(msg_id)
        self._refs[msg_id] = 0
        self._open.discard(msg_id)
        self._forget_if_unused(msg_id)
        self._ui_messages()
        self._update_counts()

    def _ui_messages(self) -> None:
        """Refresh the UI's share: the last CHAT_SHOWN of each member chat, the open questions and the paused ones."""
        keep: set[str] = {i for i in self._open if self._msgs[i].state == "paused"}
        asked = self._open_questions()
        for pm in self.members:
            chat = list(self._tails.get(("chat", pm.member_id), ()))[-CHAT_SHOWN:]
            if pm.chat != chat:
                pm.chat = chat
            questions = [m.id for m in asked if m.sender == pm.member_id] if pm.on else []
            if pm.questions != questions:
                pm.questions = questions
            keep.update(chat, questions)
        self.messages = [m for m in self._msgs.values() if m.id in keep]

    def _member(self, member_id: str) -> ProjectMember:
        for pm in self.members:
            if pm.member_id == member_id:
                return pm
        raise ValueError(f"no member {member_id!r} in this project's team")

    def _member_by_name(self, name: str) -> ProjectMember:
        key = (name or "").strip().lstrip("@").lower()
        for pm in self.members:
            if pm.name.lower() == key or pm.member_id == key:
                return pm
        raise ValueError(f"no member called {name!r}; members: {', '.join(m.name for m in self.members)}")

    def _member_files(self, member_id: str, msgs: list[TeamMessage]) -> dict[str, list[PromptFile]]:
        """Read-only copies of the messages' files in the member's own folder (never a task
        folder): `inbox/<message-id>/<name>`. Blocking (file copies)."""
        out: dict[str, list[PromptFile]] = {}
        if not any(m.attachments for m in msgs):
            return out
        session = self._session(self._member(member_id).session_id)
        folder = session.run_cwd if session is not None else ""  # the talker's own folder
        if not folder:
            return out
        store = self._attachments()
        for m in msgs:
            names = attachments_store.inbox_names(m.attachments)
            for a in m.attachments:
                try:
                    path = store.deliver(a, folder, m.id, names[a.id])
                except (OSError, ValueError):
                    logger.warning("team: copying attachment %s to %s failed", a.id, member_id, exc_info=True)
                    continue
                out.setdefault(m.id, []).append(PromptFile(attachment=a, path=path))
        return out

    def _member_context(self, member_id: str) -> dict:
        """For the member's workspace guide: its active task and the tasks it holds."""
        active = next((t for t in self.tasks if t.id == self._active.get(member_id)), None)
        held = [t for t in self.tasks if t.holder == member_id and not t.closed]
        return {
            "name": self._name(member_id),
            "active": ({"id": active.id, "title": active.title, "path": self._worktree_path(active)}
                       if active and active.holder == member_id else None),
            "held": [{"id": t.id, "title": t.title, "delivered": t.delivered, "path": self._worktree_path(t)} for t in held],
        }

    def _session(self, session_id: Optional[str]) -> Optional[AgentSession]:
        if not session_id or self._project is None:
            return None
        return next((s for s in self._project.agent_sessions if s.id == session_id), None)

    def _rt(self, member_id: str) -> _Runtime:
        rt = self._runtime.get(member_id)
        if rt is None:
            rt = self._runtime[member_id] = _Runtime()
        return rt

    async def _get_container(self):
        async with self._container_lock:
            if self._container is None:
                self._container = await self._project.get_container()
            return self._container

    # -- soft steering: new items reach a running turn right after its next tool call --------

    _SOFT_POLL = 0.2  # seconds between checks of the running turn
    _SOFT_GAP = 30.0  # seconds: at most one soft cancel per member in this window

    async def _make_talker(self, session: AgentSession) -> None:
        await session._persist()
        try:
            await self._apply_active(session.member_id or "")  # its old active task goes to doers
        except Exception:
            logger.warning("team: clearing the active task of %s failed", session.member_id, exc_info=True)
        if session._infra_session is not None or session._start_task is not None:
            await session.restart_engine()
            self._log(session.member_id or "", "talker_jailed", session_id=session.id)

    def _attach(self, member_id: str, session: AgentSession) -> None:
        session._container_getter = self._get_container
        session._turn_end_hook = self._on_turn_end
        session._self_turn_hook = self._on_self_turn
        session._self_turns_allowed = True  # a talker works in no worktree: its own turns are fine
        session._member_context = lambda mid=member_id: self._member_context(mid)
        session._worktree_getter = _no_worktree  # a talker works in no worktree: doers do
        session._member_memory_hook = lambda info, mid=member_id: self._on_member_memory(mid, info)
        if session._member_memory_info:  # its engine started before the team was restored
            self._on_member_memory(member_id, session._member_memory_info)
        rt = self._rt(member_id)
        rt.seed_index = len(session.all_items)

    def _on_member_memory(self, member_id: str, info: dict) -> None:
        """The member's agent started: what of its own memory its jail hides."""
        try:
            pm = self._member(member_id)
        except ValueError:
            return
        changed = (pm.memory_isolation, pm.memory_hidden) != (info.get("isolation") or "", list(info.get("hidden") or []))
        pm.memory_isolation = info.get("isolation") or ""
        pm.memory_hidden = list(info.get("hidden") or [])
        if changed:
            self._log(member_id, "memory", isolation=pm.memory_isolation, hidden=pm.memory_hidden)

    def _on_self_turn(self, session: AgentSession) -> None:
        """The member's agent started a turn by itself (e.g. its background command finished): it works,
        for mrgr (usage requester), and its final text is nobody's reply."""
        pm = self.member_of_session(session.id)
        if pm is None:
            return
        rt = self._rt(pm.member_id)
        rt.last_batch = set()
        rt.sent_to = set()
        rt.cleared = set()
        rt.reminded = set()
        rt.batch_requester = ""
        rt.batch_task = ""  # no message started it: member overhead
        if rt.idle_prompt_token is not None:
            rt.idle_prompt_token = None
            self._log(pm.member_id, "idle_prompt_cancelled")
        pm.state = "working"
        pm.error = None
        self._log(pm.member_id, "self_turn")

    async def _on_turn_end(self, session: AgentSession, prompt, stop_reason, failure, interrupted) -> None:
        pm = self.member_of_session(session.id)
        if pm is None:
            return
        member_id = pm.member_id
        rt = self._rt(member_id)
        rt.turns_since_note += 1
        rt.idle_since = asyncio.get_running_loop().time()
        await self._record_usage(member_id, session, prompt, rt)
        await self._budget_check()
        if failure and AgentSession.is_session_lost(failure) and rt.last_batch and rt.retries < 2:
            # The agent process lost its session (AgentSession restarts it): deliver the same
            # messages again to the fresh session, which gets the seed first.
            rt.retries += 1
            self._log(member_id, "redeliver", error=failure, attempt=rt.retries)
            self._update_messages(rt.last_batch, state="queued")
            await self._persist_messages()
            self._update_counts()
            rt.last_batch = set()
            pm.state = "working"
            pm.error = None
            self._kick(member_id)
            return
        if failure:
            pm.state = "error"
            pm.error = failure
            self._log(member_id, "turn_failed", error=failure)
        else:
            pm.state = "idle"
            pm.error = None
            rt.retries = 0
        rt.last_batch = set()
        # Its final text goes to nobody: only `mrgr msg send` reaches people.
        if rt.soft and not interrupted and rt.rotate_phase != "noting":
            rt.soft = rt.interrupting = False  # it ended before the cancel landed
        elif rt.interrupting and interrupted and not failure and not self._interrupt_due(member_id):
            rt.soft = True  # what it was interrupted for is handled meanwhile: it goes on with its work
        rt.owed = {p: ids - rt.acked for p, ids in rt.owed.items() if p not in rt.sent_to and ids - rt.acked}
        if interrupted and not failure:
            pass  # its drafts and the people it owes an answer carry over to the continued turn
        elif not failure and await self._send_reminder(member_id, session):
            return  # the reminder turn ends here again
        else:
            unanswered = sorted(p for p in rt.owed if p not in rt.drafts)
            if rt.drafts:
                await self._send_drafts(member_id, "turn_end")
            if unanswered and not failure:
                self._log(member_id, "no_answer", to=unanswered)
            await self._react_silent_acks(member_id)
            rt.owed, rt.acked, rt.reminded = {}, set(), set()
        rt.sent_to = set()
        rt.cleared = set()
        size = self._context_size(session, rt, member_id)
        self._log(member_id, "turn_end", stop_reason=stop_reason or "", interrupted=bool(interrupted), **size)

        # Rotation: the note was written, start a fresh context.
        if rt.rotate_phase == "noting":
            rt.rotate_phase = None
            await self._restart(pm, session)
        elif rt.rotate_phase == "requested":
            await self._request_note(member_id, session, rt.rotate_reason)
            return
        elif size["context_tokens"] > size["rotate_at"]:
            rt.rotate_reason = "size"
            await self._request_note(member_id, session, "size")
            return

        if rt.soft or any(m.id not in rt.quiet for m in self._queued(member_id)):
            await self._deliver(member_id)
            if not session.is_streaming and not rt.delivering:
                rt.interrupting = False  # no turn started
            return
        rt.interrupting = False
        if self._idle_prompt_due(member_id):
            # Debounced: sent only if the member is still idle with an empty inbox after
            # idle_prompt_minutes; a delivery in between cancels it (_deliver).
            token = rt.idle_prompt_token = object()
            self._log(member_id, "idle_prompt_scheduled", minutes=self._setting("idle_prompt_minutes", member_id))
            self.create_task(self._idle_prompt_later(member_id, session, token))
        if pm.state in ("idle", "error"):
            self._arm_idle_alert(member_id)

    async def _send_reminder(self, member_id: str, session: AgentSession) -> bool:
        """Its turn ended with a held draft or without answering someone who wrote to it: one
        reminder turn (once per draft / message; a plain prompt, so any harness). After it, drafts
        left go out as they are."""
        rt = self._rt(member_id)
        drafts = [d for d in rt.drafts.values() if d.id not in rt.reminded]
        owed = {p: ids for p, ids in rt.owed.items() if not ids <= rt.reminded and p not in rt.drafts}
        if not drafts and not owed:
            return False
        rt.reminded |= {d.id for d in drafts} | {i for ids in owed.values() for i in ids}
        text = self._render_for(member_id, "send_reminder.md.j2",
                                drafts=[{"id": d.id, "to": self._name(p), "address": d.to.strip(), "question": d.question is not None}
                                        for p, d in rt.drafts.items() if d in drafts],
                                owed=[{"to": self._name(p), "address": p if is_human(p) else self._name(p),
                                       "ids": sorted(ids)} for p, ids in owed.items()])
        self._log(member_id, "send_reminder", drafts=len(drafts), owed=sorted(owed))
        self._guard(member_id, "send_reminder", len(text))
        try:
            await session._start_prompt(text, None, [], None, title="Send reminder")
        except Exception:
            logger.warning("team: send reminder for %s failed", member_id, exc_info=True)
            return False
        self._member(member_id).state = "working"
        return True

    async def _human_message(self, sender: str, member_id: str, text: str,
                             files: Optional[list[str]] = None, context_files: Optional[list[str]] = None,
                             context_refs: Optional[list[ContextRef]] = None,
                             answer_to: Optional[str] = None, seen_text: Optional[str] = None) -> Optional[TeamMessage]:
        """The user or a Telegram person (telegram.py) writes to a member."""
        text = (text or "").strip()
        files = [f for f in (files or []) if f]
        if not text and not files:
            return
        pm = self._member(member_id)
        if not pm.on:
            raise ValueError(f"{pm.name} is off in this project")
        msg = await self._add(sender, member_id, text, files=files, context_files=context_files,
                              context_refs=context_refs, answer_to=answer_to, seen_text=seen_text)
        # Writing to a member resets its conversations with teammates (rounds limit).
        for key in list(self._pairs):
            if member_id in key:
                self._pairs.pop(key)
        if sender == USER and member_id == self.contact:
            self._user_wrote()
        held = {m.id for m in self._open_messages() if m.state == "held" and member_id in (m.sender, m.recipient)
                and not is_project(m.recipient)}
        released = bool(held)
        if released:
            self._update_messages(held, state="queued")
            await self._persist_messages()
            self._update_counts()
            for pm2 in self.members:
                self._kick(pm2.member_id)
        self._kick(member_id)
        return msg

    @staticmethod
    def _item_events(msgs: list[TeamMessage]) -> list[str]:
        """The reminder event of each item ("" if none)."""
        return [item_event(m.kind, m.event, m.sender, is_human(m.sender)) for m in msgs]

    def _inbox_notice(self, msgs: list[TeamMessage], files: Optional[dict[str, list[PromptFile]]] = None,
                      member_id: str = "") -> str:
        """New queued items as shown mid-turn: in `mrgr` output (preview) or steered in."""
        blocks = []
        events = self._item_events(msgs)
        notes = self._item_reminders(member_id, events) if member_id else [""] * len(msgs)
        for m, ev, note in zip(msgs, events, notes):
            what = (f"task event ({m.task} · {m.event})" if m.kind == "task_event"
                    else f"review of task {m.task}" if m.kind == "review"
                    else f"message from {self._sender_name(m)}")
            block = f"📨 New {what} (id {m.id}):\n"
            if is_project(m.sender):
                block += prompts.render("project_message.md.j2", address=self._name(m.sender)).rstrip() + "\n" + quoted(m.text)
            else:
                block += self._shown_text(m, m.text)
            rows = attachments_store.prompt_file_list((files or {}).get(m.id, []), set())
            if rows:
                block += "\n" + prompts.render("attachments.md.j2", files=rows).rstrip()
            context = self._context_block(m, member_id)
            if context:
                block += "\n" + context
            if note:
                block += f"\nReminder ({ev}): {note}"
            blocks.append(block)
        return ("\n\n".join(blocks) + "\n\n(Reply to the sender, or `mrgr msg react <id> <emoji>` / `mrgr msg ack <id>` if handled; "
                "otherwise you get it again after this turn.)")

    def _steer_soon(self, member_id: str, session: AgentSession) -> None:
        rt = self._rt(member_id)
        if rt.steering is None or rt.steering.done():
            rt.steering = self.create_task(self._soft_steer(member_id, session))

    async def _soft_steer(self, member_id: str, session: AgentSession) -> None:
        """Bring new teammate items into a running turn at a tool boundary: once a tool call of
        the turn completes after they arrived and none runs, the turn is cancelled
        (session/cancel, plain ACP: works with any harness) and the next delivery tells the
        member to continue its work with them. Its pending reply to a human is carried over to
        that delivery. Never during a tool call (it would kill the command), nor while its turn
        is being interrupted or it writes its note; at most one per _SOFT_GAP. Items it already
        saw (`mrgr` preview) don't count; humans and --urgent use the interrupt. If the turn
        ends first, they are delivered at its end as usual."""
        rt = self._rt(member_id)
        try:
            baseline = self._tools_completed(session)
            while True:
                await asyncio.sleep(self._SOFT_POLL)
                if (not session.is_streaming or rt.interrupt_pending or rt.interrupting
                        or rt.rotate_phase == "noting"):
                    return
                if not any(m.id not in rt.previewed and not is_human(m.sender) and not m.urgent
                           for m in self._queued(member_id)):
                    return
                if self._tools_completed(session) <= baseline or self._tool_running(session):
                    continue
                if rt.soft_at is not None and asyncio.get_running_loop().time() - rt.soft_at < self._SOFT_GAP:
                    continue
                rt.soft_at = asyncio.get_running_loop().time()
                rt.soft = True
                rt.interrupting = True
                self._log(member_id, "soft_cancel")
                await session.interrupt()
                return
        except Exception:
            rt.soft = rt.interrupting = False
            logger.warning("team: soft steering %s failed", member_id, exc_info=True)

    @staticmethod
    def _tools_completed(session: AgentSession) -> int:
        return session._tools_completed()

    async def _handled_by_reply(self, member_id: str, party: str) -> None:
        """Writing to someone answers what it previewed from them."""
        rt = self._rt(member_id)
        ids = {m.id for m in self._open_messages() if m.recipient == member_id and m.sender == party
               and m.state == "queued" and m.id in rt.previewed}
        if ids:
            await self._mark_handled(member_id, ids, "reply")

    async def _mark_handled(self, member_id: str, ids: set, how: str) -> None:
        self._rt(member_id).previewed -= ids
        self._update_messages(ids, state="delivered")
        await self._persist_messages()
        self._update_counts()
        self._log(member_id, "handled", how=how, items=len(ids))

    async def _add(self, sender: str, recipient: str, text: str, state: Optional[str] = None,
                   read: bool = True, about: Optional[list[str]] = None, kind: str = "message",
                   task: Optional[str] = None, event: Optional[str] = None, urgent: bool = False,
                   files: Optional[list[str]] = None, at: str = "", context_files: Optional[list[str]] = None,
                   context_refs: Optional[list[ContextRef]] = None, kb: Optional[KbChange] = None,
                   reminder: Optional[ReminderChange] = None, party_name: str = "", msg_id: str = "",
                   question: Optional[Question] = None, answer_to: Optional[str] = None,
                   seen_text: Optional[str] = None) -> TeamMessage:
        """`at`: the stamp to record (a task event's message carries its history entry's stamp);
        default now. `msg_id`: its id (linked projects keep a message under the same one); default new.
        `answer_to`: id of the question it answers, closed with it if still open and its text is
        still `seen_text`."""
        if state is None:
            state = "delivered" if is_human(recipient) or is_project(recipient) else "queued"
        msg_id = msg_id or uuid.uuid4().hex[:12]
        attached: list[Attachment] = []
        if files:  # refused (too many, unknown, unfinished) before the message exists
            attached = await asyncio.to_thread(self._attachments().attach, files, msg_id)
        asked = self._msgs[answer_to] if answer_to else None
        bound = None
        if asked is not None:
            changed = asked.question.state == "open" and asked.text != seen_text
            bound = AnswerTo(id=asked.id, text=seen_text, state="changed" if changed else asked.question.state)
        msg = TeamMessage(id=msg_id, sender=sender, recipient=recipient, text=text, at=at or _now(),
                          state=state, read=read, about=about or [], kind=kind, task=task, event=event, urgent=urgent,
                          attachments=attached, context_files=[f for f in (context_files or []) if f],
                          context_refs=context_refs or [], kb=kb, reminder=reminder, party_name=party_name,
                          question=question, answer_to=bound,
                          n=self._seq + 1)
        self._remember(msg)
        if bound is not None and bound.state == "open":
            self._update_messages({asked.id}, question=asked.question.model_copy(update={"state": "answered"}))
            self._msg_records[-1]["m"] = msg.model_dump()  # one record: never stored one without the other
        else:
            self._msg_records.append({"m": msg.model_dump()})
        self._ui_messages()
        await self._persist_messages()
        self._update_counts()
        for party in (sender, recipient):
            if _is_member(party):
                self._log(party, "message", sender=sender, recipient=recipient, state=state, chars=len(text))
        return msg

    def _attachments(self) -> "attachments_store.AttachmentStore":
        return attachments_store.store_for(self._project.location)

    async def _check_linkable(self, repo_url: str) -> None:
        mine = self._project.managed_repo_url
        if repo_url == mine:
            raise ValueError("a project can't be linked to itself")
        for url in (mine, repo_url):
            if await linkable_project(url) is None:
                raise ValueError(f"{mask_url_credentials(url or self._label())} is not a cloned project with a team")

    async def _check_member_files(self, member_id: str, files: list[str]) -> None:
        """A member sends only files it uploaded itself, or files of messages it sent or got."""
        if not files:
            return
        attachments_store.check_count(len(set(files)))
        seen = {a.id for m in self.all_messages if member_id in (m.sender, m.recipient) for a in m.attachments}
        for f in files:
            if f in seen:
                continue
            if await asyncio.to_thread(self._attachments().owner, f) == member_id:
                continue
            # A file of an older message (past the in-memory tail): look on disk.
            if not await self._disk_messages(lambda d: member_id in (d.get("sender"), d.get("recipient"))
                                             and any((a or {}).get("id") == f for a in d.get("attachments") or []), 1):
                raise ValueError(f"unknown attachment {f!r}")

    def _read_older(self, member_id: str, before: int, count: int) -> list[TeamMessage]:
        """Up to `count` stored messages of the member's chat under `before`, newest first (blocking)."""
        return list(itertools.islice(self._chat_of(member_id, message_log.read_back(self._root, before, member_id)), count))

    def _read_newer(self, member_id: str, after: int, count: int) -> list[TeamMessage]:
        """Up to `count` stored messages of the member's chat over `after`, oldest first (blocking)."""
        return list(itertools.islice(self._chat_of(member_id, message_log.read_on(self._root, after, member_id)), count))

    def _chat_of(self, member_id: str, stored: Iterator[dict]) -> Iterator[TeamMessage]:
        for d in stored:
            try:
                m = TeamMessage(**d)
            except Exception:
                continue
            if in_member_chat(m, member_id):
                yield m

    def _rows_back(self, member_id: str, live: list[TeamMessage]) -> Iterator[tuple[int, dict]]:
        """The member's chat with its numbers, newest first: the stored messages and those of `live` that are
        not stored yet (blocking)."""
        stored = self._chat_of(member_id, message_log.read_back(self._root, self._seq + 1, member_id))
        last = None
        for m in heapq.merge(sorted(live, key=lambda m: -m.n), stored, key=lambda m: -m.n):
            if m.n != last:
                yield m.n, m.model_dump(mode="json")
            last = m.n

    async def _disk_messages(self, match, limit: int = 0) -> list[TeamMessage]:
        """Stored messages that match (dicts), newest first, up to `limit` (0: all): for the rare
        lookups past the in-memory tail. Reads the whole log (message_log.load)."""
        msgs, _ = await asyncio.to_thread(message_log.load, self._root)
        out: list[TeamMessage] = []
        for d in reversed(msgs):
            if not match(d):
                continue
            try:
                out.append(TeamMessage(**d))
            except Exception:
                continue
            if limit and len(out) >= limit:
                break
        return out

    def _context_block(self, m: TeamMessage, member_id: str) -> str:
        """The context shared with a message, in the blocks a regular prompt uses (prompt.md.j2)."""
        from agent.app.context_filter import drop_vault_files
        context_files = drop_vault_files(m.context_files, self._project)
        if not context_files and not m.context_refs:
            return ""
        session = self._session(self._member(member_id).session_id) if member_id else None
        folder = session.run_cwd if session is not None else ""
        blocks = []
        if context_files:
            paths = list(dict.fromkeys(_member_path(p, folder) for p in context_files))
            blocks.append(prompts.render("context_files.md.j2", context_files=paths))
        for kind, template in ((ContextRefType.TERMINAL, "context_terminals.md.j2"),
                               (ContextRefType.BROWSER, "context_browsers.md.j2"),
                               (ContextRefType.SERVICE, "context_services.md.j2"),
                               (ContextRefType.TASK, "context_tasks.md.j2")):
            refs = [r for r in m.context_refs if r.type == kind]
            if refs:
                blocks.append(prompts.render(template, **{kind.value + "s": refs}))
        return "\n\n".join(b.rstrip() for b in blocks)

    @staticmethod
    def _context_tokens(session: AgentSession, rt: _Runtime, tools: bool = False) -> int:
        """Estimated tokens added since the seed: the items' text; with `tools` also tool input and the whole
        tool output the agent got (the rotation fallback; the reminder interval counts text only)."""
        chars = sum(len(e.sent or e.content or "") for e in session.all_items[rt.seed_index:])
        if tools:
            chars += sum((len(json.dumps(e.tool_input)) if e.tool_input else 0) + (e.tool_output_chars or len(e.tool_output))
                         for e in session.all_items[rt.seed_index:])
        return chars // 4

    def _context_size(self, session: AgentSession, rt: _Runtime, member_id: str) -> dict:
        """The context size and the size that triggers a rotation: what the agent reports (tokens in its
        context window) when it does, against rotate_tokens capped by rotate_percent of a small window;
        else the estimate against rotate_tokens."""
        estimate = self._context_tokens(session, rt, tools=True)
        rotate_at = self._setting("rotate_tokens", member_id) * 1000
        rotate_percent = self._setting("rotate_percent", member_id)
        engine = session._infra_session
        used, window = (engine.context_usage if engine is not None else None) or (0, 0)
        if window > 0:
            return {"context_tokens": used, "context_source": "reported", "context_window": window,
                    "rotate_at": min(rotate_at, window * rotate_percent // 100), "estimate_tokens": estimate}
        return {"context_tokens": estimate, "context_source": "estimate", "rotate_at": rotate_at}

    def _file_rows(self, files: list[PromptFile], session: Optional[AgentSession]) -> list[dict]:
        engine = getattr(session, "_infra_session", None)
        inline = ({f.attachment.id for f in files if f.attachment.image}
                  if getattr(engine, "supports_images", False) else set())
        return attachments_store.prompt_file_list(files, inline)

    def _notify_user(self, sender: ProjectMember, text: str, separate: bool = False) -> None:
        """`separate`: gets its own entry in the list, a newer message of the member doesn't replace it."""
        try:
            from agent.app.notifications import NotificationCategory, outbox
            outbox.emit(NotificationCategory.TURN_ENDED, f"{sender.name}: new message", text,
                        project_path=self._project.path, managed_repo_url=self._project.managed_repo_url,
                        agent_session_id=sender.session_id or "",
                        data={"member_id": sender.member_id, "branch": self.branch or "",
                              **({"separate": True} if separate else {})})
        except Exception:
            logger.debug("team: notification failed", exc_info=True)

    def _notify_budget(self, text: str) -> None:
        try:
            from agent.app.notifications import NotificationCategory, outbox
            outbox.emit(NotificationCategory.TURN_ENDED, "Token budget", text,
                        project_path=self._project.path, managed_repo_url=self._project.managed_repo_url,
                        agent_session_id="", data={"branch": self.branch or ""})
        except Exception:
            logger.debug("team: notification failed", exc_info=True)

    async def _send_system_message(self, member_id: str, text: str, about: Optional[list[str]] = None) -> None:
        """Send a mrgr system message to a member and wake them if idle (private: not reachable over RPC).
        It shows only in the chats of the members in `about`."""
        await self._add(sender=SYSTEM, recipient=member_id, text=text, about=about)
        self._kick(member_id)

    # -- scheduler -----------------------------------------------------------------------

    def _kick(self, member_id: str) -> None:
        self.create_task(self._deliver(member_id))

    async def _ensure_session(self, pm: ProjectMember) -> AgentSession:
        session = self._session(self._sessions.get(pm.member_id))
        if session is not None:
            return session
        cm = _catalog().member(self.team_id, pm.member_id)
        if not cm.backend:
            raise RuntimeError(f"{pm.name} has no agent chosen (Settings → Teams)")
        container = await self._get_container()
        branch = self.branch or container.workspace.name
        session_id = str(uuid.uuid4())
        # A plain member folder (the talker's); task worktrees have fixed folders of their own.
        root = await container.repo.register_member(branch, session_id)
        project = self._project
        session = AgentSession(
            id=session_id, name=pm.name, cwd=root, workspace=branch, member_id=pm.member_id, member_kind="talker",
            tab_settings=TabSettings(backend=cm.backend, model=cm.model, effort=cm.effort),
            storage_session=project._storage.create_session(session_id), project=project.location,
        )
        await session._persist()
        project.agent_sessions = [*project.agent_sessions, session]
        self._sessions[pm.member_id] = session_id
        pm.session_id = session_id
        # Keep the runtime object: the delivery in progress holds it (delivering).
        rt = self._rt(pm.member_id)
        rt.seeded_generation = -1
        self._attach(pm.member_id, session)
        await self._persist()
        await self._apply_active(pm.member_id)
        session.start_in_background()
        self._log(pm.member_id, "session_created", session_id=session_id, branch=branch)
        return session

    async def _deliver(self, member_id: str) -> None:
        try:
            pm = self._member(member_id)
        except ValueError:
            return
        if not pm.on:
            return
        rt = self._rt(member_id)
        if rt.delivering:
            return
        queued = await self._hold_paused(member_id, self._queued(member_id))
        if not queued and not rt.soft:
            return
        rt.delivering = True
        try:
            session = self._session(pm.session_id)
            if session is not None and session.is_streaming:
                # Delivered at its turn end; the user, Telegram people and --urgent end the turn now
                # (not while it writes its note before a restart).
                if (not rt.interrupt_pending and not rt.interrupting and rt.rotate_phase != "noting"
                        and self._interrupt_due(member_id)):
                    rt.interrupt_pending = True
                    self.create_task(self._interrupt_when_safe(member_id, session))
                elif not rt.interrupt_pending and not rt.interrupting:
                    self._steer_soon(member_id, session)
                return
            try:
                await asyncio.shield(self._starting[member_id])  # the seed holds what the member starts with
                session = await self._ensure_session(pm)
                await session._get_infra_session()  # the agent process runs: its generation is known
            except Exception as e:
                pm.state = "error"
                pm.error = str(e)
                self._log(member_id, "error", error=str(e))
                self._arm_idle_alert(member_id)
                return
            if session.is_streaming:
                return
            await self._idle_restart(pm, session)
            # Items that arrived meanwhile go too.
            queued = await self._hold_paused(member_id, self._queued(member_id))
            if not queued and not rt.soft:  # a soft-cancelled turn continues even if they were acked
                return
            queued.sort(key=lambda m: (not is_human(m.sender), m.at))
            used: list[str] = []
            seed = ""
            if session._engine_generation != rt.seeded_generation:
                seed = self._render_seed(pm, used, await self._seed_convo(pm.member_id),
                                         await self._seed_notes_log(pm.member_id))
                rt.seeded_generation = session._engine_generation
                rt.seed_index = len(session.all_items)
                rt.reminder_at = len(seed) // 4  # the seed itself isn't growth: count from after it
            reminder = ""
            # By context growth, not turns: many tiny event turns (task comments, idle notices)
            # shouldn't each bring the reminder closer.
            grown = self._context_tokens(session, rt) - rt.reminder_at
            if not seed and grown >= self._setting("reminder_tokens", member_id) * 1000:
                reminder = self._render_for(member_id, "reminder.md.j2", used=used, **self._ctx(pm))
                rt.reminder_at += grown
                self._log(member_id, "reminder", tokens_since=grown)
            humans = [m.sender for m in queued if is_human(m.sender)]
            requester = USER if USER in humans else (humans[-1] if humans else None)
            files = await asyncio.to_thread(self._member_files, member_id, [m for m in queued if m.attachments])
            events = self._item_events(queued)
            notes = self._item_reminders(member_id, events)
            items = [self._render_for(member_id, "inbox_item.md.j2", used=used, item={
                "kind": m.kind, "id": m.id, "sender": self._sender_name(m),
                "text": quoted(m.text) if is_project(m.sender) else self._shown_text(m, m.text), "at": m.at,
                "project": self._name(m.sender) if is_project(m.sender) else "",
                "task": m.task or "", "event": m.event or "",
                "files": self._file_rows(files.get(m.id, []), session),
                "context": self._context_block(m, member_id),
                "reminder": {"event": ev, "text": note} if note else None,
            }) for m, ev, note in zip(queued, events, notes)]
            text = self._render_for(member_id, "delivery.md.j2", used=used, member=self._ctx(pm)["member"],
                                    seed=seed, reminder=reminder, items=items, reactions=rt.reactions,
                                    from_user=bool(humans),
                                    interrupted=rt.interrupting and not rt.soft,
                                    continued=rt.soft)
            self._guard(member_id, "seed", len(seed))
            self._guard(member_id, "reminder", len(reminder))
            self._guard_items(member_id, "wrapper", len(text) - len(seed) - len(reminder), queued)
            rt.interrupting = False
            rt.soft = False
            rt.reactions = []
            rt.previewed -= {m.id for m in queued}
            rt.quiet -= {m.id for m in queued}
            self._update_messages({m.id for m in queued}, state="delivered")
            await self._persist_messages()
            self._update_counts()
            rt.last_batch = {m.id for m in queued}
            for m in queued:  # people (the user, Telegram people, teammates) wait for an answer
                if m.kind == "message" and m.sender not in (SYSTEM, member_id):
                    rt.owed.setdefault(m.sender, set()).add(m.id)
            rt.batch_requester = requester or next((m.sender for m in queued if m.sender not in (SYSTEM, USER)), "")
            tasks = {m.task for m in queued if m.task}
            rt.batch_task = tasks.pop() if len(tasks) == 1 else ""  # one task named: its turn; else overhead
            rt.sent_to = set()
            rt.idle_prompted = False
            rt.idle_token = None
            if rt.idle_prompt_token is not None:
                rt.idle_prompt_token = None
                self._log(member_id, "idle_prompt_cancelled")
            pm.state = "working"
            pm.error = None
            self._log(member_id, "deliver", items=len(queued), seed=bool(seed), reminder=bool(reminder),
                      chars=len(text), templates=self._template_versions(pm.member_id, used))
            await session._start_prompt(text, None, [], None, [f for m in queued for f in files.get(m.id, [])],
                                        list_files=False, incoming=[IncomingItem(
                                            kind=m.kind, sender=self._name(m.sender), at=m.at, text=m.text,
                                            task=m.task or "", event=m.event or "") for m in queued])
        except Exception as e:
            logger.warning("team: delivery to %s failed", member_id, exc_info=True)
            pm.state = "error"
            pm.error = str(e)
            self._arm_idle_alert(member_id)
        finally:
            rt.delivering = False


    def _interrupt_due(self, member_id: str) -> bool:
        """The user, a Telegram person or an --urgent message waits: they end the turn now."""
        return any(is_human(m.sender) or m.urgent for m in self._queued(member_id))

    async def _interrupt_when_safe(self, member_id: str, session: AgentSession) -> None:
        """Interrupt the member's turn, but not in the middle of a tool call (a command or an edit
        cut off half-way): wait until none runs. If the turn ends first, it isn't interrupted."""
        rt = self._rt(member_id)
        wait = self._setting("interrupt_wait_seconds", member_id)
        try:
            for waited in range(wait + 1):
                if not session.is_streaming:
                    return
                if not self._interrupt_due(member_id):  # handled meanwhile: the turn goes on
                    self._kick(member_id)  # others may wait for a soft steer
                    return
                if not self._tool_running(session) or waited == wait:
                    rt.interrupting = not session._interrupted  # stopped by the user already: stays a stop
                    self._log(member_id, "interrupt", waited=waited)
                    await session.interrupt()
                    return
                await asyncio.sleep(1)
        except Exception:
            rt.interrupting = False
            logger.warning("team: interrupting %s failed", member_id, exc_info=True)
        finally:
            rt.interrupt_pending = False

    @staticmethod
    def _tool_running(session: AgentSession) -> bool:
        return session._tool_running()

    def _idle_prompt_due(self, member_id: str) -> bool:
        rt = self._rt(member_id)
        return (not rt.idle_prompted and rt.turns_since_note >= self._setting("note_after", member_id)
                and not self.budget.reached(TEAM))

    async def _idle_prompt_later(self, member_id: str, session: AgentSession, token: object) -> None:
        await asyncio.sleep(self._setting("idle_prompt_minutes", member_id) * 60)
        rt = self._rt(member_id)
        if rt.idle_prompt_token is not token:
            return  # cancelled by a delivery, replaced by a later turn, or the member was stopped
        rt.idle_prompt_token = None
        pm = next((m for m in self.members if m.member_id == member_id), None)
        if (pm is None or pm.state not in ("idle", "error") or rt.delivering or rt.rotate_phase is not None
                or self._sessions.get(member_id) != session.id or not self._idle_prompt_due(member_id)
                or self._queued(member_id)):
            self._log(member_id, "idle_prompt_cancelled", reason="not idle")
            return
        rt.idle_prompted = True
        instruction = self.reminder_text(member_id, "idle.reflection")
        if instruction:
            self._mark_read(member_id, "idle.reflection")
        text = self._render_for(member_id, "reflection.md.j2", member=self._ctx(pm)["member"], note=self.read_note(member_id),
                                held=await self._held_tasks(member_id), instruction=instruction)
        if rt.idle_prompt_token is not None or pm.state not in ("idle", "error"):
            rt.idle_prompted = False  # something arrived while the prompt was rendered
            return
        self._log(member_id, "idle_prompt")
        self._guard(member_id, "reflection", len(text))
        pm.state = "working"
        try:
            await session._start_prompt(text, None, [], None, title="Idle reflection")
        except Exception:
            pm.state = "idle"
            logger.debug("team: idle prompt for %s failed", member_id, exc_info=True)

    async def _idle_alert(self, member_id: str, token: object) -> None:
        try:
            alert = self._setting("idle_alert_seconds")
            await asyncio.sleep(alert)
            pm = self._member(member_id)
            if self._rt(member_id).idle_token is not token or pm.state not in ("idle", "error"):
                return
            while self.member_state(pm) == "working":  # its doer still works: wait until it stops too
                await asyncio.sleep(30)
                if self._rt(member_id).idle_token is not token or pm.state not in ("idle", "error"):
                    return
            # Tasks its doer has queued or running are in work: not idle with them.
            busy = {i.task for i in self.queue if i.member == member_id and i.state in ("queued", "running")}
            by_owner: dict[str, list[str]] = {}
            how = "is idle" if pm.state == "idle" else f"stopped with an error ({(pm.error or '').strip()[:120]})"
            minutes = int(alert // 60)
            for task in self.tasks:
                if (task.holder != member_id or task.closed or task.delivered or task.paused or task.owner in (member_id, None)
                        or task.id in busy):
                    continue
                handed_in, pending = 0, 0
                try:
                    status = await self._worktree_status(task)
                    if status is not None:
                        handed_in, pending = status.handed_in, status.changes
                except Exception:
                    logger.debug("team: status of task %s unavailable", task.id, exc_info=True)
                by_owner.setdefault(task.owner, []).append(
                    f"{task.id}: {handed_in} change(s) handed in"
                    + (f", {pending} file(s) not handed in" if pending else ""))
                self._log(member_id, "idle_alert", task=task.id, owner=task.owner)
            for owner, rows in by_owner.items():  # one message per owner
                text = (f"{pm.name} {how} with {rows[0]}, not transferred back, {minutes} min."
                        if len(rows) == 1 else
                        f"{pm.name} {how} with {len(rows)} of your tasks, not transferred back, {minutes} min.\n"
                        + "\n".join(f"- {r}" for r in rows))
                if owner == USER:
                    await self._add(SYSTEM, USER, text, read=False, about=[member_id])
                    self._notify_user(pm, text)
                else:
                    note = self.reminder_text(owner, "idle.alert")
                    if note:
                        self._mark_read(owner, "idle.alert")
                        text += f"\nReminder (idle.alert): {note}"
                    await self._send_system_message(owner, text)
        except Exception:
            logger.warning("team: idle alert for %s failed", member_id, exc_info=True)

    async def _idle_restart(self, pm: ProjectMember, session: AgentSession) -> None:
        """Idle longer than the prompt cache lives (idle_restart_minutes): resuming the old context
        would re-cache all of it, so the delivery starts a fresh session instead, seeded like after a
        rotation (with the conversation tail). No note-request turn first (it would pay that cost itself); the
        state note on disk goes into the seed."""
        rt = self._rt(pm.member_id)
        ttl = self._setting("idle_restart_minutes", pm.member_id) * 60
        if not ttl or rt.idle_since is None or rt.rotate_phase is not None:
            return
        idle = asyncio.get_running_loop().time() - rt.idle_since
        if idle <= ttl or session._engine_generation != rt.seeded_generation:
            return  # recent, or a fresh process the seed goes to anyway
        rt.idle_since = None
        rt.rotate_reason = "idle"
        self._log(pm.member_id, "idle_restart", idle_minutes=int(idle // 60))
        await self._restart(pm, session)
        await session._get_infra_session()  # the new process runs: the delivery seeds it

    def _arm_idle_alert(self, member_id: str) -> None:
        """The member stopped (idle or error): unless it works again first, the owners of tasks it
        still holds hear about it after the idle alert (idle_alert_seconds). Once per idle stretch."""
        rt = self._rt(member_id)
        if rt.idle_token is not None:
            return
        token = rt.idle_token = object()
        self.create_task(self._idle_alert(member_id, token))

    def _arm_budget_timer(self) -> None:
        """While work is paused, recount just after the next UTC midnight (the day's meters reset)."""
        if self._budget_timer is not None or not any(m.state == "paused" for m in self._open_messages()):
            return
        now = datetime.now(timezone.utc)
        midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
        self._budget_timer = self.create_task(self._budget_wake((midnight - now).total_seconds()))

    async def _request_note(self, member_id: str, session: AgentSession, reason: str) -> None:
        pm = self._member(member_id)
        rt = self._rt(member_id)
        rt.rotate_phase = "noting"
        rt.interrupting = False
        text = self._render_for(member_id, "note_request.md.j2", member=self._ctx(pm)["member"], reason=reason)
        self._log(member_id, "rotate_requested", reason=reason)
        self._guard(member_id, "note_request", len(text))
        pm.state = "working"
        try:
            await session._start_prompt(text, None, [], None, title="Note request")
        except Exception:
            rt.rotate_phase = None
            await self._restart(pm, session)

    async def _restart(self, pm: ProjectMember, session: AgentSession) -> None:
        rt = self._rt(pm.member_id)
        # The member's agent/model/effort from settings apply on the new process (they are copied
        # into the session only when it is created; a switch in settings would never reach it).
        cm = _catalog().member(self.team_id, pm.member_id)
        ts = session.tab_settings
        if cm.backend and (cm.backend, cm.model, cm.effort) != (ts.backend, ts.model, ts.effort):
            session.tab_settings = ts.model_copy(update={"backend": cm.backend, "model": cm.model, "effort": cm.effort})
            await session._persist()
            self._log(pm.member_id, "settings_applied", backend=cm.backend, model=cm.model, effort=cm.effort)
        await session.restart_engine()
        rt.seed_index = len(session.all_items)
        pm.last_rotation = _now()
        self._log(pm.member_id, "rotated", reason=rt.rotate_reason)
        if self._queued(pm.member_id):
            self._kick(pm.member_id)

    # -- token budgets (budget.py) ----------------------------------------------------------

    async def _hold_paused(self, member_id: str, queued: list) -> list:
        """Queued items whose sender's budget (or the team's) is used up wait as 'paused'; the rest go."""
        hold = [m for m in queued if paused(self.budget, m.sender)]
        if not hold:
            return queued
        self._update_messages({m.id for m in hold}, state="paused")
        await self._persist_messages()
        self._update_counts()
        self._log(member_id, "budget_paused", items=len(hold))
        for sender in dict.fromkeys(m.sender for m in hold if m.sender.startswith(TG)):
            if self._budget_note_once(f"{sender}|told"):
                try:
                    await self._tg_send(member_id, sender, "Daily token limit reached: your message waits "
                                                           "until the limit is raised or the next day (UTC).")
                except Exception as e:
                    self._log(member_id, "telegram_error", error=str(e), recipient=sender)
        await self._save_usage()
        self._arm_budget_timer()
        return [m for m in queued if m not in hold]

    def _budget_note_once(self, key: str) -> bool:
        """True the first time today for this note (kept with the usage meters, so restarts don't repeat it)."""
        tag = f"{self.budget.day}|{key}"
        if tag in self.usage.budget_notes:
            return False
        usage = self.usage.model_copy(deep=True)
        usage.budget_notes = [n for n in usage.budget_notes if n.startswith(self.budget.day)] + [tag]
        self.usage = usage
        return True

    async def _budget_check(self) -> None:
        """Recount today's budgets: warn at budget_warn_percent and tell at 100% (once a day each), release paused
        work no longer over a limit (raised limit, next day)."""
        try:
            st = budget_status(self.settings.budget, self.usage, _now()[:10])
            if st != self.budget:
                self.budget = st
            noted = False
            lines = st.team_lines() + list(st.by_requester.items())
            for key, line in lines:
                if line.state == "ok" or not self._budget_note_once(f"{key}|{line.state}"):
                    continue
                noted = True
                team = key in (TEAM_CACHED, TEAM_NON_CACHED)
                label = "the team" if team else self._name(key)
                kind = {TEAM_CACHED: "cached-token ", TEAM_NON_CACHED: "non-cached token "}.get(key, "token ")
                unit = {TEAM_CACHED: "cached tokens", TEAM_NON_CACHED: "non-cached tokens"}.get(key, "tokens")
                used = f"{line.used:,} of {line.limit:,} {unit} today (UTC)"
                if line.state == "warn":
                    text = f"Daily {kind}budget of {label} at {line.used * 100 // line.limit}%: {used}."
                elif key == USER:
                    text = f"Daily {kind}limit reached for {label}: {used}. Your messages still go through."
                else:
                    who = "everyone but the user" if team else label
                    text = (f"Daily {kind}limit reached for {label}: {used}. New work from {who} waits "
                            "until the limit is raised or the next day (UTC).")
                await self._add(SYSTEM, USER, text, read=False)
                self._notify_budget(text)
                for member_id in self._budget_notify():
                    await self._send_system_message(member_id, text, about=[member_id])
            if noted:
                await self._save_usage()
            free = {m.id for m in self._open_messages() if m.state == "paused" and not paused(st, m.sender)}
            if free:
                recipients = {m.recipient for m in self._open_messages() if m.id in free}
                self._update_messages(free, state="queued")
                await self._persist_messages()
                self._update_counts()
                for member_id in recipients:
                    self._kick(member_id)
            self._arm_budget_timer()
        except Exception:
            logger.warning("team: budget check failed", exc_info=True)

    def _budget_notify(self) -> list[str]:
        """The members of the `notify` setting; without any, the member "lead", else the first one that is on."""
        ids = {pm.member_id for pm in self.members}
        wanted = [m for m in self.settings.budget.notify if m in ids]
        if wanted:
            return wanted
        if "lead" in ids:
            return ["lead"]
        return [pm.member_id for pm in self.members if pm.on][:1]

    async def _budget_wake(self, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
        finally:
            self._budget_timer = None
        await self._budget_check()

    async def _save_usage(self) -> None:
        if self._root:
            await asyncio.to_thread(storage.write_json, os.path.join(self._root, "usage", "usage.json"),
                                    self.usage.model_dump())

    def _load_usage(self) -> TeamUsage:
        if not self._root:
            return TeamUsage()
        try:
            return TeamUsage(**storage.read_json(os.path.join(self._root, "usage", "usage.json"), {}))
        except Exception:
            logger.warning("team: usage meters unreadable, starting from zero", exc_info=True)
            return TeamUsage()

    async def _record_usage(self, member_id: str, session: AgentSession, prompt, rt: _Runtime) -> None:
        """One record per member turn: the tokens its harness reported (else an estimate from
        characters), for the member, the one task its batch named ("" = overhead) and whom the turn was for."""
        try:
            events = getattr(prompt, "events", None) or []
            done = next((e for e in reversed(events) if e.type == PromptEventType.DONE), None)
            usage = getattr(done, "usage", None) if done is not None else None
            out_chars = sum(len(e.content or "") for e in events if e.type == PromptEventType.TEXT)
            record = turn_record(_now(), member_id, rt.batch_task,
                                 rt.batch_requester or SYSTEM, usage,
                                 (self._context_tokens(session, rt), out_chars // 4),
                                 {kind: chars // 4 for kind, chars in rt.guard.items()},
                                 turn_context(session._infra_session, done))
            record["kind"] = "talker"
            rt.batch_requester, rt.batch_task, rt.guard = "", "", {}
            await self._store_usage(record)
        except Exception:
            logger.warning("team: usage record for %s failed", member_id, exc_info=True)

    async def _store_usage(self, record: dict) -> None:
        usage = self.usage.model_copy(deep=True)
        usage.add(record)
        self.usage = usage  # a new value, the old one untouched: the stream publishes the diff
        if not self._root:  # a team not loaded from storage (tests): never write into the cwd
            return
        root = os.path.join(self._root, "usage")
        await asyncio.to_thread(storage.append_jsonl, os.path.join(root, f"{record['at'][:10]}.jsonl"), record)
        await asyncio.to_thread(storage.write_json, os.path.join(root, "usage.json"), self.usage.model_dump())

    def _guard(self, member_id: str, kind: str, chars: int) -> None:
        """mrgr injected `chars` of its own text into the member's session: booked with its next turn record."""
        if chars > 0:
            guard = self._rt(member_id).guard
            guard[kind] = guard.get(kind, 0) + chars

    def _guard_items(self, member_id: str, kind: str, chars: int, msgs: list) -> None:
        """Text that carries queued items: their bodies aren't mrgr's text, except mrgr's own
        messages (sender mrgr: alerts, budget notes), booked as 'system'. The rest is `kind`."""
        own = sum(len(m.text or "") for m in msgs if m.sender == SYSTEM)
        self._guard(member_id, "system", own)
        self._guard(member_id, kind, chars - sum(len(m.text or "") for m in msgs))

    @staticmethod
    def _final_text(prompt) -> str:
        for event in reversed(getattr(prompt, "events", []) or []):
            if event.type == PromptEventType.TEXT and (event.content or "").strip():
                return event.content.strip()
        return ""

    # -- rendering -----------------------------------------------------------------------

    def _name(self, party: str) -> str:
        if party in (USER, SYSTEM):
            return party
        if party.startswith(TG):
            return self._tg_name(party)
        if is_project(party):
            return self._project_name(party)
        try:
            return self._member(party).name
        except ValueError:
            return party

    def _ctx(self, pm: ProjectMember) -> dict:
        cm = _catalog().member(self.team_id, pm.member_id)
        return {
            "member": {"name": cm.name, "role": cm.role, "persona": cm.persona},
            "team": {"name": self.team_name},
            "teammates": [{"name": m.name, "role": m.role, "on": m.on} for m in self.members if m.member_id != pm.member_id],
            "project": {"name": self._label(), "branch": self.branch or ""},
            "knowledge": self._kb_context(pm.member_id),
            "telegram": self._tg_people(pm.member_id),
            "projects": self._linked_addresses(pm.member_id),
        }

    async def _seed_convo(self, member_id: str) -> list[TeamMessage]:
        """The member's last tail_items delivered messages (sent or got), oldest first.
        Delivered only: the batch being delivered follows the seed anyway."""
        n = self._setting("tail_items", member_id)
        if not n:
            return []
        convo = [m for m in self.all_messages if member_id in (m.sender, m.recipient) and m.state == "delivered"]
        if len(convo) < n and len(self._tails.get(("convo", member_id), ())) >= _TAIL:
            # More than the in-memory tail asked for: read them from disk.
            convo = (await self._disk_messages(lambda d: member_id in (d.get("sender"), d.get("recipient"))
                                               and d.get("state") == "delivered", n))[::-1]
        return convo[-n:]

    async def _seed_notes_log(self, member_id: str) -> dict:
        """The member's latest notes-log lines for its seed (both caps; newest whole lines)."""
        return await asyncio.to_thread(
            note_log.seed_tail, self._notes_log_path(member_id),
            self._setting("notes_seed_lines", member_id), self._setting("notes_seed_chars", member_id))

    def _seed_work(self, member_id: str) -> dict:
        """Talker seed: its queue in run order, the tasks it holds and its open questions."""
        queue = [{"id": i.id, "task": i.task, "priority": i.priority,
                  "state": "blocked" if i.state == "held" and i.blocked else i.state,
                  "instruction": _cap(i.instruction, 200), "reason": _cap(i.hold_reason, 200)}
                 for i in self.queue_of(member_id)]
        held = [{"id": t.id, "title": t.title, "delivered": t.delivered, "paused": t.paused}
                for t in self.tasks if t.holder == member_id and not t.closed]
        questions = [{"id": m.id, "text": _cap(" ".join(m.text.split()), 200), "stops_work": m.question.stops_work}
                     for m in self._open_questions() if m.sender == member_id]
        return {"queue": queue, "held": held, "questions": questions[:_SEED_QUESTIONS],
                "more_questions": len(questions[_SEED_QUESTIONS:])}

    def _render_seed(self, pm: ProjectMember, used: list[str], convo: list[TeamMessage],
                     notes_log: dict | None = None) -> str:
        cap = self._setting("tail_text_chars", pm.member_id)
        tail = [{"sender": self._sender_name(m), "recipient": self._name(m.recipient), "text": self._shown_text(m, _cap(m.text, cap), cap), "at": m.at}
                for m in convo]
        used.extend(["seed_persona.md.j2", "seed_work.md.j2", "seed_tail.md.j2", "seed_knowledge.md.j2"])
        return self._render_for(pm.member_id, "member_seed.md.j2", used=used, note=self.read_note(pm.member_id),
                                notes_log=notes_log, tail=tail, work=self._seed_work(pm.member_id), **self._ctx(pm))

    def _render_for(self, member_id: str, template: str, used: Optional[list[str]] = None, **ctx) -> str:
        if used is not None:
            used.append(template)
        dirs = _catalog().template_dirs(self.team_id, member_id)
        return prompts.render_layered(template, dirs, **ctx)

    def _template_versions(self, member_id: str, names: list[str]) -> list[str]:
        catalog = _catalog()
        layers = catalog._layers("member", self.team_id, member_id)
        out = []
        for name in dict.fromkeys(names):
            level, text = catalog._effective(layers, name)
            out.append(f"{name}@{level}:{hashlib.sha1(text.encode()).hexdigest()[:8]}")
        return out

    # -- log -----------------------------------------------------------------------------

    def _log(self, member_id: str, event: str, **data) -> None:
        try:
            storage.append_jsonl(os.path.join(self._root, "log", f"{storage.safe_id(member_id)}.jsonl"),
                                 {"at": _now(), "event": event, **data})
        except Exception:
            logger.debug("team: log write failed", exc_info=True)


# Project teams refresh their member lists when the catalog changes (names, members added).
_catalog_listeners: list = []
_live_teams: list = []  # every restored ProjectTeam (one per project)


async def send_all_drafts() -> None:
    """Agent shutdown: every member's held drafts go out as they are."""
    for team in list(_live_teams):
        for member_id in list(team._runtime):
            if team._runtime[member_id].drafts:
                await team._send_drafts(member_id, "shutdown")


def teams_using(team_id: str) -> list["ProjectTeam"]:
    return [t for t in _live_teams if t.team_id == team_id]


def _refresh_all_links() -> None:
    for team in list(_live_teams):
        team._refresh_links()


def notify_catalog_changed() -> None:
    for listener in list(_catalog_listeners):
        try:
            listener()
        except Exception:
            logger.debug("team: catalog listener failed", exc_info=True)
