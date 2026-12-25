"""Named loggers, one per functional aspect rather than per module.

Import the aspect you're logging for, e.g. ``from agent.log import browser as logger``.
All aspects are children of the "agent" logger configured in cli.py, so they share
its handlers/formatting and can still be filtered independently by name.
"""
import asyncio
import logging
import os
import traceback
from collections.abc import Sequence

from common.tracing import limited_text, without_parsed_content

ALL_ASPECTS = (
    "claude",
    "git",
    "rpc",
    "browser",
    "terminal",
    "watch",
    "deploy",
    "persistence",
    "repo_lock",
    "connection",
    "ws_proto",
    "lsp",
    "session",
)

# Aspects that log at DEBUG by default — comment one out to quiet it to WARNING
# without touching the logger definitions or their callers.
ENABLED_ASPECTS = (
    "claude",
    "git",
    "rpc",
    "browser",
    "terminal",
    "watch",
    "deploy",
    "persistence",
    "repo_lock",
    "connection",
    "ws_proto",
    "lsp",
    "session",
)

claude = logging.getLogger("agent.claude")
git = logging.getLogger("agent.git")
rpc = logging.getLogger("agent.rpc")
browser = logging.getLogger("agent.browser")
terminal = logging.getLogger("agent.terminal")
watch = logging.getLogger("agent.watch")
deploy = logging.getLogger("agent.deploy")
persistence = logging.getLogger("agent.persistence")
repo_lock = logging.getLogger("agent.repo_lock")
connection = logging.getLogger("agent.connection")
ws_proto = logging.getLogger("agent.ws_proto")
lsp = logging.getLogger("agent.lsp")
session = logging.getLogger("agent.session")


def log_error_type(task: asyncio.Task) -> None:
    """Done callback for a task nobody may be waiting for: only the type of its error is logged. An
    error nobody reads is logged by asyncio in full, and its text may hold an address or a token."""
    error = None if task.cancelled() else task.exception()
    if error is not None:
        logging.getLogger("agent").warning("background task %s failed: %s", task.get_name(), type(error).__name__)


def error_origin(error: BaseException) -> str:
    """Type of the error and the innermost places it went through, without its text (it may hold an address or a token)."""
    places = [f"{os.path.basename(f.filename)}:{f.lineno}" for f in traceback.extract_tb(error.__traceback__)[-3:]]
    return f"{type(error).__name__} at {' > '.join(places)}"


class SafeFormatter(logging.Formatter):
    """Leaves out what a logged error quotes of the content it failed to parse (see without_parsed_content),
    for an error given as an argument or as exc_info, not for one inside a dict or list. Cuts a very long line."""

    def format(self, record: logging.LogRecord) -> str:
        try:
            text = super().format(record)
        except Exception as broken:  # an argument that can't be printed
            return (f"{self.formatTime(record)} {record.levelname} [{record.name}] [{record.filename}:{record.lineno}] "
                    f"log line can't be printed: {type(broken).__name__}")
        for error in (*(record.args or ()), record.exc_info[1] if record.exc_info else None):
            if isinstance(error, BaseException):
                text = without_parsed_content(text, error)
        return limited_text(text)


def aspect_logger_config(
    enabled: Sequence[str] = ENABLED_ASPECTS, level: str = "DEBUG", disabled_level: str = "WARNING"
) -> dict:
    """Build the ``loggers`` section of a ``logging.config.dictConfig`` dict, one entry per aspect.

    Aspects in ``enabled`` log at ``level``; every other aspect in ALL_ASPECTS is quieted to
    ``disabled_level``. Handlers/propagation come from the parent "agent" logger, so aspect
    entries only need to set a level.
    """
    unknown = set(enabled) - set(ALL_ASPECTS)
    if unknown:
        raise ValueError(f"unknown log aspect(s): {sorted(unknown)}")
    return {
        f"agent.{aspect}": {"level": level if aspect in enabled else disabled_level}
        for aspect in ALL_ASPECTS
    }
