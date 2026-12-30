# TODO: needs refactoring
import asyncio
import itertools
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Iterable, Iterator, Optional

from common import Observable
from pydantic import BaseModel, Field, PrivateAttr

from agent.app.harness import harness_catalog
from agent.app.jails import jails
from agent.infra.engines.agent.acp import registry as acp_registry
from agent.infra.engines.agent.acp import mrgr_allow
from agent.infra.engines import jail as jail_engines
from agent.infra.engines.agent.acp.acp import AcpAgentEngine
from agent.shared.interfaces.agent_engine import ContextUsageChanged, EngineCrashed, EngineNotice, EngineOptions, IAgentEngine, OptionsChanged, SelfStartedTurn, ToolCallFinished
from . import history_store, prompts
from .find_text import find_text
from agent.app import attachments as attachments_store
from agent.shared.types import AgentOption, Attachment, ContextRef, ContextRefType, IncomingItem, PromptEvent, PromptEventType
from agent.shared.types.repository import ConflictMarkersError, SyncConflictError
from agent.utils import error_text, is_auth_error
from agent.infra.engines.kv import KVStorageEngine, get_file_kv_storage_engine
from agent.infra.logging import status_log
from agent.shared.exposure import ui_exposed

if TYPE_CHECKING:
    from ..session import Session

logger = logging.getLogger(__name__)


_NOT_SHOWN = (PromptEventType.DONE, PromptEventType.PROGRESS)  # events that are no timeline items


class Prompt(Observable):
    text: str
    in_progress: bool = False
    phase: str = "thinking"
    events: list[PromptEvent] = Field(default_factory=list)
    attachments: list[Attachment] = Field(default_factory=list)
    sent_at: str = ""  # when it was sent (its USER item's event_datetime); "" in prompts saved before
    # Like the USER item's fields (PromptEvent): `text` is what the timeline shows, `sent` the exact
    # text sent when mrgr added to it, `composed`/`incoming` for prompts mrgr composed.
    sent: str = ""
    composed: bool = False
    incoming: list[IncomingItem] = Field(default_factory=list)

    _seq: int = PrivateAttr(default=0)  # its number in the session's log (history_store)
    # While it is not in the log yet: the places of the events that changed since the last save, the
    # JSON of those dumped so far, the JSON of its other fields as saved, and the ids of the waiting
    # messages it was made of.
    _unsaved: set[int] = PrivateAttr(default_factory=set)
    _texts: dict[int, str] = PrivateAttr(default_factory=dict)
    _saved_head: str = PrivateAttr(default="")
    _took: list[str] = PrivateAttr(default_factory=list)

    @ui_exposed
    def user_item(self) -> PromptEvent:
        """The prompt's USER timeline item, rebuilt from history."""
        return PromptEvent(type=PromptEventType.USER, content=self.text, attachments=list(self.attachments), sent=self.sent,
                           composed=self.composed, incoming=list(self.incoming),
                           n=self._seq * history_store.PROMPT_STEP, **({"event_datetime": self.sent_at} if self.sent_at else {}))

    @ui_exposed
    def push_event(self, event: PromptEvent):
        self.in_progress = event.type != PromptEventType.DONE
        if event.type not in (PromptEventType.PROGRESS, PromptEventType.USER) or event.source == "steer":
            self.events.append(event)
            event.n = self._seq * history_store.PROMPT_STEP + len(self.events)
            event._noted = (self._unsaved, len(self.events) - 1)
            self._unsaved.add(len(self.events) - 1)

    def number(self, seq: int) -> None:
        """Number a prompt read from disk and its events (n is not saved: it is their place)."""
        self._seq = seq
        for i, event in enumerate(self.events, 1):
            event.n = seq * history_store.PROMPT_STEP + i

    def items(self) -> list[PromptEvent]:
        """The prompt's timeline items, oldest first."""
        return [self.user_item(), *(e for e in self.events if e.type not in _NOT_SHOWN)]

    def dump_events(self, places: Iterable[int]) -> set[int]:
        """Dump the events at places as they are now; from here on their changes are noted anew."""
        places = set(places)
        self._unsaved -= places
        for i in places:
            self._texts[i] = json.dumps(_stored(self.events[i].model_dump(mode="json")), ensure_ascii=False)
        return places

    def dump_head(self) -> str:
        return json.dumps(_stored(self.model_dump(mode="json", exclude={"events"})), ensure_ascii=False)

    def log_line(self, seq: int) -> list[str]:
        """Its line in the log, in pieces: put together from the dumped events."""
        out = [f'{{"seq": {seq}, ', self.dump_head()[1:-1], ', "events": [']
        for i in range(len(self.events)):
            out += [", ", self._texts[i]] if i else [self._texts[i]]
        return [*out, "]}"]


def _stored(data: dict) -> dict:
    return {k: v for k, v in data.items() if k not in ("_entity_class_name", "n")}  # n: see Prompt.number


def _plain(item: PromptEvent) -> dict:
    return {k: v for k, v in item.model_dump(mode="json").items() if k != "_entity_class_name"}


def incoming_text(items: list[IncomingItem]) -> str:
    """Plain text of what arrived with a composed prompt (labels, clients without the item view)."""
    return "\n\n".join(f"{i.sender}" + (f" ({i.kind}{' · ' + i.task if i.task else ''})" if i.kind != "message" else "")
                       + f": {i.text}" for i in items)


class PromptFile(BaseModel):
    """A file going with a prompt: where the agent reads it, and the stored original."""
    attachment: Attachment
    path: str


class WaitingMessage(BaseModel):
    """A message the user sent while the agent was working: it waits (shown apart, below the timeline)
    until the turn's next tool call completes or the turn ends, then goes in as the next prompt."""
    id: str
    text: str
    attachments: list[Attachment] = Field(default_factory=list)  # uploads, not yet attached to a prompt
    at: str = ""  # when it was sent (ISO, UTC)


class TabSettings(BaseModel):
    model: Optional[str] = None
    effort: Optional[str] = None
    backend: Optional[str] = None  # None until the user picks an agent
    readonly_mode: Optional[bool] = None
    draft_prompt: Optional[str] = None
    position: Optional[int] = None  # None = bottom


# The UI gets only the last HISTORY_SHOWN timeline items of a chat (fast project open); the full
# history stays server-side (AgentSession.prompts / all_items) and on disk.
HISTORY_SHOWN = 25
# Team member sessions (talker, doer) show less: their work is followed in the member chat and tasks.
MEMBER_HISTORY_SHOWN = 5
# The oldest items are dropped from the UI list in chunks of this many (only once the list exceeds HISTORY_SHOWN
# by this much), so most appends leave the front of the list alone and the UI can keep the scroll position.
HISTORY_TRIM_CHUNK = 5

# The timeline item of a turn the agent started by itself (AgentSession._start_self_turn).
# The title of a turn the agent started by itself, with no prompt (e.g. a command it had moved to the
# background finished): a composed item (mrgr's widget); nothing was sent, so no `sent`.
SELF_TURN_TITLE = "Self-started turn"
TALKER_DIR = ".talker"  # a talker's own folder in its member folder (run_cwd)


def history_cap(member_kind: Optional[str]) -> int:
    """The UI timeline cap of a session of this kind (AgentSession.member_kind)."""
    return MEMBER_HISTORY_SHOWN if member_kind in ("talker", "doer") else HISTORY_SHOWN


