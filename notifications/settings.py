import logging
import os
import re

from api_interface.schemas.notifications import NotificationsBusContract

DEBUG = os.getenv("DEBUG", "false").lower() == "true"


class _MaskTokenFilter(logging.Filter):
    """Masks ?token=<value> in logged request lines (uvicorn access/websocket logs carry the query string)."""
    _re = re.compile(r"\btoken=[^&\s\"']+")

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._re.sub("token=***", record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._re.sub("token=***", a) if isinstance(a, str) else a for a in record.args)
        return True


LOGGING_CONFIG = {
    "version": 1,
    "filters": {"mask_token": {"()": _MaskTokenFilter}},
    "formatters": {
        "standard": {
            "format": "%(asctime)s %(levelname)s [%(name)s] [%(filename)s:%(lineno)d] %(message)s"
        },
    },
    "handlers": {
        "default": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "standard",
            "filters": ["mask_token"],
        },
    },
    "root": {"handlers": ["default"], "level": "INFO"},
    "loggers": {
        "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
        # Named so dictConfig keeps it: common.tracing logs at import, before this config (its startup line).
        "common": {"handlers": ["default"], "level": "INFO", "propagate": False},
        "notifications": {"handlers": ["default"], "level": "DEBUG" if DEBUG else "INFO", "propagate": False},
    },
}

MONGO_PATH = os.getenv("MONGO_PATH", "mongodb://mongo:27017/")
MONGO_DB = os.getenv("MONGO_DB", "mrgr_notifications")

NATS_URL = os.getenv("NATS_URL", "nats://nats:4222")
NATS_CDC_TOPIC = os.getenv("NATS_CDC_TOPIC", "cdc_notifications")
NATS_STREAM_TOPIC = os.getenv("NATS_STREAM_TOPIC", "stream")

# Inputs. backend-api publishes to both; the streams are created by whichever side connects first.
NATS_NOTIFY_STREAM = os.getenv("NATS_NOTIFY_STREAM", NotificationsBusContract.NOTIFY_STREAM)
NATS_NOTIFY_SUBJECT = os.getenv("NATS_NOTIFY_SUBJECT", NotificationsBusContract.NOTIFY_SUBJECT)
NATS_PRESENCE_STREAM = os.getenv("NATS_PRESENCE_STREAM", NotificationsBusContract.PRESENCE_STREAM)
NATS_PRESENCE_SUBJECT = os.getenv("NATS_PRESENCE_SUBJECT", NotificationsBusContract.PRESENCE_SUBJECT)
# A presence not refreshed for this long is ignored (the tab's backend replica may have died
# without reporting the tab gone). Tabs re-send their presence more often than this.
PRESENCE_TTL_SECONDS = int(os.getenv("PRESENCE_TTL_SECONDS", "600"))

# Users of the public API (`/api/notifications/*`, routed here by the proxy) are authenticated by backend-api.
BACKEND_URL = os.getenv("BACKEND_URL", "http://backend-api")
BACKEND_TIMEOUT = float(os.getenv("BACKEND_TIMEOUT", "3"))
# A token's account is cached this long (a revoked token keeps working for at most this).
AUTH_CACHE_SECONDS = float(os.getenv("AUTH_CACHE_SECONDS", "60"))

VAPID_SUBJECT = os.getenv("VAPID_SUBJECT", "mailto:admin@example.com")
NOTIFICATION_RETENTION_DAYS = int(os.getenv("NOTIFICATION_RETENTION_DAYS", "30"))
# A subscription failing longer than this is pruned.
PUSH_SUBSCRIPTION_EXPIRATION_HOURS = int(os.getenv("PUSH_SUBSCRIPTION_EXPIRATION_HOURS", "24"))
