import asyncio

from api_interface.schemas.session import SessionChangeBatchEventSchema, SessionChangeEventSchema
from common import ENTITY_TAG_KEY, log_brief

from common.tracing import traced
from agent.infra.transport.browser_session import BrowserSession
from agent.app.team.tasks import project_lazy_ops, session_dump_for_ui
from . import router

from agent.log import rpc as logger


def to_change_event(op: dict) -> SessionChangeEventSchema:
    return SessionChangeEventSchema(
        op=op["op"],
        path=op["path"],
        value=op.get("value"),
        from_path=op.get("from"),
    )


@traced(kind="session")
async def _send_initial_state(session, send) -> None:
    """The session's current state as one synthetic "add" per top-level field."""
    for field, value in session_dump_for_ui(session).items():
        if field == ENTITY_TAG_KEY:
            continue
        await send([{"op": "add", "path": f"/{field}", "value": value}])


@router.producer
async def session_producer(browser_session: BrowserSession):
    logger.info("Started session producer")
    session = browser_session.session
    changes = session.stream_changes()

    async def send(batch: list[dict]) -> None:
        events = [to_change_event(op) for op in batch]
        for e in events:
            # File contents (vault secrets included) never go to the log: /files values by type only,
            # other values in brief (short scalars as they are, anything nested by size).
            logger.debug("session_change op=%s path=%s value=%s from=%s", e.op, e.path, (f"<{type(e.value).__name__}>" if "/files" in e.path else log_brief(e.value)), e.from_path)
        await browser_session.send_change_event(SessionChangeBatchEventSchema(ops=events))

    # stream_changes() only subscribes once actually iterated -- prime that
    # subscription now, before the snapshot below, so a mutation racing with
    # the dump (e.g. a select_project RPC landing right after connect) can
    # never fall in the gap between "snapshot taken" and "now listening".
    first_op = asyncio.ensure_future(changes.__anext__())
    await asyncio.sleep(0)

    # A fresh stream_changes() subscriber only ever sees *future* mutations,
    # so the session's already-existing state -- notably the default Sandbox
    # created in Session.create(), before this producer ever started -- would
    # otherwise never reach the frontend. Replay it as one synthetic "add" per
    # top-level field, in the same op shape/path the frontend already applies
    # incoming diffs with (see writeValue() in frontend/app_store/rpc/json_patch.ts).
    try:
        await _send_initial_state(session, send)
    finally:
        # Dump is complete (or failed) — unblock flush_pending_changes().
        # Any RPC held off during the dump can now drain its mutations safely:
        # they will patch the already-established frontend state rather than
        # racing with a /container replacement that would wipe them.
        browser_session._producer_ready.set()

    # The dump above is shortened already (session_dump_for_ui), a change is not.
    try:
        await send(project_lazy_ops(session, await first_op))
    except StopAsyncIteration:
        return
    async for batch in changes:
        await send(project_lazy_ops(session, batch))
