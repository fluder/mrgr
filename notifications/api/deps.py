from typing import Optional

from fastapi import Header, HTTPException, Query

from app.exceptions import AuthUnavailable, Unauthorized


async def account_required_dep(
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
) -> str:
    """The account of the user's token (public API). 401 if rejected, 503 if it can't be checked now."""
    from runtime import auth_service
    raw_token = token or (authorization.replace("Bearer ", "").strip() if authorization else "")
    try:
        return await auth_service.authenticate(raw_token)
    except Unauthorized as e:
        raise HTTPException(status_code=401, detail=str(e))
    except AuthUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))


async def internal_account_dep(x_account_id: Optional[str] = Header(default=None)) -> str:
    """The account backend-api acts for (internal API: never routed by the proxy)."""
    if not x_account_id:
        raise HTTPException(status_code=400, detail="X-Account-Id is required")
    return x_account_id
