import asyncio
import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4

from app.entities.account import Account
from app.entities.account_id_token import AccountIdToken
from app.exceptions import Forbidden, InvalidFields, NotFound
from app.services import or_not_found
from infra.mailer import mail_enabled, send_mail
from infra.repositories.accounts import AccountsRepository
from infra.repositories.email_changes import EmailChangesRepository
from infra.repositories.account_id_tokens import AccountIdTokensRepository
from common.tracing import traced
import settings

__all__ = ["AccountsService"]

# Only the look of an address (name@domain.ending): a stricter rule would refuse real ones.
EMAIL_RE = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")
MIN_PASSWORD_LENGTH = 8
WRONG_PASSWORD = "The current password is wrong."
MAX_FULL_NAME_LENGTH = 100
EMAIL_LINK_LIFETIME = timedelta(hours=24)
EMAIL_LINK_INTERVAL = timedelta(minutes=1)
TAKEN_MAIL_INTERVAL = timedelta(days=1)
EMAIL_ANSWER_SECONDS = 2.0  # a request that got as far as the mail answers no sooner, so that its time tells nothing
EMAIL_LINK_PATH = "/account/confirm-email"  # a page of the website

LINK_MAIL = """Open this link to use this address for your mrgr account:

{link}

The link works once, for 24 hours. If you did not ask for this, ignore this mail.
"""
TAKEN_MAIL = """Somebody wanted to use this address for another mrgr account. Nothing was changed, and there is nothing to do.
"""
NOTICE_MAIL = """The email address of your mrgr account was changed. This address can not be used to sign in any more.

If this was not you, contact the support of your mrgr server.
"""


