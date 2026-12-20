"""Public HTTP API: `/api/notifications/*` is routed here by the proxy (as `/public/*`). Users are
authenticated with backend-api's tokens (`Authorization: Bearer ...` or `?token=`), see `AuthService`.
Schemas: `api_interface.schemas.notifications`."""
from typing import Optional

from fastapi import APIRouter, Depends, Header

from api.deps import account_required_dep
from api_interface.schemas.notifications import (
    OkSchema, SentCountSchema, SubscribedSchema, SubscribeSchema, TestPushSchema, UnsubscribeSchema,
    UpdatedCountSchema, VapidKeySchema,
)

router = APIRouter(prefix="/public", tags=["public"])


@router.get("/vapid_key/", response_model=VapidKeySchema)
async def vapid_key_endpoint(account_id: str = Depends(account_required_dep)) -> VapidKeySchema:
    from runtime import push_service
    return VapidKeySchema(public_key=await push_service.public_key())


@router.post("/subscriptions/", response_model=SubscribedSchema)
async def subscribe_endpoint(
    data: SubscribeSchema,
    account_id: str = Depends(account_required_dep),
    user_agent: Optional[str] = Header(default=None),
) -> SubscribedSchema:
    from runtime import push_service
    sub = await push_service.subscribe(account_id, data.endpoint, data.keys, user_agent)
    return SubscribedSchema(id=sub.id)


@router.post("/subscriptions/delete/", response_model=OkSchema)
async def unsubscribe_endpoint(data: UnsubscribeSchema, account_id: str = Depends(account_required_dep)) -> OkSchema:
    from runtime import push_service
    await push_service.unsubscribe(account_id, data.endpoint)
    return OkSchema()


@router.post("/read_all/", response_model=UpdatedCountSchema)
async def read_all_endpoint(account_id: str = Depends(account_required_dep)) -> UpdatedCountSchema:
    """"Mark all as read" (single notifications are marked read through the stream push)."""
    from runtime import notifications_service
    return UpdatedCountSchema(updated=await notifications_service.mark_all_read(account_id))


@router.post("/seen/", response_model=UpdatedCountSchema)
async def seen_endpoint(account_id: str = Depends(account_required_dep)) -> UpdatedCountSchema:
    from runtime import notifications_service
    return UpdatedCountSchema(updated=await notifications_service.mark_seen(account_id))


@router.post("/test/", response_model=SentCountSchema)
async def test_endpoint(data: TestPushSchema, account_id: str = Depends(account_required_dep)) -> SentCountSchema:
    """Sends a push to all of the account's devices (bypasses preferences; for "Send test")."""
    from runtime import push_service
    return SentCountSchema(sent=await push_service.send_test(account_id, data.title, data.body))
