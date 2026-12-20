__all__ = ["Unauthorized", "AuthUnavailable"]


class Unauthorized(Exception):
    """The user's token is missing, invalid or revoked."""


class AuthUnavailable(Exception):
    """The token couldn't be checked right now (backend-api unreachable)."""
