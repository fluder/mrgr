import asyncio
import uuid
from dataclasses import dataclass, field

from .models import Permission


@dataclass
class PermissionRequest:
    request_id: str
    session_id: str
    permission: Permission
    _event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    approved: bool = False
    granted_permission: Permission | None = None
    note: str | None = None
    resolved: bool = False


class AgentPermissionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, list[Permission]] = {}
        self._requests: dict[str, PermissionRequest] = {}

    def create_session(self, session_id: str) -> None:
        self._sessions.setdefault(session_id, [])

    def destroy_session(self, session_id: str) -> None:
        self._sessions.pop(session_id, None)
        for req_id in [r for r, req in self._requests.items() if req.session_id == session_id]:
            del self._requests[req_id]

    def grant_permission(self, session_id: str, permission: Permission) -> None:
        if session_id not in self._sessions:
            raise ValueError(f"Session {session_id!r} not found")
        self._sessions[session_id].append(permission)

    def revoke_permission(self, session_id: str, permission: Permission) -> None:
        perms = self._sessions.get(session_id, [])
        for i, p in enumerate(perms):
            if type(p) is type(permission) and vars(p) == vars(permission):
                perms.pop(i)
                return

    def list_permissions(self, session_id: str) -> list[Permission]:
        return list(self._sessions.get(session_id, []))

    def list_requests(self, session_id: str | None = None) -> list[PermissionRequest]:
        reqs = list(self._requests.values())
        if session_id is not None:
            reqs = [r for r in reqs if r.session_id == session_id]
        return reqs

    def check_permission(self, session_id: str, permission: Permission) -> bool:
        for granted in self._sessions.get(session_id, []):
            if granted.matches(permission):
                return True
        return False

    def request_permission(self, session_id: str, permission: Permission) -> str:
        request_id = str(uuid.uuid4())
        self._requests[request_id] = PermissionRequest(
            request_id=request_id,
            session_id=session_id,
            permission=permission,
        )
        return request_id

    async def wait_for_permission(self, request_id: str, timeout: float | None = None) -> PermissionRequest:
        req = self._requests.get(request_id)
        if req is None:
            raise ValueError(f"Permission request {request_id!r} not found")
        if req.resolved:
            return req
        try:
            await asyncio.wait_for(req._event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            pass
        return req

    def approve_permission_request(
        self, request_id: str, permission: Permission | None = None, text: str | None = None
    ) -> None:
        req = self._requests.get(request_id)
        if req is None:
            raise ValueError(f"Permission request {request_id!r} not found")
        granted = permission if permission is not None else req.permission
        req.approved = True
        req.granted_permission = granted
        req.note = text
        req.resolved = True
        if req.session_id in self._sessions:
            self._sessions[req.session_id].append(granted)
        req._event.set()

    def reject_permission_request(self, request_id: str, text: str | None = None) -> None:
        req = self._requests.get(request_id)
        if req is None:
            raise ValueError(f"Permission request {request_id!r} not found")
        req.approved = False
        req.note = text
        req.resolved = True
        req._event.set()

    def get_request(self, request_id: str) -> PermissionRequest | None:
        return self._requests.get(request_id)