class AgentSession(Observable):
    id: str
    name: Optional[str] = None
    cwd: str = ""
    # Managed repos: the branch whose isolated session workspace this agent works in.
    workspace: Optional[str] = None
    # Team PoC: the team member this session belongs to (None for a raw agent session).
    member_id: Optional[str] = None
    # Team member sessions: "talker" (one per member: talks, mrgr commands only, in a jail without
    # the project) or "doer" (one per member and task, works in the task's folder).
    member_kind: Optional[str] = None
    tab_settings: TabSettings = Field(default_factory=TabSettings)
    # Text of the session's first prompt (labels); the prompts themselves are server-only.
    first_prompt: Optional[str] = None
    # The timeline shown in the UI: the last history_shown items of all_items.
    flat_history: list[PromptEvent] = Field(default_factory=list)
    # False while a talker/doer session restored without its history reads it in the background
    # (Project.restore_sessions -> restore_history); the UI shows a spinner until then.
    loaded: bool = True
    is_streaming: bool = False
    thinking_dots: int = 0
    # Runtime-only (not persisted): what the current backend lets the user choose.
    available_models: list[AgentOption] = Field(default_factory=list)
    available_efforts: list[AgentOption] = Field(default_factory=list)
    current_model: Optional[str] = None
    current_effort: Optional[str] = None
    options_loading: bool = False
    options_error: Optional[str] = None
    # options_error means the agent needs a login.
    options_auth_required: bool = False
    # Runtime-only: the agent's context as the harness last reported it (engine.context_usage, the value
    # rotation reads): tokens in context / the model's context window. None = not reported (no window).
    context_used: Optional[int] = None
    context_window: Optional[int] = None
    # Agent pane sessions: messages sent while a turn runs, oldest first (persisted: "waiting").
    waiting_messages: list[WaitingMessage] = Field(default_factory=list)

    # Server-only: every prompt with its events (persisted) and the whole timeline.
    _prompts: list[Prompt] = PrivateAttr(default_factory=list)
    _all_items: list[PromptEvent] = PrivateAttr(default_factory=list)
    # On disk (history_store): finished prompts in the log, counted by _done_count; _prompts holds
    # only the newest ones (loaded tail + new), of which the first _saved are in the log already.
    _done_count: int = PrivateAttr(default=0)
    _saved: int = PrivateAttr(default=0)
    _persist_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)
    _saved_meta: str = PrivateAttr(default="")  # the meta file's text, written only when it changed
    _running_left: bool = PrivateAttr(default=True)  # the running list may exist (a crash can leave it)
    _keep_running: bool = PrivateAttr(default=False)  # not all of the running list was read: put it aside
    _deleted: bool = PrivateAttr(default=False)  # delete_files() ran: nothing is saved any more
    # Set once the history is in (at once unless loaded=False): saving waits for it, so the log's
    # seq numbers and done_count stay right.
    _history_ready: asyncio.Event = PrivateAttr(default_factory=asyncio.Event)
    _infra_session: Optional[IAgentEngine] = PrivateAttr(default=None)
    _engine_ready: asyncio.Event = PrivateAttr(default_factory=asyncio.Event)
    _start_task: Optional[asyncio.Task] = PrivateAttr(default=None)
    _storage_session: object = PrivateAttr()
    # Location of the project this session belongs to (scopes its jail in agent.app.jails).
    _project: Optional[str] = PrivateAttr(default=None)
    # The managed-workspace guide goes with the first prompt each agent process sees.
    _workspace_guide_sent: bool = PrivateAttr(default=False)
    # The user stopped the current prompt: its work is not handed in automatically.
    _interrupted: bool = PrivateAttr(default=False)
    # Follow-up prompts asking the agent to hand in what it left un-handed (per user request).
    _hand_in_reminders: int = PrivateAttr(default=0)
    _request_started_at: Optional[float] = PrivateAttr(default=None)  # time.time() of the current request's start
    _is_reminder: bool = PrivateAttr(default=False)
    # Team members are prompted by the team scheduler, without a browser session: it supplies
    # the project container and wants to know when a request is over.
    _container_getter: Optional[object] = PrivateAttr(default=None)
    _turn_end_hook: Optional[object] = PrivateAttr(default=None)
    _self_turn_hook: Optional[object] = PrivateAttr(default=None)  # team member: (session) when its agent starts a turn itself
    # The turn the agent started by itself while it runs and no prompt of ours took it over (_start_prompt).
    _self_turn_prompt: Optional[Prompt] = PrivateAttr(default=None)
    # Turns the agent starts by itself: only a team talker takes them (it works in no worktree).
    # Anyone else's is stopped right away: its worktree is its own only while a prompt runs.
    # A doer's engine never starts one (AcpAgentEngine self_turns=False: cancelled, never shown).
    _self_turns_allowed: bool = PrivateAttr(default=False)
    # The managed worktree this session's running prompt works in (marked working, see start_work()).
    _working_in: Optional[object] = PrivateAttr(default=None)
    _member_context: Optional[object] = PrivateAttr(default=None)
    # Team member: (container) -> the worktree it works in (a doer: its task's; a talker: None).
    _worktree_getter: Optional[object] = PrivateAttr(default=None)
    _member_memory_hook: Optional[object] = PrivateAttr(default=None)  # team member: (info) at each engine start
    _member_memory_info: Optional[dict] = PrivateAttr(default=None)    # the last one (the hook may be attached later)
    # Incremented on every engine (agent process) start: a new generation has an empty context.
    _engine_generation: int = PrivateAttr(default=0)
    # A doer's ACP session id (persisted): its harness keeps the transcript in the agent's home
    # (not hidden in the jail), so every new process continues it with session/resume; None = the
    # next process starts a new one (fresh). `_resumed`: whether the current process did resume it.
    _acp_session_id: Optional[str] = PrivateAttr(default=None)
    _resumed: bool = PrivateAttr(default=False)
    # Waiting messages: what goes with each besides its text (context files, refs; not persisted),
    # the loop time the first one arrived (a tool call finishing after it cuts the turn), the turn
    # being cut for them right now, and the browser session they came from.
    _waiting_context: dict = PrivateAttr(default_factory=dict)
    _waiting_since: Optional[float] = PrivateAttr(default=None)
    _steering: bool = PrivateAttr(default=False)
    _waiting_session: Optional[object] = PrivateAttr(default=None)

    def __init__(self, *, storage_session, project: Optional[str] = None,
                 history: Optional[list[Prompt]] = None, done_count: int = 0, saved: int = 0,
                 acp_session_id: Optional[str] = None, **data):
        """history: the newest prompts (oldest first); its first `saved` are the last ones of the
        log on disk, which holds `done_count` prompts in all."""
        prompts = list(history or [])
        items: list[PromptEvent] = []
        for prompt in prompts:
            items.extend(prompt.items())
        if prompts:
            data.setdefault("first_prompt", prompts[0].text)
        super().__init__(flat_history=items[-history_cap(data.get("member_kind")):], **data)
        status_log.track(self, "agent_session")
        self._prompts = prompts
        self._all_items = items
        self._done_count = done_count
        self._saved = saved
        self._storage_session = storage_session
        self._project = project
        self._acp_session_id = acp_session_id
        if self.loaded:
            self._history_ready.set()

    @property
    def _kv(self) -> KVStorageEngine:
        return get_file_kv_storage_engine(self._storage_session._engine.cwd, private=True)

    @property
    def prompts(self) -> list[Prompt]:
        """The session's newest prompts (server-only; the UI sees flat_history): those loaded
        from disk (at least HISTORY_SHOWN timeline items) and every prompt since."""
        return self._prompts

    @property
    def _next_seq(self) -> int:
        """The seq of the next prompt: the place it gets in the log."""
        return self._done_count + len(self._prompts) - self._saved

    @property
    def run_cwd(self) -> str:
        """The folder the agent process runs in. A talker's is its own empty folder inside the
        member's folder: its jail holds nothing of the project (no task folders); the
        files of messages it gets land there (inbox/)."""
        if self.member_kind == "talker" and self.cwd:
            return os.path.join(self.cwd, TALKER_DIR)
        return self.cwd

    @ui_exposed
    async def run_prompt(
        self,
        message: str,
        context_files: list[str] | None,
        context_refs: list[ContextRef] | None = None,
        session: "Session" = None,
        attachments: list[str] | None = None,
    ):
        """`attachments`: ids uploaded via Project.begin_attachment. While a turn runs (or messages
        wait), an agent pane session keeps the message waiting (waiting_messages) instead."""
        # TODO: can we unify context files with context ref?
        busy = self.waiting_messages or (self.is_streaming and self._self_turn_prompt is None)
        if busy and self.member_id is not None:
            raise RuntimeError("Agent is still running. Call interrupt() before sending a new prompt.")
        # TODO: this should be integrated into observable rpc
        # RPC args arrive as plain JSON; validate up front so a bad ref fails the call, not the task.
        context_refs = [ContextRef.model_validate(r) for r in (context_refs or [])]
        if busy:
            await self._add_waiting(message, context_files, context_refs, session, attachments)
            return
        await self._bind_cwd(session)
        files = await self._prompt_files(attachments)
        await self._start_prompt(message, context_files, context_refs, session, files)

    @property
    def history_shown(self) -> int:
        """How many of the newest timeline items the UI gets (flat_history)."""
        return history_cap(self.member_kind)

    @ui_exposed
    def history_failed(self) -> None:
        """Reading the history in the background failed: show the session without it (new prompts
        are still saved after the log's done_count from the meta file)."""
        self._keep_running = True
        self.loaded = True
        self._history_ready.set()

    @property
    def all_items(self) -> list[PromptEvent]:
        """The timeline of `prompts` (grows only within this process); flat_history is its tail."""
        return self._all_items

    @ui_exposed
    async def older_items(self, before: int, limit: int = history_store.WINDOW) -> dict:
        """Up to `limit` timeline items numbered under `before` (PromptEvent.n), oldest first, as plain
        dicts, and whether there are older ones: {"items": [...], "more": bool}."""
        await self._history_ready.wait()
        limit = min(max(limit, 1), history_store.WINDOW)
        found: list[dict] = []  # newest first, one more than asked for: is there more?
        for prompt in reversed(self._prompts):
            if len(found) > limit:
                break
            if prompt._seq * history_store.PROMPT_STEP >= before:
                continue
            items = [i for i in prompt.items() if i.n < before]
            found += [_plain(i) for i in reversed(items[-(limit + 1 - len(found)):])]
        before = min(before, (self._prompts[0]._seq if self._prompts else self._done_count) * history_store.PROMPT_STEP)
        if before > 0 and len(found) <= limit:
            found += await asyncio.to_thread(self._read_older, before, limit + 1 - len(found))
        return {"items": found[:limit][::-1], "more": len(found) > limit}

    @ui_exposed
    async def newer_items(self, after: int, limit: int = history_store.WINDOW) -> dict:
        """Up to `limit` timeline items numbered over `after`, as older_items gives them, and whether there are
        newer ones; if not, the last item is the newest of the session."""
        await self._history_ready.wait()
        limit = min(max(limit, 1), history_store.WINDOW)
        in_log = self._prompts[0]._seq if self._prompts else self._done_count
        found: list[dict] = []  # one more than asked for: is there more?
        if in_log and after < in_log * history_store.PROMPT_STEP:
            found = await asyncio.to_thread(self._read_newer, after, in_log, limit + 1)
        # Nothing is awaited from here on: what comes after the answer reaches the page as a change.
        for prompt in self._prompts:
            if len(found) > limit:
                break
            if prompt._seq >= max(in_log, after // history_store.PROMPT_STEP):
                items = [i for i in prompt.items() if i.n > after]
                found += [_plain(i) for i in items[:limit + 1 - len(found)]]
        return {"items": found[:limit], "more": len(found) > limit}

    @ui_exposed
    async def find_text(self, text: str, session: "Session" = None) -> Optional[dict]:
        """The numbers (PromptEvent.n) of the timeline items that show `text`, newest first, and whether there
        are more: {"hits": [...], "more": bool}; None if a newer search ended this one (find_text.py)."""
        await self._history_ready.wait()
        return await find_text(session, self.id, self._rows_back(self._prompts[self._saved:], self._done_count), text)

    @ui_exposed
    def restore_history(self, history: list[Prompt], done_count: int, saved: int) -> None:
        """Put in the history of a session restored with loaded=False (arguments as in __init__);
        prompts and items that came meanwhile stay after it. The restored items are shown, not
        added to all_items (the team counts context growth there by index)."""
        items: list[PromptEvent] = []
        for prompt in history:
            items.extend(prompt.items())
        if history and self.first_prompt is None:
            self.first_prompt = history[0].text
        if self._prompts:  # numbered before the log's end was known
            shift = done_count + len(history) - saved - self._prompts[0]._seq
            for prompt in self._prompts:
                prompt._seq += shift
            for item in self._all_items:
                if item.n is not None:
                    item.n += shift * history_store.PROMPT_STEP
        self._prompts = [*history, *self._prompts]
        self._done_count = done_count
        self._saved = saved
        self.flat_history = [*items, *self.flat_history][-self.history_shown:]
        self.loaded = True
        self._history_ready.set()

    async def delete_files(self) -> None:
        """Delete what is stored of the session; a save under way ends first, a later one does nothing."""
        async with self._persist_lock:
            self._deleted = True
            await self._kv.delete_list(history_store.running_key(self.id))
            await asyncio.to_thread(history_store.remove, self._storage_session._engine.cwd, self.id)

    @ui_exposed
    def start_in_background(self) -> None:
        if self.tab_settings.backend:
            # Set here, not only in the task: the client must not see the empty lists as the answer.
            self.options_loading = True
            self._start_task = self.create_task(self._execute_engine())

    @ui_exposed
    async def stop_engine(self) -> None:
        """Close the agent process; the next prompt starts a fresh one (empty context)."""
        await self._close_infra_session()
        self._engine_ready.clear()

    @ui_exposed
    async def restart_engine(self) -> None:
        """Start a fresh agent process (empty context) for this session; history and workspace stay."""
        await self._close_infra_session()
        # The cancelled engine task leaves _engine_ready set; a waiter must wait for the new one.
        self._engine_ready.clear()
        self.start_in_background()

    @staticmethod
    def is_session_lost(failure: Optional[str]) -> bool:
        """The failure means the agent process (or its session) is gone, not that the request was bad."""
        text = (failure or "").lower()
        return any(s in text for s in ("resource not found", "process died", "terminated by signal",
                                        "process exited before finishing", "exited unexpectedly",
                                        "start a new session"))

    @ui_exposed
    async def update_settings(
        self,
        model: Optional[str] = None,
        effort: Optional[str] = None,
        backend: Optional[str] = None,
        readonly_mode: Optional[bool] = None,
        draft_prompt: Optional[str] = None,
        position: Optional[int] = None,
    ) -> None:
        old = self.tab_settings
        backend = backend or old.backend
        backend_changed = backend != old.backend
        if backend_changed:
            if self.is_streaming:
                raise RuntimeError("Can't switch backend while the agent is running.")
            # Model/effort ids are backend-specific; carrying them over would just be rejected.
            model = effort = None
            self.options_loading = True  # before the new backend is seen, see start_in_background
        self.tab_settings = TabSettings(
            model=model or None,
            effort=effort or None,
            backend=backend,
            readonly_mode=readonly_mode,
            draft_prompt=draft_prompt or None,
            position=position,
        )
        await self._persist()
        if backend_changed:
            await self._close_infra_session()
            self.available_models, self.available_efforts = [], []
            self.current_model = self.current_effort = None
            self.options_error = None
            self.options_auth_required = False
            self.start_in_background()

    @ui_exposed
    async def remove_waiting_message(self, message_id: str) -> None:
        """Drop a waiting message (it isn't sent). Nothing if it is gone already (sent or removed)."""
        kept = [m for m in self.waiting_messages if m.id != message_id]
        if len(kept) == len(self.waiting_messages):
            return
        self._waiting_context.pop(message_id, None)
        self.waiting_messages = kept
        if not kept:
            self._waiting_since = None
        await self._persist()

    @ui_exposed
    async def steer(self, text: str) -> bool:
        """Inject `text` into the running turn (see IAgentEngine.steer); False if it wasn't."""
        if not self.is_streaming or self._infra_session is None:
            return False
        return await self._infra_session.steer(text)

    @ui_exposed
    async def interrupt(self) -> dict:
        """Stop the running turn. Waiting messages are not sent: they are returned for the composer
        of the client that stopped ({"text": their texts joined by new lines, "attachments": [...]})."""
        self._interrupted = True
        waiting = self._take_waiting()
        for m in waiting:
            self._waiting_context.pop(m.id, None)
        if waiting:
            await self._persist()
        if self._infra_session:
            await self._infra_session.interrupt()
        return {"text": "\n".join(m.text for m in waiting),
                "attachments": [a.model_dump(mode="json") for m in waiting for a in m.attachments]}

    def _show(self, event: PromptEvent) -> None:
        """Add a timeline item; the UI list keeps the last history_shown (up to HISTORY_TRIM_CHUNK more between trims)."""
        self._all_items.append(event)
        self.flat_history.append(event)
        if len(self.flat_history) >= self.history_shown + HISTORY_TRIM_CHUNK:
            for _ in range(HISTORY_TRIM_CHUNK):
                self.flat_history.pop(0)

    def _apply_context_usage(self, usage: tuple[int, int] | None) -> None:
        used, window = usage or (None, None)
        self.context_used, self.context_window = (used, window) if window and window > 0 else (None, None)

    def _apply_options(self, opts: EngineOptions) -> None:
        self.available_models = opts.models
        self.available_efforts = opts.efforts
        self.current_model = opts.current_model
        self.current_effort = opts.current_effort

    def _read_older(self, before: int, count: int) -> list[dict]:
        """Up to `count` items of the log numbered under `before`, newest first (blocking)."""
        found: list[dict] = []
        step = history_store.PROMPT_STEP
        for line in history_store.prompts_before(self._storage_session._engine.cwd, self.id, -(-before // step)):
            rows = [r for r in self._log_rows(line) if r[0] < before]
            found += self._log_items(rows[-(count - len(found)):])[::-1]
            if len(found) >= count:
                break
        return found

    def _read_newer(self, after: int, end: int, count: int) -> list[dict]:
        """Up to `count` items of the log numbered over `after`, of prompts under the seq `end`, oldest first (blocking)."""
        found: list[dict] = []
        for line in history_store.prompts_from(self._storage_session._engine.cwd, self.id, max(after, 0) // history_store.PROMPT_STEP):
            if line["seq"] >= end or len(found) >= count:
                break
            rows = [r for r in self._log_rows(line) if r[0] > after]
            found += self._log_items(rows[:count - len(found)])
        return found

    def _log_rows(self, line: dict) -> list[tuple[int, dict]]:
        """The timeline items of a line of the log with their numbers, as stored, oldest first; none if it is damaged."""
        try:
            first = line["seq"] * history_store.PROMPT_STEP
            events = [(first + i, e) for i, e in enumerate(line.pop("events"), 1) if e["type"] not in _NOT_SHOWN]
            return [(first, _plain(Prompt.model_validate(line).user_item())), *events]
        except Exception:
            logger.warning("Failed to parse prompt in agent session %s", self.id, exc_info=True)
            return []

    def _log_items(self, rows: list[tuple[int, dict]]) -> list[dict]:
        try:
            return [_plain(PromptEvent.model_validate({**row, "n": n})) for n, row in rows]
        except Exception:
            logger.warning("Failed to parse prompt in agent session %s", self.id, exc_info=True)
            return []

    def _rows_back(self, unsaved: list[Prompt], done_count: int) -> Iterator[tuple[int, dict]]:
        """All timeline items with their numbers, newest first: the prompts not in the log yet, then the log
        under `done_count` (blocking)."""
        for prompt in reversed(unsaved):
            yield from ((i.n, _plain(i)) for i in reversed(prompt.items()))
        if not done_count:
            return
        for line in history_store.prompts_before(self._storage_session._engine.cwd, self.id, done_count):
            yield from reversed(self._log_rows(line))

    async def _persist(self) -> None:
        """Save what changed since the last save. A task of its own: a cancelled caller doesn't stop it halfway."""
        await self._history_ready.wait()
        await asyncio.shield(asyncio.create_task(self._save()))

    async def _save(self) -> None:
        async with self._persist_lock:
            if self._deleted:
                return
            try:
                if self._keep_running:  # before a new prompt writes there: it can have the same number
                    await self._save_locked(aside=True)
                await self._save_locked()
            except Exception:
                logger.warning("Failed to persist agent session %s", self.id, exc_info=True)

    async def _save_locked(self, aside: bool = False) -> None:
        """aside: only the prompts that are over, then the running list is put aside, not deleted."""
        # The prompts and the settings as they are at one moment: a waiting message is in one of them.
        running = history_store.running_key(self.id)
        prompts = self._prompts[self._saved:]
        if aside:
            prompts = list(itertools.takewhile(lambda p: not p.in_progress, prompts))
        ts = self.tab_settings
        settings = {
            "id": self.id,
            "name": self.name,
            "cwd": self.cwd,
            "workspace": self.workspace,
            "member_id": self.member_id,
            "member_kind": self.member_kind,
            "acp_session_id": self._acp_session_id,
            "tab_settings": {
                "model": ts.model,
                "effort": ts.effort,
                "backend": ts.backend,
                "readonly_mode": ts.readonly_mode,
                "draft_prompt": ts.draft_prompt,
                "position": ts.position,
            },
            "format": history_store.FORMAT,
            "first_prompt": self.first_prompt,
            **({"waiting": [m.model_dump(mode="json") for m in self.waiting_messages]} if self.waiting_messages else {}),
            "done_count": 0,
            "current": None,
        }
        # The running prompt: its new and changed events only. One that took waiting messages is noted
        # there before they leave the meta file, even if it is over by now.
        lines: list[list[str]] = []
        written: list[tuple[Prompt, set[int], str]] = []
        for seq, prompt in enumerate(prompts, self._done_count):
            if not aside and (prompt.in_progress or prompt._took):
                places, head = prompt.dump_events(prompt._unsaved), prompt.dump_head()
                if head != prompt._saved_head:
                    lines.append([f'{{"seq": {seq}, "i": -1, "took": {json.dumps(prompt._took)}, "prompt": ', head, "}"])
                lines += [[f'{{"seq": {seq}, "i": {i}, "event": ', prompt._texts[i], "}"] for i in sorted(places)]
                written.append((prompt, places, head))
        if lines:
            self._running_left = True
            try:
                await self._kv.append(running, *lines)
            except BaseException:
                for prompt, places, _ in written:
                    prompt._unsaved.update(places)
                raise
            for prompt, _, head in written:
                prompt._saved_head = head

        # Finished prompts go to the log once, in order.
        for prompt in prompts:
            if prompt.in_progress:
                break
            missing = [i for i in range(len(prompt.events)) if i not in prompt._texts]  # read from disk
            for n in range(0, len(missing), 50):
                prompt.dump_events(missing[n:n + 50])
                await asyncio.sleep(0)
            places = prompt.dump_events(prompt._unsaved)
            try:
                await self._kv.append(history_store.log_key(self.id), prompt.log_line(self._done_count), sync=True)
            except BaseException:
                prompt._unsaved.update(places)
                raise
            self._done_count += 1
            self._saved += 1
            prompt._texts = {}

        settings["done_count"] = self._done_count
        meta = json.dumps(settings, ensure_ascii=False)
        if meta != self._saved_meta:
            root = self._storage_session._engine.cwd
            await asyncio.to_thread(history_store.write_atomic, history_store.meta_path(root, self.id), meta)
            self._saved_meta = meta
        if aside:
            await asyncio.to_thread(history_store.put_aside, self._storage_session._engine.cwd, self.id)
            self._keep_running = False
        elif self._running_left and self._saved == len(self._prompts):
            await self._kv.delete_list(running)
            self._running_left = False

    async def _execute_engine(self) -> None:
        """Lifecycle loop: start engine, sync options, relay events; restart on crash."""
        self._engine_ready.clear()
        self.options_loading = True
        self.options_error = None
        self.options_auth_required = False
        try:
            while True:
                engine = None
                jail = None
                try:
                    if not self.cwd:
                        raise RuntimeError("No working directory for agent session — open a project first.")
                    backend = self.tab_settings.backend
                    if not backend:
                        raise RuntimeError("No agent selected for this session.")
                    harness_env = harness_catalog._launch_env(backend)
                    hidden: list[str] = []
                    if self.member_id:
                        # Team member: its agent's own memory is hidden in the jail (mrgr keeps its memory).
                        isolated = (await jail_engines.get_engine()).capabilities.isolated
                        hidden, info = await asyncio.to_thread(self._member_memory, backend, isolated)
                        self._member_memory_info = info
                        if self._member_memory_hook is not None:
                            try:
                                self._member_memory_hook(info)
                            except Exception:
                                logger.debug("member memory hook failed", exc_info=True)
                        from agent.app.agent import agent_home
                        harness_env = {**harness_env, **agent_home.memory_env(backend)}
                    if acp_registry.get(backend) is None:
                        await acp_registry.refresh(force=True)
                    command, env = await acp_registry.resolve_command(backend)  # raises when not in the registry
                    # Every start, existing homes too: the harness's own permission checks let mrgr through.
                    await asyncio.to_thread(acp_registry.allow_mrgr, backend, {**harness_env, **env})
                    talker = self.member_kind == "talker"
                    if talker:
                        await asyncio.to_thread(os.makedirs, self.run_cwd, exist_ok=True)
                    doer = self.member_kind == "doer"
                    resume_id = self._acp_session_id if doer else None
                    engine = AcpAgentEngine(command=command, cwd=self.run_cwd, session_id=self.id, env={**harness_env, **env},
                                            hidden=hidden, mrgr_only=talker,
                                            ask_first_mode=mrgr_allow.ask_first_mode(backend) if talker else None,
                                            resume_id=resume_id, self_turns=not doer)
                    await engine.start()
                    self._resumed = engine.resumed
                    if doer and engine.acp_session_id != self._acp_session_id:
                        self._acp_session_id = engine.acp_session_id
                        await self._persist()
                    jail = jails.add(self, self._project, engine)  # browsers' localhost, inspection shells
                    self._infra_session = engine
                    self._engine_generation += 1
                    self._workspace_guide_sent = False
                    self._apply_options(await engine.options())
                    self._apply_context_usage(engine.context_usage)  # a new engine: drop the old one's
                    self.options_loading = False
                    self.options_error = None
                    self.options_auth_required = False
                    self._engine_ready.set()
                    async for event in engine.listen_events():
                        if isinstance(event, OptionsChanged):
                            self._apply_options(event.options)
                        elif isinstance(event, EngineCrashed):
                            await self._push_notice(f"**Agent crashed:** {event.message}")
                            break  # → restart
                        elif isinstance(event, EngineNotice):
                            await self._push_notice(event.message)
                        elif isinstance(event, SelfStartedTurn):
                            self._start_self_turn(engine)
                        elif isinstance(event, ContextUsageChanged):
                            self._apply_context_usage(event.usage)
                        elif isinstance(event, ToolCallFinished):
                            await self._on_tool_finished(engine, event)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    logger.warning("Engine failed for agent session %s", self.id, exc_info=True)
                    self.options_error = error_text(e)
                    self.options_auth_required = is_auth_error(e)
                    self.options_loading = False
                    return  # startup failure — don't restart
                finally:
                    if jail is not None:
                        jails.remove(jail)
                    self._infra_session = None
                    self._engine_ready.clear()
                    if engine is not None:
                        await engine.interrupt()
                        await engine.close()
                await asyncio.sleep(1)
        finally:
            self._engine_ready.set()  # unblock any waiters on cancel or failure

    @staticmethod
    def _member_memory(backend: str, isolated: bool) -> tuple[list[str], dict]:
        """(paths to hide in the member's jail, {"isolation": hidden | unknown | no_jail, "hidden": [~/...]})."""
        from agent.app.agent import agent_home
        paths = agent_home.memory_paths(backend)
        home = agent_home.home_dir(backend)
        shown = ["~/" + os.path.relpath(p, home) + ("/" if os.path.isdir(p) else "") for p in paths]
        if not paths:
            return [], {"isolation": "unknown", "hidden": []}
        if not isolated:
            return [], {"isolation": "no_jail", "hidden": shown}
        return paths, {"isolation": "hidden", "hidden": shown}

    async def _get_infra_session(self) -> IAgentEngine:
        if self._infra_session is None:
            if not self.tab_settings.backend:
                # Nothing would ever start the engine: the prompt would wait forever (stuck streaming).
                raise RuntimeError("No agent is selected for this session: pick one and send the prompt again.")
            if self._start_task is None or self._start_task.done():
                self.start_in_background()
            await self._engine_ready.wait()
        if self._infra_session is None:
            raise RuntimeError(self.options_error or "Agent engine is not running.")
        return self._infra_session

    async def _close_infra_session(self) -> None:
        task, self._start_task = self._start_task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _push_notice(self, text: str) -> None:
        event = PromptEvent(type=PromptEventType.TEXT, content=text)
        self._show(event)
        if self._prompts and self._prompts[-1].in_progress:
            self._prompts[-1].push_event(event)  # only prompts are persisted
            await self._persist()

    async def _worktree_in(self, container):
        """This session's worktree in container (None: container is not a managed repository, or
        the session works in no worktree, a team talker). A team member's comes from the team."""
        if self._worktree_getter is not None:
            return await self._worktree_getter(container)
        from agent.app.repository.managed.managed_repository_session import ManagedRepositorySession
        if isinstance(container, ManagedRepositorySession):
            return await container.repo.worktree(self.id)
        return None

    async def _container_of(self, user_session: Optional["Session"]):
        container = user_session.container if user_session else None
        if container is None and self._container_getter is not None:
            try:
                container = await self._container_getter()
            except Exception:
                logger.debug("container for agent session %s unavailable", self.id, exc_info=True)
        return container

    async def _prompt_files(self, attachments: list[str] | None) -> list[PromptFile]:
        """Uploaded files (ids) attached to a new prompt."""
        if not attachments:
            return []
        store = attachments_store.store_for(self._project or "")
        prompt_id = uuid.uuid4().hex[:12]
        attached = await asyncio.to_thread(store.attach, attachments, prompt_id)
        # Like members: a read-only copy in the session's own folder (visible in its jail).
        return [PromptFile(attachment=a, path=(await asyncio.to_thread(store.deliver, a, self.run_cwd, prompt_id))
                           if self.cwd else store.file_path(a)) for a in attached]

    # -- waiting messages: sent while a turn runs, they go in at its next tool boundary ---------

    async def _add_waiting(self, message: str, context_files: list[str] | None, context_refs: list[ContextRef],
                           session: "Session" = None, attachments: list[str] | None = None) -> None:
        shown: list[Attachment] = []
        if attachments:
            store = attachments_store.store_for(self._project or "")
            ids = list(dict.fromkeys(a for a in attachments if a))
            attachments_store.check_count(len(ids))
            shown = await asyncio.to_thread(lambda: [store.get(a) for a in ids])
        msg = WaitingMessage(id=uuid.uuid4().hex[:12], text=message, attachments=shown,
                             at=datetime.now(timezone.utc).isoformat())
        self._waiting_context[msg.id] = (list(context_files or []), list(context_refs))
        if session is not None:
            self._waiting_session = session
        if not self.waiting_messages:
            self._waiting_since = asyncio.get_running_loop().time()
        self.waiting_messages = [*self.waiting_messages, msg]
        await self._persist()
        if not self.is_streaming:
            await self._send_waiting(session)  # no turn to wait for (it ended in between)

    def _take_waiting(self) -> list[WaitingMessage]:
        """The waiting messages, oldest first; the list is empty afterwards."""
        batch, self.waiting_messages = list(self.waiting_messages), []
        self._waiting_since = None
        return batch

    async def _on_tool_finished(self, engine: IAgentEngine, event: ToolCallFinished) -> None:
        """A tool call of the running turn finished: if messages wait (sent before it finished) and no
        other tool call runs, cancel the turn here; its end sends them (_run_prompt_task). Plain
        session/cancel at a tool boundary, so it works the same with every agent."""
        if (not self.waiting_messages or self._waiting_since is None or event.at <= self._waiting_since
                or event.running or self._steering or self._interrupted or not self.is_streaming
                or self._self_turn_prompt is not None or self._tool_running() or self._infra_session is not engine):
            return
        self._steering = True
        logger.info("agent session %s: cutting the turn for %d waiting message(s)", self.id, len(self.waiting_messages))
        await engine.interrupt()

    async def _on_detached(self) -> None:
        await super()._on_detached()
        await self._close_infra_session()

    async def _send_waiting(self, user_session: "Session" = None, cut: bool = False) -> None:
        """Send the waiting messages as the next prompt: one timeline item, their texts joined.
        `cut`: the turn before was cancelled for them after a tool call (the agent is told to go on)."""
        self.is_streaming = True  # nothing else starts in between
        batch = self._take_waiting()
        if not batch:
            self.is_streaming = False
            return
        user_session = user_session or self._waiting_session
        self._waiting_session = None
        contexts = [self._waiting_context.pop(m.id, ([], [])) for m in batch]
        context_files = list(dict.fromkeys(f for files, _ in contexts for f in files))
        refs: dict = {}
        for _, rs in contexts:
            for r in rs:
                refs.setdefault((r.type, r.id, r.env), r)
        try:
            await self._bind_cwd(user_session)
            files = await self._prompt_files([a.id for m in batch for a in m.attachments])
            await self._start_prompt("\n\n".join(m.text for m in batch), context_files or None, list(refs.values()),
                                     user_session, files, handoff=True, cut=cut)
            self._prompts[-1]._took = [m.id for m in batch]
        except Exception as e:
            logger.exception("waiting messages of agent session %s could not be sent", self.id)
            # Kept: they go with the next message the user sends (or can be removed).
            self.waiting_messages = [*batch, *self.waiting_messages]
            for m, ctx in zip(batch, contexts):
                self._waiting_context[m.id] = ctx
            self.is_streaming = False
            self._show(PromptEvent(type=PromptEventType.ERROR, content=error_text(e)))
            await self._persist()

    def _send_restored_waiting(self) -> None:
        """After a restart: messages that were waiting when the agent stopped go out now."""
        if self.waiting_messages and not self.is_streaming and self.member_id is None:
            self.is_streaming = True
            self.create_task(self._send_waiting())

    def _tools_completed(self) -> int:
        """Tool calls of the current turn that have finished."""
        prompt = self._prompts[-1] if self._prompts else None
        return sum(1 for e in (getattr(prompt, "events", None) or [])
                   if e.type == PromptEventType.TOOL_USE and e.tool_status in ("completed", "failed"))

    def _tool_running(self) -> bool:
        """A tool call of the current turn hasn't finished. ACP agents report it; others report no
        status, so they never wait. Claude's adapter keeps a running call "pending" until it
        completes (no "in_progress"), and permissions are pre-approved (acp.py), so "pending"
        means running too."""
        prompt = self._prompts[-1] if self._prompts else None
        return any(e.type == PromptEventType.TOOL_USE and e.tool_status in ("pending", "in_progress")
                   for e in (getattr(prompt, "events", None) or []))

    async def _bind_cwd(self, session: "Session" = None) -> None:
        if not self.cwd:
            # Sessions saved before cwd was recorded: bind to the open project now.
            from agent.app.project import _container_cwd
            self.cwd = _container_cwd(session)
            if self.cwd:
                await self._persist()
                await self._close_infra_session()  # a start without cwd already failed

    async def _start_prompt(self, message: str, context_files: list[str] | None, context_refs: list[ContextRef],
                            session: "Session" = None, files: list[PromptFile] | None = None,
                            list_files: bool = True, *, title: str = "",
                            incoming: list[IncomingItem] | None = None, handoff: bool = False,
                            cut: bool = False) -> None:
        """Start a turn. `files` go with it: listed in the prompt (unless the caller's text lists
        them itself: team deliveries) and their images inline when the agent takes images.
        A prompt mrgr composed (not typed by a person) passes what arrived (`incoming`) or a one-line
        `title`: the timeline shows that; the full text sent is stored as `sent` once rendered.
        `handoff`: the waiting messages follow the turn that just ended (still streaming); `cut`: that
        turn was cancelled for them."""
        if self.is_streaming and self._self_turn_prompt is None and not handoff:
            raise RuntimeError("Agent is still running. Call interrupt() before sending a new prompt.")
        files = list(files or [])
        await self._bind_cwd(session)

        # A turn the agent started by itself (e.g. a startup notice right after the session opened)
        # doesn't refuse the prompt: the engine runs the prompt once that turn is over, and the
        # prompt's own end (not that turn's) ends the streaming state and calls the turn-end hook.
        self._self_turn_prompt = None
        self.is_streaming = True
        self._interrupted = False
        if not self._is_reminder:
            self._hand_in_reminders = 0
        shown = [f.attachment for f in files]
        incoming = list(incoming or [])
        composed = bool(incoming or title)
        visible = incoming_text(incoming) if incoming else (title or message)
        user = PromptEvent(type=PromptEventType.USER, content=visible, attachments=shown,
                           composed=composed, incoming=incoming,
                           context_files=list(context_files or []), context_refs=list(context_refs),
                           n=self._next_seq * history_store.PROMPT_STEP)
        self._show(user)
        prompt = Prompt(text=visible, in_progress=True, attachments=shown, sent_at=user.event_datetime,
                        composed=composed, incoming=incoming)
        prompt._seq = self._next_seq
        self._prompts.append(prompt)
        if self.first_prompt is None:
            self.first_prompt = visible
        self.create_task(self._run_prompt_task(prompt, message, context_files, context_refs, session,
                                               files, list_files, user=user, cut=cut))

    async def _start_work(self, user_session: Optional["Session"]) -> None:
        """Managed repos: the prompt's worktree is the agent's while the prompt runs (nobody lands,
        returns or drops its delivery meanwhile). Refused (the prompt fails) while the user's
        operation runs on it or another agent works in it."""
        from agent.app.repository.managed.state import WorktreeBusyError
        container = await self._container_of(user_session)
        try:
            worktree = await self._worktree_in(container) if container is not None else None
            if worktree is None or not hasattr(worktree, "start_work"):
                return  # not a managed repository, or a talker
            await worktree.start_work(self.id)
        except WorktreeBusyError:
            raise
        except Exception:
            logger.warning("worktree of agent session %s unavailable", self.id, exc_info=True)
            return
        self._working_in = worktree

    def _start_self_turn(self, engine: IAgentEngine) -> None:
        """The agent started a turn by itself: shown and recorded like a prompt's turn, labelled as such.
        If a prompt is starting right now, the engine gives that turn's events to the prompt instead."""
        if self.is_streaming:
            return
        self.is_streaming = True
        self._interrupted = False
        user = PromptEvent(type=PromptEventType.USER, content=SELF_TURN_TITLE, source="self", composed=True,
                           n=self._next_seq * history_store.PROMPT_STEP)
        self._show(user)
        prompt = Prompt(text=SELF_TURN_TITLE, in_progress=True, sent_at=user.event_datetime, composed=True)
        prompt._seq = self._next_seq
        self._prompts.append(prompt)
        self._self_turn_prompt = prompt
        if self._self_turn_hook is not None:
            try:
                self._self_turn_hook(self)
            except Exception:
                logger.debug("self-turn hook failed", exc_info=True)
        if not self._self_turns_allowed:
            # Shown, then stopped: the agent may not touch its worktree without a prompt of ours.
            logger.info("agent session %s: self-started turn stopped (only talkers take them)", self.id)
            self._interrupted = True
            self.create_task(engine.interrupt())
        self.create_task(self._run_self_turn(prompt, engine))

    _MAX_HAND_IN_REMINDERS = 2

    async def _run_prompt_task(
        self, prompt: Prompt, message: str, context_files: list[str] | None,
        context_refs: list[ContextRef], user_session: "Session",
        files: list[PromptFile] | None = None, list_files: bool = True,
        user: Optional[PromptEvent] = None, cut: bool = False,
    ):
        from agent.log import rpc as logger

        async def _flip_to_working():
            await asyncio.sleep(5)
            prompt.phase = "working"

        phase_task = asyncio.create_task(_flip_to_working())
        cancelled = False
        follow_up: Optional[str] = None
        stop_reason: Optional[str] = None
        failure: Optional[str] = None
        reminder, self._is_reminder = self._is_reminder, False
        if not reminder:  # a hand-in reminder continues the same request
            self._request_started_at = time.time()
        try:
            session = await self._get_infra_session()
            await self._start_work(user_session)
            managed = await self._managed_context(user_session)
            images, inline = await attachments_store.inline_images(session, files or [])
            from agent.app.context_filter import drop_vault_files
            from agent.app.project_catalog import catalog
            context_files = drop_vault_files(context_files, catalog.projects.get(self._project or ""))
            enriched = prompts.render(
                "prompt.md.j2",
                message=message,
                files=attachments_store.prompt_file_list(files or [], inline) if list_files else [],
                managed=managed,
                readonly_mode=bool(self.tab_settings.readonly_mode),
                first=bool(self._prompts) and self._prompts[0] is prompt,
                cut=cut,
                context_files=context_files or [],
                terminals=[r for r in context_refs if r.type == ContextRefType.TERMINAL],
                browsers=[r for r in context_refs if r.type == ContextRefType.BROWSER],
                services=[r for r in context_refs if r.type == ContextRefType.SERVICE],
                tasks=[r for r in context_refs if r.type == ContextRefType.TASK],
            )
            if enriched != prompt.text:
                # What mrgr added: kept with the item (it streams to the UI as a patch) and the prompt.
                prompt.sent = enriched
                if user is not None:
                    user.sent = enriched
            async for event in session.run_prompt(enriched, model=self.tab_settings.model, effort=self.tab_settings.effort, readonly_mode=bool(self.tab_settings.readonly_mode), images=images):
                if event.type == PromptEventType.DONE:
                    stop_reason = event.stop_reason
                elif event.type == PromptEventType.ERROR:
                    failure = event.content
                prompt.push_event(event)
                if event.type == PromptEventType.PROGRESS:
                    self.thinking_dots = (self.thinking_dots % 3) + 1
                elif event.type not in (PromptEventType.DONE, PromptEventType.USER) or event.source == "steer":
                    # A message steered into the turn shows in the timeline; the turn's own
                    # prompt doesn't (the message it came from is already there).
                    self.thinking_dots = 0
                    self._show(event)
                await self._persist()
            if managed is not None and not self._interrupted and not self.waiting_messages:
                follow_up = await self._hand_in_reminder(user_session)
        except asyncio.CancelledError:
            cancelled = True
            prompt.push_event(PromptEvent(type=PromptEventType.DONE))
            await self._persist()
            raise
        except Exception as e:
            logger.exception("Error in AgentSession %s run_prompt task", self.id)
            # Otherwise failures like "agent needs auth" end the turn with no visible output.
            failure = error_text(e)
            error = PromptEvent(type=PromptEventType.ERROR, content=failure, auth_required=is_auth_error(e))
            prompt.push_event(error)
            self._show(error)
            prompt.push_event(PromptEvent(type=PromptEventType.DONE))
            await self._persist()
            if self.is_session_lost(failure):
                # The agent's own session is gone while its process lives on (e.g. Claude Code was
                # killed inside the ACP adapter): every further prompt would fail the same way.
                # A fresh process gets a new session; the next prompt works again.
                await self._push_notice("**Agent session lost:** restarting the agent; the next prompt starts a fresh context.")
                await self.restart_engine()
        finally:
            phase_task.cancel()
            self.thinking_dots = 0
            cut, self._steering = self._steering, False
            await self._end_work()
            # Messages wait: they go in next, and the session stays busy across the handoff.
            handoff = not cancelled and self.member_id is None and bool(self.waiting_messages)
            if not handoff:
                self.is_streaming = False
        if handoff:
            await self._send_waiting(user_session, cut=cut)
            return
        if not follow_up and self.member_id is None:
            # The request is over (no hand-in reminder follows): tell the user.
            try:
                await self._notify_turn_end(prompt, stop_reason, failure, user_session)
            except Exception:
                logger.exception("notification for agent session %s failed", self.id)
        if not follow_up and self._turn_end_hook is not None:
            # Team members: the scheduler decides what comes next (it notifies on its own terms).
            interrupted = self._interrupted or stop_reason == "cancelled"
            self.create_task(self._turn_end_hook(self, prompt, stop_reason, failure, interrupted))
        if follow_up:
            self._hand_in_reminders += 1
            self._is_reminder = True
            try:
                await self._start_prompt(follow_up, None, [], user_session, title="Hand-in reminder")
            except Exception:
                self._is_reminder = False
                logger.exception("hand-in reminder for agent session %s failed", self.id)

    _STOP_REASON_FAILURES = {
        "max_tokens": "Stopped: the response hit the token limit.",
        "max_turn_requests": "Stopped: too many requests in one turn.",
        "refusal": "The agent refused to continue.",
    }

    async def _run_self_turn(self, prompt: Prompt, engine: IAgentEngine) -> None:
        stop_reason: Optional[str] = None
        try:
            async for event in engine.self_turn_events():
                if event.type == PromptEventType.DONE:
                    stop_reason = event.stop_reason
                prompt.push_event(event)
                if event.type == PromptEventType.PROGRESS:
                    self.thinking_dots = (self.thinking_dots % 3) + 1
                elif event.type not in (PromptEventType.DONE, PromptEventType.USER) or event.source == "steer":
                    self.thinking_dots = 0
                    self._show(event)
                await self._persist()
            if prompt.in_progress:
                prompt.push_event(PromptEvent(type=PromptEventType.DONE))
                await self._persist()
        except asyncio.CancelledError:
            prompt.push_event(PromptEvent(type=PromptEventType.DONE))
            await self._persist()
            raise
        except Exception:
            logger.exception("self-started turn of agent session %s failed", self.id)
            prompt.push_event(PromptEvent(type=PromptEventType.DONE))
            await self._persist()
        finally:
            taken_over = self._self_turn_prompt is not prompt
            if not taken_over:
                self._self_turn_prompt = None
                self.thinking_dots = 0
                self.is_streaming = False
        if taken_over:
            return  # a prompt of ours started meanwhile: its end is the turn end
        if self._turn_end_hook is not None:
            # Team members: usage, state, queued messages (no reply: nobody wrote).
            self.create_task(self._turn_end_hook(self, prompt, stop_reason, None, self._interrupted))

    async def _end_work(self) -> None:
        """The prompt's worktree is free again (start_work())."""
        worktree, self._working_in = self._working_in, None
        if worktree is None:
            return
        try:
            await worktree.end_work(self.id)
        except Exception:
            logger.warning("ending the work of agent session %s in its worktree failed", self.id, exc_info=True)

    async def _managed_context(self, user_session: Optional["Session"]) -> Optional[dict]:
        """Guardrails for agents in a managed repo's session workspace: how to hand in, plus
        review feedback / conflicts. The session is synced with the branch first."""
        if not self.workspace:
            return None
        ctx = {"branch": self.workspace, "path": self.cwd, "guide": not self._workspace_guide_sent,
               "behind": 0, "changes": 0, "conflicts": [], "chain_conflicts": [], "chain_hint": "",
               "resolving": None, "notices": [], "deploy_envs": [], "manage_envs": [], "member": None}
        if self._member_context is not None:
            # Team member: its active task's worktree is where it works (see member_workspace.md.j2).
            try:
                ctx["member"] = self._member_context()
                active = (ctx["member"] or {}).get("active")
                if active and active.get("path"):
                    ctx["path"] = active["path"]
            except Exception:
                logger.debug("member context of %s unavailable", self.id, exc_info=True)
        project = user_session.project if user_session else None
        if project is not None:
            ctx["deploy_envs"] = sorted(e.name for e in project.deployment.envs.values() if e.allows_worktree_deploy)
            ctx["manage_envs"] = sorted(e.name for e in project.deployment.envs.values() if e.allows_agent_manage_explicitly)
        container = await self._container_of(user_session)
        try:
            worktree = await self._worktree_in(container) if container is not None else None
            if worktree is not None:  # None: not a managed repository, or a talker
                ctx.update(await self._managed_status(worktree))
        except Exception as e:
            # The prompt still runs, without the status (ctx keeps its defaults).
            logger.warning("managed status for agent session %s failed: %r", self.id, e, exc_info=True)
        # TODO: this should be moved to plce where we actually send it
        self._workspace_guide_sent = True
        return ctx

    async def _managed_status(self, worktree) -> dict:
        """The worktree's state for the workspace guide, after bringing it up to date with the branch."""
        try:
            # The agent always starts a request from the branch as the user has it now.
            await worktree.sync()
        except SyncConflictError:
            pass  # reported below as conflicts in its own work
        status = await worktree.refresh()
        chain = {}
        if status.handed_in:
            try:
                chain = await worktree.chain_conflicts()
            except Exception:
                logger.debug("chain conflicts of agent session %s failed", self.id, exc_info=True)
        return dict(behind=status.behind, changes=status.changes, conflicts=worktree.conflicts,
                    chain_conflicts=chain.get("changes") or [], chain_hint=chain.get("hint") or "",
                    resolving=status.resolving,
                    notices=[text for r in worktree._pop_reviews()
                             if (text := prompts.render("review_feedback.md.j2", result=r))])

    async def _hand_in_reminder(self, user_session: Optional["Session"]) -> Optional[str]:
        """Managed repos: the agent finished a request with changes it didn't hand in. Returns
        the follow-up prompt asking it to hand them in under a name of its own (None: nothing
        to hand in, files still have conflict markers, or it was reminded enough already)."""
        if self._hand_in_reminders >= self._MAX_HAND_IN_REMINDERS:
            return None
        container = await self._container_of(user_session)
        try:
            worktree = await self._worktree_in(container) if container is not None else None
            if worktree is None:
                return None
            await worktree.refresh()
            status = await worktree.refresh()
        except Exception:
            logger.exception("hand-in check of agent session %s failed", self.id)
            return None
        if not status.changes or worktree.conflicts or getattr(worktree, "_no_hand_in", False):
            return None
        files = ", ".join(f"`{c.path}`" for c in worktree.changes[:10]) or f"{status.changes} file(s)"
        return (f"You finished without handing in your changes ({files}). Hand them in now, with a name "
                "that says what the change does (one line, imperative, e.g. \"Add usage section to README\"):\n"
                "`mrgr worktree commit \"<name>\"`\n"
                "Do not edit any files. Then stop.")

    def _label(self, prompt: Prompt) -> str:
        if self.name:
            return self.name
        text = " ".join((prompt.text if prompt else "").split())
        return (text[:60] + "…") if len(text) > 60 else (text or "Agent")

    @staticmethod
    def _last_text(prompt: Prompt) -> str:
        for event in reversed(prompt.events):
            if event.type == PromptEventType.TEXT and event.content.strip():
                return event.content
        return ""

    def _project_location(self) -> tuple[Optional[str], Optional[str]]:
        from agent.app.project_catalog import catalog
        for project in catalog.projects.values():
            if any(s is self or s.id == self.id for s in project.agent_sessions):
                return project.path, project.managed_repo_url
        return None, None

    async def _notify_turn_end(self, prompt: Prompt, stop_reason: Optional[str], failure: Optional[str],
                               user_session: Optional["Session"]) -> None:
        """turn_ended / turn_failed / handin_ready for the request that just ended. Nothing when
        the user stopped it."""
        from agent.app.notifications import NotificationCategory, outbox
        if self._interrupted or stop_reason == "cancelled":
            return
        label = self._label(prompt)
        if failure is None and stop_reason in self._STOP_REASON_FAILURES:
            failure = self._STOP_REASON_FAILURES[stop_reason]
        elif failure is None and not stop_reason:
            failure = "The agent process exited before finishing."
        path, managed_repo_url = self._project_location()
        common = dict(project_path=path, managed_repo_url=managed_repo_url, agent_session_id=self.id)
        if failure is not None:
            outbox.emit(NotificationCategory.TURN_FAILED, f"{label} failed", failure,
                        data={"stop_reason": stop_reason or "", "branch": self.workspace or ""}, **common)
            return
        handed_in = await self._handed_in_this_request(user_session)
        if handed_in is not None:
            count, title = handed_in
            noun = "change" if count == 1 else "changes"
            outbox.emit(NotificationCategory.HANDIN_READY, f"{count} {noun} ready for review",
                        f"{label}" + (f" — {title}" if title else ""),
                        data={"count": count, "branch": self.workspace or ""}, **common)
            return
        outbox.emit(NotificationCategory.TURN_ENDED, f"{label} finished", self._last_text(prompt),
                    data={"stop_reason": stop_reason or "", "branch": self.workspace or ""}, **common)

    async def _handed_in_this_request(self, user_session: Optional["Session"]) -> Optional[tuple[int, str]]:
        """Managed repos: (changes waiting for review, latest title) if this request handed work in."""
        if not self.workspace or self._request_started_at is None:
            return None
        container = await self._container_of(user_session)
        try:
            worktree = await self._worktree_in(container) if container is not None else None
            if worktree is None or not worktree._handed_in_since(self._request_started_at):
                return None
            status = await worktree.refresh()
        except Exception:
            logger.debug("hand-in state of agent session %s unavailable", self.id, exc_info=True)
            return None
        if not status.handed_in:
            return None
        return status.handed_in, status.last_handed_in
