from typing import Union, List

from infra.queryset import QuerySet

__all__ = ["DeploymentServiceQuerySet"]


class DeploymentServiceQuerySet(QuerySet):
    def by_uuid(self, uuid: Union[str, List[str]]):
        uuids = uuid if isinstance(uuid, list) else [uuid]
        return self.filter({"_id": {"$in": uuids}})

    def for_account(self, account_id: Union[str, List[str]]):
        ids = account_id if isinstance(account_id, list) else [account_id]
        return self.filter({"account_id": {"$in": ids}})
