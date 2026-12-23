import hashlib
import hmac
from dataclasses import dataclass
from typing import Optional, Tuple

from app.entities.account import Account
from app.entities.account_id_token import AccountIdToken
from app.exceptions import Forbidden, NotFound
from app.services.accounts import AccountsService
from common.tracing import traced
import settings

__all__ = ["LoginService"]


@dataclass
class LoginService:
    accounts: AccountsService

    @staticmethod
    def stream_key(account_id: str) -> Optional[str]:
        """The account's key for publishing/reading its own media streams: short enough for an RTSP
        password (clients cap user:password at 127 bytes), derived, so nothing is stored.
        None when no STREAM_KEY_SECRET is set."""
        if not settings.STREAM_KEY_SECRET:
            return None
        return hmac.new(settings.STREAM_KEY_SECRET.encode(), account_id.encode(), hashlib.sha256).hexdigest()

    @traced(args=False)  # the token is the first argument
    async def authenticate(self, token: str) -> Optional[Account]:
        try:
            account = await self.accounts.get_by_id_token(token)
        except NotFound:
            raise Forbidden("No such user")
        return account

    @traced(args=False)  # an email (account data) is an argument
    async def perform_login_with_password(
        self,
        email: str,
        password: str,
    ) -> Tuple[Account, AccountIdToken]:
        try:
            account = await self.accounts.get_by_credentials(email, password)
        except NotFound:
            raise Forbidden("Wrong email or password")
        id_token = account.generate_token()
        await self.accounts.save_token(id_token)
        return account, id_token
