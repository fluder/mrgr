"""Web Push delivery (VAPID). The key pair is generated once and kept in Mongo (`config.vapid`),
so no key material lives in files or the vault."""
import asyncio
import base64
import json
import logging
from dataclasses import dataclass
from typing import Optional

from cryptography.hazmat.primitives import serialization
from py_vapid import Vapid01
from pywebpush import WebPushException, webpush

from infra.repositories import ConfigRepository

logger = logging.getLogger("notifications")

__all__ = ["WebPushSender", "PushResult"]


@dataclass
class PushResult:
    ok: bool
    # The subscription is gone for good (404/410): delete it.
    gone: bool = False
    error: str = ""


class WebPushSender:
    def __init__(self, config_repo: ConfigRepository, subject: str):
        self._config = config_repo
        self._subject = subject
        self._vapid: Optional[Vapid01] = None
        self._public_key: Optional[str] = None
        self._lock = asyncio.Lock()

    async def public_key(self) -> str:
        await self._load()
        return self._public_key

    async def send(self, subscription_info: dict, payload: dict, *, ttl: int = 24 * 3600, topic: Optional[str] = None) -> PushResult:
        await self._load()
        headers = {"Urgency": "high"}
        if topic:
            headers["Topic"] = topic  # push services replace an undelivered message with the same topic

        def _send() -> PushResult:
            try:
                webpush(
                    subscription_info=subscription_info,
                    data=json.dumps(payload),
                    vapid_private_key=self._vapid,
                    vapid_claims={"sub": self._subject},
                    ttl=ttl,
                    headers=headers,
                    timeout=10,
                )
                return PushResult(ok=True)
            except WebPushException as e:
                status = e.response.status_code if e.response is not None else None
                return PushResult(ok=False, gone=status in (404, 410), error=f"{status}: {e}")
            except Exception as e:  # network errors etc.
                return PushResult(ok=False, error=str(e))

        # pywebpush is blocking (requests): keep it off the event loop.
        return await asyncio.to_thread(_send)

    async def _load(self) -> None:
        async with self._lock:
            if self._vapid is not None:
                return
            doc = await self._config.get("vapid")
            if doc is None:
                v = Vapid01()
                v.generate_keys()
                doc = await self._config.put_if_absent("vapid", {"private_pem": v.private_pem().decode()})
            vapid = Vapid01.from_pem(doc["private_pem"].encode())
            raw = vapid.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
            self._public_key = base64.urlsafe_b64encode(raw).decode().rstrip("=")
            self._vapid = vapid
