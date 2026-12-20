import hmac
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel

from api.exceptions import UnauthorizedException
from api_interface.schemas.old.misc import MediaMTXConfigSchema
from app.exceptions import Forbidden
from app.services import LoginService
from deps import login_service_dep
import settings

router = APIRouter()


@router.get("/config/mediamtx/", response_model=MediaMTXConfigSchema, tags=["config"])
async def mediamtx_config():
    return MediaMTXConfigSchema(
        rtsp_url=settings.ADVERTISED_MEDIAMTX_RTSP_URL,
        whep_url=settings.ADVERTISED_MEDIAMTX_WHEP_URL,
        api_url=settings.ADVERTISED_MEDIAMTX_API_URL,
    )


class MediaMTXAuthRequest(BaseModel):
    user: str = ""
    password: str = ""
    token: str = ""
    action: str = ""
    path: str = ""


@router.post("/internal/mediamtx/auth", include_in_schema=False)
async def mediamtx_auth(
    data: MediaMTXAuthRequest,
    x_forwarded_for: Optional[str] = Header(default=None),
    login: LoginService = Depends(login_service_dep),
) -> Response:
    """MediaMTX's HTTP auth hook (called directly, never through the proxy): streams live under
    ``<account id>/<stream>``; only that account may publish or read them, with its stream key as
    password (RTSP publishers) or its token (WHEP viewers' Bearer token)."""
    if x_forwarded_for is not None:  # came through the proxy: not for the outside
        raise HTTPException(status_code=404)
    owner, _, stream = data.path.partition("/")
    raw_token = data.token or data.password
    if data.action not in ("publish", "read") or not stream or not raw_token:
        raise UnauthorizedException()
    key = LoginService.stream_key(owner)
    if key is not None and hmac.compare_digest(data.password.encode(), key.encode()):
        return Response(status_code=204)
    try:
        account = await login.authenticate(raw_token)
    except Forbidden:
        account = None
    if account is None or account.id != owner:
        raise UnauthorizedException()
    return Response(status_code=204)
