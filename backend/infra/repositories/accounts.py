from dataclasses import dataclass
from typing import Optional

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from app.entities.account import Account
from infra.query.account import AccountQuerySet
from infra.query.account_id_token import AccountIdTokenQuerySet
from common.tracing import traced

__all__ = ["AccountsRepository"]

# Written by save only for a new account: a save of an account read earlier must not set them back.
INSERT_ONLY = {"email", "password_hash", "full_name", "agent_ever_connected"}


@dataclass
class AccountsRepository:
    db: AsyncDatabase

    async def get(self, uuid: str) -> Optional[Account]:
        data = await self.db.accounts.find_one(AccountQuerySet().by_uuid(uuid))
        return self._from_doc(data) if data else None

    @traced(args=False)  # an email (account data) is an argument
    async def get_by_email(self, email: str) -> Optional[Account]:
        data = await self.db.accounts.find_one(AccountQuerySet().by_email(email))
        return self._from_doc(data) if data else None

    async def get_by_id_token(self, id_token: str) -> Optional[Account]:
        token_doc = await self.db.account_id_tokens.find_one(AccountIdTokenQuerySet().by_token(id_token))
        if token_doc:
            data = await self.db.accounts.find_one(AccountQuerySet().by_uuid(token_doc["account_id"]))
            return self._from_doc(data) if data else None

    @traced(args=False)  # an email (account data) is an argument
    async def get_by_credentials(self, email: str, password_hash: str) -> Optional[Account]:
        data = await self.db.accounts.find_one(
            AccountQuerySet().by_email(email).by_password_hash(password_hash)
        )
        return self._from_doc(data) if data else None

    async def ensure_indexes(self):
        """email_key is the email, on accounts that got theirs since this index exists: two accounts that already
        share an address have none, so the index can always be built. Who takes an address also looks for it in
        `email`; the index decides between two who do so at the same moment."""
        await self.db.accounts.create_index("email_key", unique=True, sparse=True)

    async def save(self, account: Account) -> bool:
        """False when the email of a new account was taken at the same moment."""
        try:
            await self.db.accounts.find_one_and_update(
                AccountQuerySet().by_uuid(account.id),
                {
                    "$set": account.model_dump(exclude={"id", *INSERT_ONLY}),
                    "$setOnInsert": {"_id": account.id, "email_key": account.email,
                                     **account.model_dump(include=INSERT_ONLY)}
                },
                {"_id": 1},
                upsert=True,
                return_document=ReturnDocument.AFTER
            )
        except DuplicateKeyError:  # not passed on: its text holds the email
            return False
        return True

    async def mark_agent_connected(self, uuid: str):
        await self.db.accounts.update_one(AccountQuerySet().by_uuid(uuid), {"$set": {"agent_ever_connected": True}})

    @traced(args=False)  # a name (account data) is an argument
    async def set_full_name(self, uuid: str, full_name: str):
        await self.db.accounts.update_one(AccountQuerySet().by_uuid(uuid), {"$set": {"full_name": full_name}})

    @traced(args=False)  # password hashes are arguments
    async def replace_password_hash(self, uuid: str, old_hash: str, new_hash: str) -> bool:
        """False when the stored hash is not old_hash any more: of two changes at once only one is written."""
        result = await self.db.accounts.update_one(
            AccountQuerySet().by_uuid(uuid).by_password_hash(old_hash), {"$set": {"password_hash": new_hash}}
        )
        return result.matched_count == 1

    @traced(args=False)  # an email and a password hash are arguments
    async def replace_email(self, uuid: str, password_hash: str, email: str) -> tuple[Optional[Account], bool]:
        """The account as it was before, None when its password is another one by now; and whether the email was
        taken at the same moment."""
        try:
            data = await self.db.accounts.find_one_and_update(
                AccountQuerySet().by_uuid(uuid).by_password_hash(password_hash),
                {"$set": {"email": email, "email_key": email}},
            )
        except DuplicateKeyError:  # not passed on: its text holds the email
            return None, True
        return (self._from_doc(data) if data else None), False

    def _from_doc(self, data: dict) -> Account:
        return Account(id=data["_id"], **{k: v for k, v in data.items() if k != "_id"})
