import asyncio
import json
import logging
import traceback
from typing import Optional

from fastapi import APIRouter, Depends
from sse_starlette import EventSourceResponse

from api.deps import account_required_dep, account_projects_service_dep
from entity_stream.entity_stream_consumer import EntityStreamConsumer
from entity_stream.engines.bus.nats import NatsBusEngine
from api.schemas import ENTITY_SCHEMA_MAPPING, StreamPushRequestSchema, StreamPushResponseSchema
from api.schemas.stream import StreamPushErrorSchema
from api_interface.schemas.notifications import NotificationsStreamPushSchema
from api.schemas.account import AccountSchema
from app.entities import Account
from app.exceptions import ConflictUpdate, NotFound
from app.services import AccountsService, ProjectsService
from deps import accounts_service_dep
import settings

router = APIRouter()
logger = logging.getLogger("services")


@router.get("/stream/", tags=["stream"])
async def stream_pull_endpoint(
    resume_token: Optional[str] = None,
    account: Account = Depends(account_required_dep),
):
    """Stream all entity updates for the account via SSE."""
    stream_consumer = EntityStreamConsumer(
        engine=NatsBusEngine(nats_url=settings.NATS_URL),
        stream_topic=f"{settings.NATS_STREAM_TOPIC}.{account.id}",
        resume_token=resume_token,
    )

    async def event_stream():
        try:
            async with stream_consumer:
                async for msg in stream_consumer.consume():
                    yield json.dumps(msg)
        except Exception:
            traceback.print_exc()
            raise
        finally:
            yield json.dumps({
                "resume_token": None,
                "event_type": "invalidate",
                "entity_type": None,
                "entity": None,
            })

    return EventSourceResponse(event_stream())


@router.post("/stream/", tags=["stream"], response_model=StreamPushResponseSchema)
async def stream_push_endpoint(
    data: StreamPushRequestSchema,
    account: Account = Depends(account_required_dep),
    accounts_service: AccountsService = Depends(accounts_service_dep),
    projects_service: ProjectsService = Depends(account_projects_service_dep),
):
    response = StreamPushResponseSchema()
    # Owned by the notifications service: proxied in parallel with the rest, bounded by the client's timeout.
    notifications_task = (
        asyncio.create_task(_push_notifications(account.id, data, response))
        if data.notification_settings or data.notification else None
    )

    # Account settings — only the authenticated account's own entry is processed
    for entity_data in data.account:
        if entity_data.id != account.id:
            continue
        current = await accounts_service.get_by_id(account.id)
        current.merge(entity_data.to_entity(current))
        await accounts_service.save(current)
        response.account.append(AccountSchema.from_entity(current))

    # Projects
    for entity_data in data.project:
        try:
            entity = await projects_service.get(entity_data.id)
        except NotFound:
            entity = await projects_service.create(entity_data.id)
        try:
            entity.merge(entity_data.to_entity())
        except ConflictUpdate:
            print("ConflictUpdate(%s): %s" % (type(entity), entity.id))
        else:
            await projects_service.save(entity)
        schema_cls = ENTITY_SCHEMA_MAPPING[type(entity)]
        response.project.append(schema_cls.from_entity(entity))

    if notifications_task is not None:
        await notifications_task
    return response


async def _push_notifications(account_id: str, data: StreamPushRequestSchema, response: StreamPushResponseSchema) -> None:
    """The notifications service's entities (`notification_settings`, `notification`) in one call. On failure
    they are reported in `response.errors`: the backend can't know their stored state, so the client drops its
    change and keeps what the stream shows."""
    from notifications_runtime import client
    push = NotificationsStreamPushSchema(
        notification_settings=[i for i in data.notification_settings if i.id == account_id],
        notification=[i for i in data.notification if i.account_id == account_id],
    )
    if not push.notification_settings and not push.notification:
        return
    try:
        stored = await client.push_stream(account_id, push)
    except Exception as e:
        logger.warning("notifications service stream push failed: %s", e)
        error = str(e) or type(e).__name__
        for entity_type, items in (("notification_settings", push.notification_settings), ("notification", push.notification)):
            if items:
                response.errors[entity_type] = [StreamPushErrorSchema(id=i.id, error=error) for i in items]
        return
    response.notification_settings = stored.notification_settings
    response.notification = stored.notification
    for entity_type, errors in stored.errors.items():
        response.errors[entity_type] = [StreamPushErrorSchema(id=e.id, error=e.error) for e in errors]
