from pydantic import BaseModel

__all__ = ["AccountIdToken"]


class AccountIdToken(BaseModel):
    token: str
    account_id: str
