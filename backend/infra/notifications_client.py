"""HTTP client of the notifications service's internal API (`/internal/...`): the stream push of its entities.
(Its user-facing API, `/api/notifications/*`, is routed to it by the proxy.) Request and response schemas:
`api_interface.schemas.notifications`. Every call is bounded by a timeout, so a slow or dead service never
blocks the caller for long."""
import logging
from typing import Optional, TypeVar

import httpx
from pydantic import BaseModel

from api_interface.schemas.notifications import NotificationsStreamPushSchema

logger = logging.getLogger("services")

__all__ = ["NotificationsClient", "NotificationsServiceError"]

R = TypeVar("R", bound=BaseModel)


class NotificationsServiceError(Exception):
    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message)
        self.status_code = status_code


class NotificationsClient:
    def __init__(self, base_url: str, timeout: float):
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._client: Optional[httpx.AsyncClient] = None

    async def push_stream(self, account_id: str, push: NotificationsStreamPushSchema) -> NotificationsStreamPushSchema:
        """The service's entities of a stream push; returns the stored state of each."""
        return await self._request("POST", "stream/", account_id, NotificationsStreamPushSchema, push)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(base_url=self._base_url, timeout=self._timeout)
        return self._client

    async def _request(self, method: str, path: str, account_id: str, response_schema: type[R],
                       body: Optional[BaseModel] = None) -> R:
        headers = {"X-Account-Id": account_id}
        try:
            resp = await self._http().request(
                method, f"/internal/{path}",
                content=body.model_dump_json() if body is not None else None,
                headers={**headers, "Content-Type": "application/json"} if body is not None else headers,
            )
        except httpx.TimeoutException as e:
            raise NotificationsServiceError(f"notifications service timeout ({type(e).__name__})", 504) from e
        except httpx.HTTPError as e:
            raise NotificationsServiceError(f"notifications service unavailable ({type(e).__name__})") from e
        if resp.status_code >= 400:
            raise NotificationsServiceError(f"notifications service error {resp.status_code}: {resp.text[:200]}",
                                            502 if resp.status_code >= 500 else resp.status_code)
        return response_schema.model_validate_json(resp.content)
