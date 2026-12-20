from dataclasses import dataclass, field
from datetime import timedelta
from typing import Optional

from app.entities import NotificationCategory, Presence

__all__ = ["PresenceRegistry"]


@dataclass
class PresenceRegistry:
    """In-memory view of what every open tab shows, fed by the presence stream (every replica of the
    service reads all of it). Entries not refreshed within `ttl` are ignored: the backend replica that
    held the tab may have died without publishing `gone`."""
    ttl: timedelta
    # _tabs = {
    #     "<account_id>": {
    #         "<tab_id>": Presence(...),   # latest presence of this browser tab
    #         ...
    #     },
    #     ...
    # }
    _tabs: dict[str, dict[str, Presence]] = field(default_factory=dict)

    def apply(self, p: Presence) -> None:
        tabs = self._tabs.setdefault(p.account_id, {})
        if p.gone:
            tabs.pop(p.tab_id, None)
        else:
            current = tabs.get(p.tab_id)
            if current is None or current.at <= p.at:
                tabs[p.tab_id] = p
        if not tabs:
            self._tabs.pop(p.account_id, None)

    def is_active(self, p: Presence) -> bool:
        """`Presence.is_active` with this registry's `ttl`."""
        return p.is_active(self.ttl)

    def is_watching(self, account_id: str, category: str, project_id: Optional[str], agent_session_id: Optional[str]) -> bool:
        """Whether the user is already looking at what the notification is about, so it shouldn't be pushed or
        counted as unread. "Looking at" = a visible, focused tab shows the notification's agent session (agent pane
        open), or, for `handin_ready`, the project's Review section, where its deep link leads."""
        for p in self.focused(account_id):
            if category == NotificationCategory.HANDIN_READY:
                if project_id and p.project_id == project_id and p.section == "review":
                    return True
            if agent_session_id and p.agent_session_id == agent_session_id and p.agent_open:
                return True
        return False

    def focused(self, account_id: str) -> list[Presence]:
        return [p for p in self._tabs.get(account_id, {}).values() if self.is_active(p)]
