"""Named loggers, one per functional aspect rather than per module.

Import the aspect you're logging for, e.g. ``from agent.log import browser as logger``.
All aspects are children of the "agent" logger configured in cli.py, so they share
its handlers/formatting and can still be filtered independently by name.
"""
import logging
from collections.abc import Sequence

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
    "proxy",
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
    "proxy",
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
proxy = logging.getLogger("agent.proxy")
session = logging.getLogger("agent.session")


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
