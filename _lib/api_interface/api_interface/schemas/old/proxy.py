from typing import Literal

from pydantic import BaseModel


class ProxyRequestSchema(BaseModel):
    type: Literal["proxy_request"] = "proxy_request"
    method: str
    url: str
    headers: dict | None = None
    cookies: dict | None = None
    body: str | None = None
