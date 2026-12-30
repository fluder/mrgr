from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import DuplicateKeyError

from common.tracing import traced

__all__ = ["EmailChangesRepository"]


@dataclass
class EmailChangesRepository:
    """Requested changes of an email, one record per account {_id: account id, email, token_hash, password_hash, at}.
    A closed one keeps its time (the limit of mails counts from it) without the token hash; Mongo removes it later."""
    db: AsyncDatabase

    async def ensure_indexes(self, lifetime_seconds: int):
        await self.db.email_changes.create_index("at", expireAfterSeconds=lifetime_seconds)
        await self.db.email_changes.create_index("token_hash")
        await self.db.taken_email_mails.create_index("at", expireAfterSeconds=lifetime_seconds)

    @traced(args=False)  # an email and hashes are arguments
    async def replace(self, account_id: str, email: str, token_hash: str, password_hash: str, at: datetime,
                      not_since: datetime) -> bool:
        """False when the account's last request is newer than not_since: the insert then meets its _id."""
        try:
            await self.db.email_changes.update_one(
                {"_id": account_id, "at": {"$lte": not_since}},
                {"$set": {"email": email, "token_hash": token_hash, "password_hash": password_hash, "at": at}},
                upsert=True,
            )
        except DuplicateKeyError:
            return False
        return True

    @traced(args=False)  # a token hash is an argument
    async def take(self, token_hash: str, since: datetime) -> Optional[dict]:
        """The open request of the link, closed in the same step: only one caller gets it."""
        return await self.db.email_changes.find_one_and_update(
            {"token_hash": token_hash, "at": {"$gt": since}}, {"$set": {"token_hash": None}}
        )

    async def start_taken_mail(self, email_hash: str, at: datetime, not_since: datetime) -> bool:
        """False when the owner of this address got a mail about it after not_since."""
        try:
            await self.db.taken_email_mails.update_one(
                {"_id": email_hash, "at": {"$lte": not_since}}, {"$set": {"at": at}}, upsert=True
            )
        except DuplicateKeyError:
            return False
        return True

    async def close(self, account_id: str):
        await self.db.email_changes.update_one({"_id": account_id}, {"$set": {"token_hash": None}})
