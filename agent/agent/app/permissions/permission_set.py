from common import Observable

from .permission import Permission


class PermissionSet(Observable):
    permissions: dict[str, Permission]

    def grant(self, session_id: str, permission: Permission):
        pass
    
    def revoke(self, session_id: str, permission: Permission):
        pass

    def check(self, session_id: str, permission: Permission) -> bool:
        pass
