import json
import logging
from typing import AsyncGenerator, Dict, Optional, Tuple, Any
from pymongo import AsyncMongoClient
from entity_stream.engines.db.base import CDCEngine

logger = logging.getLogger("cdc")


class MongoCDCEngine(CDCEngine):
    mongo_uri: str
    database: str
    client: AsyncMongoClient
    stream: Any
    resume_token: Optional[str]

    _OPERATIONS_MAPPING = {
        "insert": "update",
        "delete": "delete",
        "update": "update"
    }

    def __init__(self, mongo_uri: str, database: str, resume_token: Optional[str] = None) -> None:
        self.mongo_uri = mongo_uri
        self.database = database
        self.client = None
        self.stream = None
        self.resume_token = None
        if resume_token:
            self.set_resume_token(resume_token)
        logger.info(f"Initialized MongoCDCEngine for database '{self.database}'")

    async def __aenter__(self) -> "MongoCDCEngine":
        logger.info(f"Connecting to MongoDB at {self.mongo_uri}")
        self.client = AsyncMongoClient(self.mongo_uri)
        self.db = self.client[self.database]

        await self._start_stream()
        return self

    async def __aexit__(self, exc_type, exc: Optional[BaseException], tb) -> None:
        if self.stream:
            logger.info("Closing change stream")
            await self.stream.__aexit__(exc_type, exc, tb)
        if self.client:
            logger.info("Closing MongoDB client connection")
            await self.client.close()
        if exc:
            logger.error(f"Exception occurred: {exc_type} - {exc}", exc_info=exc)

    async def events(self) -> AsyncGenerator[Tuple[str, Dict, Optional[str]], None]:
        while True:
            if self.resume_token is None:
                async for key, event in self._fetch_all():
                    yield key, event, None
            await self._start_stream()
            async for change in self.stream:
                logger.debug(change)
                if change["operationType"] not in list(self._OPERATIONS_MAPPING) + ["invalidate"]:
                    continue
                if change["operationType"] == "invalidate":
                    logger.warning("Received invalidate event, restarting change stream")
                    self.resume_token = None
                    break

                self.resume_token = json.dumps(change.get("_id"))
                collection: str = change["ns"]["coll"]
                doc_id = change.get("documentKey", {}).get("_id")
                key = f"{collection}:{doc_id}"
                event = {
                    "operation": self._OPERATIONS_MAPPING[change["operationType"]],
                    "database": change["ns"]["db"],
                    "collection": collection,
                    "pk": doc_id,
                    "document": change.get("fullDocument"),
                }
                logger.info(f"Yielding event for key: {key}")
                yield key, event, self.resume_token

    async def _start_stream(self) -> None:
        """
        Start or restart the change stream using the current resume_token.
        """
        watch_kwargs: Dict[str, Any] = {"full_document": "updateLookup"}
        if self.resume_token:
            watch_kwargs["resume_after"] = json.loads(self.resume_token)
            logger.info(f"Resuming change stream from token: {self.resume_token}")

        # Close old stream if exists
        if self.stream:
            await self.stream.__aexit__(None, None, None)

        self.stream = await (await self.db.watch(**watch_kwargs)).__aenter__()
        logger.info(f"Started change stream for database '{self.database}'")

    def _build_key(self, collection: str, doc_id: str) -> str:
        key = f"{collection}:{doc_id}"
        logger.debug(f"Built event key: {key}")
        return key

    async def _fetch_all(self):
        logger.info(f"Performing full sync")
        db = self.client[self.database]
        collections = await db.list_collection_names()
        logger.info(f"Found collections: {collections}")

        for coll_name in collections:
            collection = db[coll_name]
            logger.info(f"Fetching documents from collection: {coll_name}")
            async for doc in collection.find({}):
                key = f"{coll_name}:{doc["_id"]}"
                event = {
                    "operation": "update",
                    "database": self.database,
                    "collection": coll_name,
                    "pk": doc["_id"],
                    "document": doc,
                }
                yield key, event
