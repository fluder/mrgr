from typing import Optional
from datetime import datetime, timezone
from enum import StrEnum
from uuid import uuid4

from common import Observable
from pydantic import BaseModel, Field, PrivateAttr

from .attachment import Attachment
from .context_ref import ContextRef


class IncomingItem(BaseModel):
    """What arrived for a prompt mrgr composed (a team member's inbox delivery): one message,
    task event or review, as it reached the member (the UI shows these, not the composed text)."""
    kind: str = "message"   # the team message kind (message, task event, review, ...)
    sender: str = ""        # display name
    at: str = ""            # ISO time it arrived
    text: str = ""
    task: str = ""
    event: str = ""


class PromptEventType(StrEnum):
    USER = "user"
    TEXT = "text"
    TOOL_USE = "tool_use"
    PROGRESS = "progress"
    LOG = "log"
    DONE = "done"
    TERMINAL_COMMAND = "terminal_command"
    # The turn failed; `content` is the reason.
    ERROR = "error"


class PromptEvent(Observable):
    type: PromptEventType
    content: str = ""
    tool_name: str = ""
    tool_input: dict = Field(default_factory=dict)
    # ACP only, refined in place after emit: "pending" | "in_progress" | "completed" | "failed".
    tool_status: str = ""
    # Result text or unified diff; truncated.
    tool_output: str = ""
    # Length in characters of tool_output before that cut, for the token estimate (a command's output:
    # what the agent received); 0 on items stored before it existed.
    tool_output_chars: int = 0
    # How long the call ran in milliseconds, set once when it completes or fails; 0 = unknown
    # (still running, the agent restarted mid-call, or stored before it existed).
    tool_duration_ms: int = 0
    source: str = ""
    path: str = ""
    event_id: str = Field(default_factory=lambda: str(uuid4()))
    command: str = ""
    explanation: str = ""
    # ERROR only: the agent needs (re)authentication, so the client can offer a login.
    auth_required: bool = False
    # DONE only: why the turn ended (ACP stop reason: end_turn, max_tokens, max_turn_requests,
    # refusal, cancelled); empty when unknown (e.g. the agent process exited mid-turn).
    stop_reason: str = ""
    # DONE only: the turn's token usage as the agent reported it ({input, output, cache_read,
    # cache_write, thought, total}); None when it reports none.
    usage: Optional[dict] = None
    # USER only: files attached to the prompt (UI shows them in the timeline).
    attachments: list[Attachment] = Field(default_factory=list)
    # USER only: the exact text sent to the agent when mrgr added to what `content` shows (the
    # prompt wrapper, a member's seed / reminders / footers); "" when it was sent as shown.
    # Set once the prompt is rendered (after the item is shown).
    sent: str = ""
    # USER only: the prompt was composed by mrgr (inbox delivery, idle reflection, note request,
    # hand-in reminder), not typed by a person: `content` is what arrived (or a one-line title).
    composed: bool = False
    # USER only, composed prompts: the items that arrived with it.
    incoming: list[IncomingItem] = Field(default_factory=list)
    # USER only: the context shared with the message (files, terminals, browsers, services, tasks),
    # so the timeline can show it under the message; empty on items stored before it existed.
    context_files: list[str] = Field(default_factory=list)
    context_refs: list[ContextRef] = Field(default_factory=list)
    # The item's number in its session's history (AgentSession.older_items): it only grows and never
    # changes; None on a notice outside a turn, which is not saved.
    n: Optional[int] = None
    event_datetime: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    # (set, place): every write to a field adds place to the set, for whoever saves the events. Assign
    # tool_input as a whole: a change inside it is not noted.
    _noted: Optional[tuple] = PrivateAttr(default=None)

    def _register_dirty(self) -> None:
        if self._noted is not None:
            self._noted[0].add(self._noted[1])
        super()._register_dirty()
