import asyncio
import hashlib
import json
import logging
import threading
from typing import AsyncGenerator, Dict, Optional, Tuple, Any

import psycopg2
from psycopg2.extras import LogicalReplicationConnection

from entity_stream.engines.db.base import CDCEngine

logger = logging.getLogger("entity_stream.postgres")

_HASH_KEY_TABLES = {"urls"}


class PostgresCDCEngine(CDCEngine):
    """
    CDC engine for Postgres using logical replication with wal2json.
    """

    def __init__(
        self,
        pg_dsn: str,
        slot_name: str,
        resume_lsn: Optional[str] = None,
    ) -> None:
        self.pg_dsn = pg_dsn
        self.slot_name = slot_name
        self.resume_lsn = resume_lsn
        self._conn = None
        self._queue: Optional[asyncio.Queue] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_resume_token(self, resume_token: str) -> None:
        self.resume_lsn = resume_token

    async def __aenter__(self) -> "PostgresCDCEngine":
        self._queue = asyncio.Queue()
        self._loop = asyncio.get_event_loop()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._conn:
            try:
                self._conn.close()
            except Exception:
                pass

    async def events(self) -> AsyncGenerator[Tuple[str, Dict[str, Any], Optional[str]], None]:
        loop = asyncio.get_event_loop()
        thread = threading.Thread(
            target=self._sync_replicate,
            args=(self._queue, loop),
            daemon=True,
        )
        thread.start()

        while True:
            item = await self._queue.get()
            if item[0] == "error":
                raise item[1]

            _, payload, lsn = item
            raw_json = json.loads(payload)
            for change in raw_json.get("change", []):
                key = self._build_key(change)
                event = self._build_event(change)
                self.resume_lsn = lsn
                yield key, event, self.resume_lsn

    def _sync_replicate(self, queue: asyncio.Queue, loop: asyncio.AbstractEventLoop) -> None:
        try:
            # Create the replication slot if it doesn't exist
            try:
                setup = psycopg2.connect(self.pg_dsn)
                setup.autocommit = True
                cur = setup.cursor()
                cur.execute(
                    "SELECT pg_create_logical_replication_slot(%s, 'wal2json')",
                    (self.slot_name,),
                )
                setup.close()
                logger.info("Created replication slot %r", self.slot_name)
            except Exception as slot_exc:
                logger.debug("Replication slot %r already exists (or creation skipped): %s", self.slot_name, slot_exc)

            self._conn = psycopg2.connect(
                self.pg_dsn,
                connection_factory=LogicalReplicationConnection,
            )
            cur = self._conn.cursor()

            start_lsn = self.resume_lsn or "0/0"
            cur.start_replication(
                slot_name=self.slot_name,
                decode=True,
                start_lsn=start_lsn,
                options={"pretty-print": "1", "format-version": "1", "include-pk": "1"},
            )

            def consume(msg):
                lsn = msg.data_start
                lsn_str = f"{lsn >> 32:X}/{lsn & 0xFFFFFFFF:08X}" if isinstance(lsn, int) else str(lsn)
                fut = asyncio.run_coroutine_threadsafe(
                    queue.put(("msg", msg.payload, lsn_str)),
                    loop,
                )
                fut.result(timeout=10)
                msg.cursor.send_feedback(flush_lsn=msg.data_start)

            cur.consume_stream(consume)
        except Exception as e:
            asyncio.run_coroutine_threadsafe(queue.put(("error", e)), loop)

    def _build_key(self, change: Dict[str, Any]) -> str:
        table = change.get("table")
        pk_info = change.get("pk") or {}
        pk_names = pk_info.get("pknames", [])
        col_names = change.get("columnnames", [])
        col_values = change.get("columnvalues", [])
        if pk_names and col_names:
            pk_vals = [col_values[col_names.index(n)] for n in pk_names if n in col_names]
            pk = pk_vals[0] if len(pk_vals) == 1 else pk_vals
        else:
            pk = col_values[0] if col_values else None
        if table in _HASH_KEY_TABLES:
            pk = hashlib.sha256(str(pk).encode()).hexdigest()
        return f"{table}:{pk}"

    def _build_event(self, change: Dict[str, Any]) -> Dict[str, Any]:
        def _try_json(v):
            # wal2json represents JSONB/JSON columns as their textual JSON form.
            # Parse strings that are JSON objects, arrays, or scalar literals
            # (null, true, false) — but leave plain text strings untouched.
            if isinstance(v, str):
                try:
                    parsed = json.loads(v)
                    # Only replace if the result is not a string; this avoids
                    # accidentally converting regular text column values that
                    # happen to be valid JSON strings (e.g. '"hello"').
                    if not isinstance(parsed, str):
                        return parsed
                except (ValueError, TypeError):
                    pass
            return v

        col_names = change.get("columnnames", [])
        col_values = change.get("columnvalues", [])
        return {
            "operation": change.get("kind"),
            "database": change.get("schema"),
            "collection": change.get("table"),
            "pk": change.get("pk"),
            "document": {
                col_name: _try_json(col_values[i])
                for i, col_name in enumerate(col_names)
            },
        }