@dataclass
class AccountsService:
    repo: AccountsRepository
    tokens_repo: AccountIdTokensRepository
    email_changes_repo: EmailChangesRepository

    @traced(args=False)  # an email (account data) is an argument
    async def register(self, email: str, password: str, full_name: str) -> Account:
        self._check_credentials(email, password)
        existing = await self.repo.get_by_email(email.lower())
        if existing:
            raise Forbidden("Email already in use")
        account = Account(id=str(uuid4()), email=email.lower(), full_name=full_name, agent_ever_connected=False)
        account.set_password(password)
        if not await self.repo.save(account):
            raise Forbidden("Email already in use")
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

    @traced(args=False)  # a name (account data) is an argument
    async def change_full_name(self, account: Account, full_name: str):
        full_name = full_name.strip()
        if not full_name:
            raise InvalidFields({"full_name": "Please enter your name."})
        if len(full_name) > MAX_FULL_NAME_LENGTH:
            raise InvalidFields({"full_name": f"Name must be at most {MAX_FULL_NAME_LENGTH} characters long."})
        await self.repo.set_full_name(account.id, full_name)
        account.full_name = full_name

    @traced(args=False)  # passwords are arguments
    async def change_password(self, account: Account, old_password: str, new_password: str):
        """Leaves every sign-in (other devices, the agent) valid: tokens do not depend on the password."""
        self._check_current_password(account, "old_password", old_password)
        old_hash = account.password_hash
        if reason := self._password_refusal(new_password):
            raise InvalidFields({"new_password": reason}, code="weak_password")
        account.set_password(new_password)
        if not await self.repo.replace_password_hash(account.id, old_hash, account.password_hash):
            # changed by another request since the account was read
            raise InvalidFields({"old_password": WRONG_PASSWORD}, code="wrong_password")
        await self.email_changes_repo.close(account.id)

    @staticmethod
    def can_change_email() -> bool:
        return mail_enabled()

    @traced(args=False)  # a password and an email are arguments
    async def request_email_change(self, account: Account, password: str, new_email: str):
        """Sends the link to the new address. A taken address gets the same answer; its owner gets a short mail
        instead, at most one a day."""
        if not self.can_change_email():
            raise InvalidFields({"new_email": "The email can not be changed on this server yet."}, code="mail_off")
        self._check_current_password(account, "password", password)
        new_email = new_email.strip().lower()
        if reason := self._email_refusal(new_email):
            raise InvalidFields({"new_email": reason})
        if new_email == account.email:
            raise InvalidFields({"new_email": "This is your email already."}, code="same_email")
        token, now = secrets.token_urlsafe(32), datetime.now(timezone.utc)
        if not await self.email_changes_repo.replace(
            account.id, new_email, self._hash(token), account.password_hash, now, now - EMAIL_LINK_INTERVAL
        ):
            raise InvalidFields({"new_email": "Please wait a minute before you ask for another link."}, code="mail_limit")
        sent, _ = await asyncio.gather(self._mail_new_address(new_email, token, now), asyncio.sleep(EMAIL_ANSWER_SECONDS))
        if not sent:
            raise InvalidFields({"new_email": "The mail could not be sent. Please try again in a minute."},
                                code="mail_failed")

    @traced(args=False)  # an email and a token are arguments
    async def _mail_new_address(self, email: str, token: str, now: datetime) -> bool:
        if await self.repo.get_by_email(email):
            if not await self.email_changes_repo.start_taken_mail(self._hash(email), now, now - TAKEN_MAIL_INTERVAL):
                return True
            return await send_mail(email, "Your email address", TAKEN_MAIL)
        # After the "#": a browser sends that part to no server, so it is in no access log.
        link = f"{settings.APP_PUBLIC_URL}{EMAIL_LINK_PATH}#{token}"
        return await send_mail(email, "Confirm your new email address", LINK_MAIL.format(link=link))

    @traced(args=False)  # the token is an argument
    async def confirm_email_change(self, token: str):
        bad_link = InvalidFields({"token": "This link is not valid any more. Please ask for a new one."}, code="bad_link")
        change = await self.email_changes_repo.take(
            self._hash(token), datetime.now(timezone.utc) - EMAIL_LINK_LIFETIME
        )
        if not change:
            raise bad_link
        before, taken = None, await self.repo.get_by_email(change["email"]) is not None
        if not taken:
            before, taken = await self.repo.replace_email(change["_id"], change["password_hash"], change["email"])
        if taken:
            raise InvalidFields({"token": "This address is used by another account by now."}, code="email_taken")
        if not before:
            raise bad_link
        await send_mail(before.email, "Your email address was changed", NOTICE_MAIL)  # the change stays if it fails

    async def save(self, account: Account):
        await self.repo.save(account)

    async def save_token(self, token: AccountIdToken):
        await self.tokens_repo.save(token)

    @staticmethod
    @traced(args=False)  # an email (account data) is an argument
    def _check_credentials(email: str, password: str):
        """The rules for a new account; sign-in does not use them, older accounts may break them."""
        reasons = {}
        if reason := AccountsService._email_refusal(email):
            reasons["email"] = reason
        if reason := AccountsService._password_refusal(password):
            reasons["password"] = reason
        if reasons:
            raise InvalidFields(reasons)

    @staticmethod
    def _check_current_password(account: Account, field: str, password: str):
        if account.password_hash is None:
            raise InvalidFields({field: "This account has no password."}, code="no_password")
        if not account.check_password(password):
            raise InvalidFields({field: WRONG_PASSWORD}, code="wrong_password")

    @staticmethod
    @traced(args=False)  # an email or a token is an argument
    def _hash(value: str) -> str:
        return hashlib.sha256(value.encode("utf8")).hexdigest()

    @staticmethod
    @traced(args=False)  # an email (account data) is an argument
    def _email_refusal(email: str) -> Optional[str]:
        return None if EMAIL_RE.fullmatch(email) else "Please enter a valid email address."

    @staticmethod
    def _password_refusal(password: str) -> Optional[str]:
        """The rule for a new password, at sign-up and at a change; None when it is fine."""
        if len(password) < MIN_PASSWORD_LENGTH:
            return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        return None
