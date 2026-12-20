from typing import Union, List

from infra.queryset import QuerySet

__all__ = ["AccountIdTokenQuerySet"]


class AccountIdTokenQuerySet(QuerySet):
    def by_token(self, token: Union[str, List[str]]):
        tokens = token if isinstance(token, list) else [token]
        return self.filter({"token": {"$in": tokens}})
