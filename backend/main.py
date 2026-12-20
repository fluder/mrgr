# First, before any module it names: what is traced (instrumentation.py; nothing when tracing is off).
import instrumentation  # noqa: F401  isort: skip
import logging.config
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.responses import JSONResponse
from starlette import status

import settings
from api import endpoints
from common.tracing import install_task_factory, setup_tracing, trace_http_routes

logging.config.dictConfig(settings.LOGGING_CONFIG)
if not settings.STREAM_KEY_SECRET:
    logging.getLogger(__name__).error("STREAM_KEY_SECRET is not set: stream keys are off, agents can't publish media streams")

# Account tokens are signed with APP_TOKEN_SECRET. The stack renders it empty when the vault has no value for an
# env that requires one: refuse to start then. Unset (local runs) keeps the public code default.
_logger = logging.getLogger("services")
if settings.APP_TOKEN_SECRET == "":
    _logger.error("APP_TOKEN_SECRET is set but empty (vault value app_token_secret.<env> missing): refusing to start")
    raise SystemExit(1)
if "APP_TOKEN_SECRET" not in os.environ:
    _logger.warning("APP_TOKEN_SECRET is not set: account tokens are signed with the public default secret")

@asynccontextmanager
async def lifespan(_app: FastAPI):
    install_task_factory()  # in the serving loop, before the app serves: no task joins its creator's trace
    try:
        yield
    finally:
        import notifications_runtime
        await notifications_runtime.stop()


app = FastAPI(
    title="mrgr-backend",
    root_path="/api",
    lifespan=lifespan,
)
app.include_router(endpoints.stream.router)
app.include_router(endpoints.account.router)
app.include_router(endpoints.ws.router)
app.include_router(endpoints.proxy.router)
app.include_router(endpoints.config.router)
app.include_router(endpoints.preview.router)


if setup_tracing("mrgr-backend-api"):
    trace_http_routes(app, instrumentation.UNTRACED_ROUTES)
