"""Internal HTTP API: called by backend-api only (never routed by the proxy). backend-api authenticates the
user and passes the account in `X-Account-Id`. Schemas: `api_interface.schemas.notifications`."""
from fastapi import APIRouter, Depends

from api.deps import internal_account_dep
from api.schemas import notification_from_schema, notification_to_schema, settings_from_schema, settings_to_schema
from api_interface.schemas.notifications import EntityErrorSchema, NotificationsStreamPushSchema, OkSchema

router = APIRouter(prefix="/internal", tags=["internal"])


@router.get("/health/", response_model=OkSchema)
async def health_endpoint() -> OkSchema:
    return OkSchema()


@router.post("/stream/", response_model=NotificationsStreamPushSchema)
async def stream_push_endpoint(
    data: NotificationsStreamPushSchema, account_id: str = Depends(internal_account_dep),
) -> NotificationsStreamPushSchema:
    """The service's entities in a stream push (proxied by backend-api's `POST /api/stream/`): the account's
    notification settings (last write wins) and notifications (marking read). Returns the stored state of each."""
    from runtime import notifications_service, settings_service
    response = NotificationsStreamPushSchema()
    for item in data.notification_settings:
        if item.id != account_id:
            continue
        stored = await settings_service.update(account_id, settings_from_schema(item, account_id))
        response.notification_settings.append(settings_to_schema(stored))
    applied, rejected = await notifications_service.apply_client_changes(
        account_id, [notification_from_schema(n, account_id) for n in data.notification],
    )
    response.notification = [notification_to_schema(n) for n in applied]
    if rejected:
        response.errors["notification"] = [EntityErrorSchema(id=i, error="not applied") for i in rejected]
    return response
