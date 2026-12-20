# First, before any module it names: what is traced (instrumentation.py; nothing when tracing is off).
import instrumentation  # noqa: F401  isort: skip
import logging.config
from contextlib import asynccontextmanager

from fastapi import FastAPI

import settings
import runtime  # noqa: F401  before setup_tracing: its summary counts (and checks the rules against) these modules
from api import endpoints
from common.tracing import install_task_factory, setup_tracing, trace_http_routes

logging.config.dictConfig(settings.LOGGING_CONFIG)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    install_task_factory()  # in the serving loop, before the background loops start: tasks begin clean
    import runtime
    await runtime.start()
    try:
        yield
    finally:
        await runtime.stop()


app = FastAPI(title="mrgr-notifications", lifespan=lifespan)
app.include_router(endpoints.internal.router)
app.include_router(endpoints.public.router)


if setup_tracing("mrgr-notifications-api"):
    trace_http_routes(app, instrumentation.UNTRACED_ROUTES)
