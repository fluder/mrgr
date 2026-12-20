import time
from dataclasses import dataclass, field

from app.exceptions import AuthUnavailable, Unauthorized
from infra.backend_auth import BackendAuthClient, BackendAuthUnavailable

__all__ = ["AuthService"]


@dataclass
class AuthService:
    """Authenticates users of the public API with backend-api's tokens. A token's account is cached for
    `cache_seconds`, so a revoked token stops working within that time; rejected tokens aren't cached."""
    client: BackendAuthClient
    cache_seconds: float = 60.0
    max_cached: int = 10_000
    # token -> (account_id, expires at, monotonic seconds)
    _cache: dict[str, tuple[str, float]] = field(default_factory=dict)

    async def authenticate(self, token: str) -> str:
        """The account of `token`. Raises `Unauthorized` / `AuthUnavailable`."""
        if not token:
            raise Unauthorized("Token is not specified")
        now = time.monotonic()
        cached = self._cache.get(token)
        if cached is not None and cached[1] > now:
            return cached[0]
        try:
            account_id = await self.client.account_id(token)
        except BackendAuthUnavailable as e:
            raise AuthUnavailable(str(e)) from e
        if account_id is None:
            self._cache.pop(token, None)
            raise Unauthorized("Token is invalid")
        if len(self._cache) >= self.max_cached:
            self._cache = {t: v for t, v in self._cache.items() if v[1] > now}
        self._cache[token] = (account_id, now + self.cache_seconds)
        return account_id
