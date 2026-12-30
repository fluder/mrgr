"""Outgoing mail through the Resend HTTP API (no SDK): the one place that sends mail."""
import asyncio
import logging

import httpx

import settings
from common.tracing import traced

__all__ = ["mail_enabled", "send_mail"]

logger = logging.getLogger("services")

RESEND_URL = "https://api.resend.com/emails"


def mail_enabled() -> bool:
    return bool(settings.RESEND_API_KEY and settings.MAIL_FROM and settings.APP_PUBLIC_URL)


@traced(args=False)  # an address and a mail text (may hold a link) are arguments
async def send_mail(to: str, subject: str, text: str) -> bool:
    """Sends a plain text mail; False (logged without the address or the content) when Resend refuses or fails."""
    try:
        async with asyncio.timeout(settings.MAIL_TIMEOUT), httpx.AsyncClient() as client:
            resp = await client.post(
                RESEND_URL,
                headers={"Authorization": f"Bearer {settings.RESEND_API_KEY}"},
                json={"from": settings.MAIL_FROM, "to": [to], "subject": subject, "text": text},
            )
    except (httpx.HTTPError, TimeoutError, ValueError) as e:  # ValueError: a key that is no valid header
        logger.error("Mail not sent (%s)", type(e).__name__)
        return False
    if not resp.is_success:
        logger.error("Mail not sent: Resend answered %s", resp.status_code)
    return resp.is_success
