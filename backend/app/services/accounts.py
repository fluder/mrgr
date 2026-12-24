import hashlib
import re
from dataclasses import dataclass
from uuid import uuid4

from app.entities.account import Account
from app.entities.account_id_token import AccountIdToken
from app.exceptions import Forbidden, InvalidFields, NotFound
from app.services import or_not_found
from infra.repositories.accounts import AccountsRepository
from infra.repositories.account_id_tokens import AccountIdTokensRepository
from common.tracing import traced

__all__ = ["AccountsService"]

# Only the look of an address (name@domain.ending): a stricter rule would refuse real ones.
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")
MIN_PASSWORD_LENGTH = 8


@dataclass
class AccountsService:
    repo: AccountsRepository
    tokens_repo: AccountIdTokensRepository

    @traced(args=False)  # an email (account data) is an argument
    async def register(self, email: str, password: str, full_name: str) -> Account:
        self._check_credentials(email, password)
        existing = await self.repo.get_by_email(email.lower())
        if existing:
            raise Forbidden("Email already in use")
        account = Account(id=str(uuid4()), email=email.lower(), full_name=full_name, agent_ever_connected=False)
        account.set_password(password)
        await self.repo.save(account)
        return account

    @traced(args=False)  # an email (account data) is an argument
    async def get_by_credentials(self, email: str, password: str) -> Account:
        password_hash = hashlib.sha512(password.encode("utf8")).hexdigest()
        return or_not_found(await self.repo.get_by_credentials(email.lower(), password_hash))

    async def get_by_id_token(self, id_token: str) -> Account:
        return or_not_found(await self.repo.get_by_id_token(id_token))

    async def get_by_id(self, account_id: str) -> Account:
        return or_not_found(await self.repo.get(account_id))

    async def mark_agent_connected(self, account: Account):
        if not account.agent_ever_connected:
            await self.repo.mark_agent_connected(account.id)

    async def save(self, account: Account):
        await self.repo.save(account)

    async def save_token(self, token: AccountIdToken):
        await self.tokens_repo.save(token)

    @staticmethod
    def _check_credentials(email: str, password: str):
        """The rules for a new account; sign-in does not use them, older accounts may break them."""
        reasons = {}
        if not EMAIL_RE.fullmatch(email):
            reasons["email"] = "Please enter a valid email address."
        if len(password) < MIN_PASSWORD_LENGTH:
            reasons["password"] = f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        if reasons:
            raise InvalidFields(reasons)
