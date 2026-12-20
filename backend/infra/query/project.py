from typing import Union, List

from infra.queryset import QuerySet

__all__ = ["ProjectQuerySet"]


class ProjectQuerySet(QuerySet):
    def by_uuid(self, uuid: Union[str, List[str]]):
        uuids = uuid if isinstance(uuid, list) else [uuid]
        return self.filter({"_id": {"$in": uuids}})

    def by_relative_path(self, account_id: str, relative_path: str):
        return self.filter({"account_id": account_id, "relative_path": relative_path, "is_deleted": False})

    def for_account(self, account_id: Union[str, List[str]]):
        ids = account_id if isinstance(account_id, list) else [account_id]
        return self.filter({"account_id": {"$in": ids}})

    def active(self):
        return self.filter({"is_deleted": False})
