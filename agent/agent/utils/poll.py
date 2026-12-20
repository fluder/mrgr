from __future__ import annotations

import asyncio
import logging
from typing import Callable

logger = logging.getLogger(__name__)


async def poll(refresh: Callable, interval: float, label: str = "") -> None:
    while True:
        try:
            await refresh()
        except Exception:
            logger.exception("monitor failed%s", f" for {label}" if label else "")
        await asyncio.sleep(interval)
