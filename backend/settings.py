import logging
import os
import re

from api_interface.schemas.notifications import NotificationsBusContract

DEBUG = os.getenv("DEBUG", "false").lower() == "true"


class _MaskTokenFilter(logging.Filter):
    """Masks ?token=<value> in logged request lines (uvicorn access/websocket logs carry the URL)."""
    _re = re.compile(r"\btoken=[^&\s\"']+")

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self._mask(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(self._mask(a) if isinstance(a, str) else a for a in record.args)
        return True

    def _mask(self, text: str) -> str:
        return self._re.sub("token=***", text)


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
        } if not os.getenv("LOG_FILE") else {
            "level": "DEBUG" if DEBUG else "INFO",
            "class": "logging.FileHandler",
            "formatter": "standard",
            "filters": ["mask_token"],
            "filename": os.getenv("LOG_FILE", ""),
        }
    },
    "root": {"handlers": ["default"], "level": "INFO"},
    "loggers": {
        "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
        # Named so dictConfig keeps it: common.tracing logs at import, before this config (its startup line).
        "common": {"handlers": ["default"], "level": "INFO", "propagate": False},
        "services": {
            "handlers": ["default"],
            "level": "DEBUG" if DEBUG else "INFO",
            "propagate": False,
        },
    },
}

APP_TOKEN_SECRET = os.getenv("APP_TOKEN_SECRET", "dev-secret-change-in-production")
APP_TOKEN_ISSUER = os.getenv("APP_TOKEN_ISSUER", "mrgr")
# Signs the per-account media stream keys; empty = no stream keys (publishing with a key is refused).
STREAM_KEY_SECRET = os.getenv("STREAM_KEY_SECRET", "")

# Mail through the Resend HTTP API (infra/mailer.py). Any of the three empty = no mail: emails can not be changed.
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
MAIL_FROM = os.getenv("MAIL_FROM", "").strip()
APP_PUBLIC_URL = os.getenv("APP_PUBLIC_URL", "").rstrip("/")  # base of the links in mails
MAIL_TIMEOUT = float(os.getenv("MAIL_TIMEOUT", "5"))  # seconds, for the whole call

MONGO_PATH = os.getenv("MONGO_PATH", "mongodb://mongo:27017/")
MONGO_DB = os.getenv("MONGO_DB", "mrgr")
MONGO_REPLICA_SET = os.getenv("MONGO_REPLICA_SET", None)

NATS_URL = os.getenv("NATS_URL", "nats://nats:4222")
NATS_CDC_TOPIC = os.getenv("NATS_CDC_TOPIC", "cdc_backend")
NATS_STREAM_TOPIC = os.getenv("NATS_STREAM_TOPIC", "stream")

ADVERTISED_MEDIAMTX_RTSP_URL = os.getenv("ADVERTISED_MEDIAMTX_RTSP_URL", "rtsp://mediamtx:8554")
ADVERTISED_MEDIAMTX_WHEP_URL = os.getenv("ADVERTISED_MEDIAMTX_WHEP_URL")
ADVERTISED_MEDIAMTX_API_URL = os.getenv("ADVERTISED_MEDIAMTX_API_URL")

# Notifications: published to NATS for the notifications service (see infra/notification_queue.py)
NATS_NOTIFY_STREAM = os.getenv("NATS_NOTIFY_STREAM", NotificationsBusContract.NOTIFY_STREAM)
NATS_NOTIFY_SUBJECT = os.getenv("NATS_NOTIFY_SUBJECT", NotificationsBusContract.NOTIFY_SUBJECT)
NATS_PRESENCE_STREAM = os.getenv("NATS_PRESENCE_STREAM", NotificationsBusContract.PRESENCE_STREAM)
NATS_PRESENCE_SUBJECT = os.getenv("NATS_PRESENCE_SUBJECT", NotificationsBusContract.PRESENCE_SUBJECT)
# Internal API of the notifications service (settings push, /api/notifications/* proxy).
NOTIFICATIONS_SERVICE_URL = os.getenv("NOTIFICATIONS_SERVICE_URL", "http://notifications-api")
# Bounds every call to it, e.g. the notification_settings part of a stream push.
NOTIFICATIONS_SERVICE_TIMEOUT = float(os.getenv("NOTIFICATIONS_SERVICE_TIMEOUT", "3"))
