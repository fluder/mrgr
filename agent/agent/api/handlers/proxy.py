import base64

import httpx

from api_interface.schemas.old.proxy import ProxyRequestSchema
from common.router import Router

router = Router()
from agent.log import proxy as logger

# Hop-by-hop headers that must not be forwarded
_HOP_BY_HOP = frozenset(
    [
        "connection",
        "host",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailer",
        "transfer-encoding",
        "upgrade",
    ]
)

CHUNK_SIZE = 64 * 1024  # 64 KB


@router.register("proxy_request")
async def handle_proxy_request(req: ProxyRequestSchema):
    req_headers = {k: v for k, v in (req.headers or {}).items() if k.lower() not in _HOP_BY_HOP}
    content = base64.b64decode(req.body) if req.body else None

    logger.info("proxy_request: %s %s", req.method, req.url)
    async with httpx.AsyncClient(follow_redirects=False) as client:
        async with client.stream(
            req.method,
            req.url,
            headers=req_headers,
            cookies=req.cookies or {},
            content=content,
        ) as response:
            resp_headers = {}
            set_cookies = []
            for k, v in response.headers.items():
                if k.lower() in _HOP_BY_HOP:
                    continue
                if k.lower() == "set-cookie":
                    set_cookies.append(v)
                else:
                    resp_headers[k] = v
            yield {"status": response.status_code, "headers": resp_headers, "set_cookies": set_cookies}
            async for chunk in response.aiter_bytes(chunk_size=CHUNK_SIZE):
                yield {"body": base64.b64encode(chunk).decode("ascii")}
