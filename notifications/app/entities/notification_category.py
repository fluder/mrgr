from enum import StrEnum

__all__ = ["NotificationCategory"]


class NotificationCategory(StrEnum):
    TURN_ENDED = "turn_ended"
    TURN_FAILED = "turn_failed"
    HANDIN_READY = "handin_ready"
