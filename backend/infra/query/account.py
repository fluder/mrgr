from typing import Union, List

from infra.queryset import QuerySet
from common.tracing import traced

__all__ = ["AccountQuerySet"]


class AccountQuerySet(QuerySet):
    def by_uuid(self, uuid: Union[str, List[str]]):
        uuids = uuid if isinstance(uuid, list) else [uuid]
        return self.filter({"_id": {"$in": uuids}})

    @traced(args=False)  # an email (account data) is an argument
    def by_email(self, email: Union[str, List[str]]):
        emails = email if isinstance(email, list) else [email]
        return self.filter({"email": {"$in": emails}})

    def by_password_hash(self, password_hash: str):
        return self.filter({"password_hash": password_hash})
