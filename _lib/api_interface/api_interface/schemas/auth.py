"""Token validation for other services (e.g. the notifications service's public API): backend-api owns
accounts and tokens, so services ask it who a token belongs to (`GET /api/account/token/`, the token in
`Authorization: Bearer ...` or `?token=`). 401 when the token is missing, invalid or revoked."""
from pydantic import BaseModel

__all__ = ["TokenIdentitySchema"]


class TokenIdentitySchema(BaseModel):
    account_id: str
