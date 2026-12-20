from typing import Any, AsyncGenerator, Dict, Optional, Tuple


class BusEngine:
    async def __aenter__(self) -> "BusEngine":
        raise NotImplementedError()

    async def __aexit__(self, exc_type, exc, tb) -> None:
        raise NotImplementedError()

    async def publish(self, topic: str, key: bytes, value: Optional[bytes]) -> None:
        """Send a message to a topic. value=None produces a tombstone."""
        raise NotImplementedError()

    async def consume_chunked(
        self,
        topic: str,
        group_id: Optional[str] = None,
        auto_offset_reset: str = "earliest",
        resume_token: Optional[str] = None,
    ) -> AsyncGenerator[Tuple[bytes, Dict, str], None]:
        """Yield deduplicated (key, event_dict, resume_token) triples from a topic."""
        raise NotImplementedError()
        yield

    async def read_snapshot(
        self, topic: str, resume_token: Optional[str]
    ) -> Tuple[Dict[bytes, Any], str]:
        """Read current topic state up to its end offset, returning (snapshot, last_offset)."""
        raise NotImplementedError()

    async def read_resume_token(self, topic: str) -> Optional[str]:
        """Read the last persisted CDC resume token for a topic."""
        raise NotImplementedError()

    async def save_resume_token(self, topic: str, token: str) -> None:
        """Persist the CDC resume token for a topic."""
        raise NotImplementedError()
