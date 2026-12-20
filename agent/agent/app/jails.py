"""
The jails of running agents.

The app layer owns this registry: an agent session adds its entry when its engine is up and
removes it when the engine goes away. It answers "which jail does this agent session's agent run
in right now" for browsers' localhost and inspection shells.

The jail id is read from the engine on every lookup, so an engine that respawns its process
(a new jail) never leaves a stale id behind.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from agent.shared.interfaces.agent_engine import IAgentEngine

if TYPE_CHECKING:
    from agent.app.agent.agent_session import AgentSession


@dataclass(eq=False)
class AgentJail:
    session: "AgentSession"
    project: str | None  # project location (path or managed repo url)
    engine: IAgentEngine

    @property
    def session_id(self) -> str:
        return self.session.id

    @property
    def jail_id(self) -> str | None:
        return self.engine.jail_id

    @property
    def label(self) -> str:
        return self.session.name or self.session.id[:8]


class JailRegistry:
    def __init__(self) -> None:
        self._by_session: dict[str, AgentJail] = {}

    def add(self, session: "AgentSession", project: str | None, engine: IAgentEngine) -> AgentJail:
        entry = AgentJail(session=session, project=project, engine=engine)
        self._by_session[session.id] = entry
        return entry

    def remove(self, entry: AgentJail) -> None:
        # Only if it's still the current one (a restarted engine may have replaced it).
        if self._by_session.get(entry.session_id) is entry:
            del self._by_session[entry.session_id]

    def for_session(self, session_id: str, *, project: str | None = None) -> AgentJail | None:
        """The session's running agent jail; with ``project``, only if the session is in that project."""
        entry = self._by_session.get(session_id)
        if entry is None or (project is not None and entry.project != project):
            return None
        return entry

    def for_project(self, project: str | None) -> list[AgentJail]:
        return [e for e in self._by_session.values() if e.project == project]


jails = JailRegistry()
