"""Asks backend-api who a user's token belongs to (`GET /account/token/`, schema
`api_interface.schemas.auth`). backend-api owns accounts and tokens, so revoked tokens are rejected too."""
from typing import Optional

import httpx

from api_interface.schemas.auth import TokenIdentitySchema

__all__ = ["BackendAuthClient", "BackendAuthUnavailable"]


class BackendAuthUnavailable(Exception):
    """backend-api couldn't be asked (down, timeout, unexpected answer)."""


class BackendAuthClient:
    def __init__(self, base_url: str, timeout: float):
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def account_id(self, token: str) -> Optional[str]:
        """The account of `token`, or None if backend-api rejects it (missing, invalid or revoked)."""
        try:
            resp = await self._http().get("/account/token/", headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as e:
            raise BackendAuthUnavailable(f"backend-api unavailable ({type(e).__name__})") from e
        if resp.status_code == 401:
            return None
        if resp.status_code != 200:
            raise BackendAuthUnavailable(f"backend-api answered {resp.status_code}")
        return TokenIdentitySchema.model_validate_json(resp.content).account_id

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self._base_url, timeout=self._timeout)
        return self._client
