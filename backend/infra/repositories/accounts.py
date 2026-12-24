from dataclasses import dataclass
from typing import Optional

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.entities.account import Account
from infra.query.account import AccountQuerySet
from infra.query.account_id_token import AccountIdTokenQuerySet
from common.tracing import traced

__all__ = ["AccountsRepository"]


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

    async def save(self, account: Account):
        await self.db.accounts.find_one_and_update(
            AccountQuerySet().by_uuid(account.id),
            {
                # agent_ever_connected only on insert: a save of an account read earlier must not set it back.
                "$set": account.model_dump(exclude={"id", "agent_ever_connected"}),
                "$setOnInsert": {"_id": account.id, "agent_ever_connected": account.agent_ever_connected}
            },
            {"_id": 1},
            upsert=True,
            return_document=ReturnDocument.AFTER
        )

    async def mark_agent_connected(self, uuid: str):
        await self.db.accounts.update_one(AccountQuerySet().by_uuid(uuid), {"$set": {"agent_ever_connected": True}})

    def _from_doc(self, data: dict) -> Account:
        return Account(id=data["_id"], **{k: v for k, v in data.items() if k != "_id"})
