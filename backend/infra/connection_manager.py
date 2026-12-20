from __future__ import annotations

from typing import TYPE_CHECKING, Optional
from common.tracing import traced

if TYPE_CHECKING:
    from infra.agent_relay_connection import AgentRelayConnection


class WsConnectionManager:
    def __init__(self) -> None:
        self._agents: dict[str, AgentRelayConnection] = {}
        self._clients: dict[str, AgentRelayConnection] = {}
        self._account_clients: dict[str, set[str]] = {}

    @traced(kind="ws")  # the agent's websocket connect: a trace root of its own
    async def register_agent(self, account_id: str, conn: AgentRelayConnection) -> None:
        if agent := self.get_agent(account_id):
            await self.unregister_agent(account_id, agent)
        self._agents[account_id] = conn

    def register_client(self, session_id: str, account_id: str, conn: AgentRelayConnection) -> None:
        if account_id not in self._agents:
            raise RuntimeError(f"No agent connected for account_id={account_id}")
        self._clients[session_id] = conn
        self._account_clients.setdefault(account_id, set()).add(session_id)

    async def unregister_agent(self, account_id: str, conn: AgentRelayConnection) -> None:
        if self._agents.get(account_id) is not conn:
            return
        del self._agents[account_id]
        for session_id in list(self._account_clients.get(account_id, set())):
            await self.unregister_client(session_id)

    async def unregister_client(self, session_id: str) -> None:
        conn = self._clients.pop(session_id, None)
        if conn:
            self._account_clients.get(conn.account_id, set()).discard(session_id)
            try:
                await conn.disconnect()
            except Exception:
                pass  # WebSocket already closed by the client — ignore

    def get_agent(self, account_id: str) -> Optional[AgentRelayConnection]:
        return self._agents.get(account_id)

    def get_client(self, session_id: str) -> Optional[AgentRelayConnection]:
        return self._clients.get(session_id)

    def get_clients(self) -> list[AgentRelayConnection]:
        return list(self._clients.values())


ws_connection_manager = WsConnectionManager()
