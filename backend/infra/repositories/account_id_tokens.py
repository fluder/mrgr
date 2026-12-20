from dataclasses import dataclass

from pymongo import ReturnDocument
from pymongo.asynchronous.database import AsyncDatabase

from app.entities.account_id_token import AccountIdToken
from infra.query.account_id_token import AccountIdTokenQuerySet

__all__ = ["AccountIdTokensRepository"]


@dataclass
class AccountIdTokensRepository:
    db: AsyncDatabase

    async def save(self, token: AccountIdToken):
        await self.db.account_id_tokens.find_one_and_update(
            AccountIdTokenQuerySet().by_token(token.token),
            {"$set": token.model_dump()},
            {"_id": 1},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
