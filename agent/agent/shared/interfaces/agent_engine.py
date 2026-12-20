from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import AsyncIterator

from agent.shared.types import AgentOption, PromptEvent


@dataclass
class EngineOptions:
    models: list[AgentOption] = field(default_factory=list)
    efforts: list[AgentOption] = field(default_factory=list)
    # What the agent reports it is actually using (None = unknown).
    current_model: str | None = None
    current_effort: str | None = None


@dataclass
class OptionsChanged:
    options: EngineOptions


@dataclass
class EngineCrashed:
    """The agent died; the engine restarts it on the next prompt (conversation context is lost)."""
    message: str


@dataclass
class EngineNotice:
    """Something the user should know about that the agent itself may not explain (e.g. an OOM kill)."""
    message: str


@dataclass
class SelfStartedTurn:
    """The agent started a turn by itself, with no prompt from mrgr (e.g. Claude Code when a command it
    moved to the background finishes): its events come from self_turn_events()."""


@dataclass
class ContextUsageChanged:
    """The agent reported a new context size (IAgentEngine.context_usage), or a new session reset it to None."""
    usage: tuple[int, int] | None


@dataclass
class ToolCallFinished:
    """A tool call of the running prompt's turn just completed or failed. `running`: another tool call
    of that turn hasn't finished yet; `at`: the event loop's time() when it finished."""
    running: bool
    at: float


# Out-of-band engine events, i.e. not tied to a run_prompt turn (ToolCallFinished is sent alongside it).
EngineEvent = OptionsChanged | EngineCrashed | EngineNotice | SelfStartedTurn | ContextUsageChanged | ToolCallFinished


class IAgentEngine(ABC):
    session_id: str | None
    supports_images: bool = False  # takes image blocks in prompts (ACP promptCapabilities.image)
    # (used, window) tokens of the agent's context as the agent last reported it; None = never reported.
    context_usage: tuple[int, int] | None = None
    # (DONE event id, {growth, cached, reports}) of the last turn that ended without usage from the agent:
    # tokens estimated from the context sizes it reported in that turn; None when it reported none.
    turn_context_usage: tuple[str, dict] | None = None

    @property
    def jail_id(self) -> str | None:
        """The jail the agent process runs in right now (None when not running)."""
        return None

    @abstractmethod
    async def options(self) -> EngineOptions: ...

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    def run_prompt(self, prompt: str, model: str | None = None, effort: str | None = None, extra_args: list[str] | None = None, readonly_mode: bool = False, images: list[tuple[str, str]] | None = None) -> AsyncIterator[PromptEvent]:
        """`images`: (base64, mime) pairs, passed on only to agents that take images."""

    @abstractmethod
    def listen_events(self) -> AsyncIterator[EngineEvent]:
        """Single consumer, run as a background task; ends when the engine closes."""

    @abstractmethod
    async def interrupt(self) -> None: ...

    async def steer(self, text: str) -> bool:
        """Inject `text` into the running turn without ending it (the agent reads it at its next
        step). True only if it was injected; engines that can't steer, or have no turn running,
        return False and the caller keeps its own way of delivering it."""
        return False

    async def self_turn_events(self) -> AsyncIterator[PromptEvent]:
        """The events of the turn announced by the last SelfStartedTurn, ending with DONE (nothing for
        engines whose agents never start turns by themselves)."""
        return
        yield  # an async generator

    @abstractmethod
    async def close(self) -> None: ...
