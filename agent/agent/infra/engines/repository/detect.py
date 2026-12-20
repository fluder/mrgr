from __future__ import annotations

from typing import Optional

import agent.settings as settings
from agent.shared.interfaces.repository_engine import IRepositoryEngine
from agent.utils import to_abs
from agent.utils.git import open_repo

import logging
logger = logging.getLogger(__name__)


def detect_repo_engine(path: Optional[str]) -> Optional[IRepositoryEngine]:
    if not path:
        return None
    abs_path = to_abs(path, settings.ROOT_FOLDER)
    try:
        open_repo(abs_path)
    except ValueError:
        logger.debug("detect_repo_engine: failed to open repo at %s", abs_path, exc_info=True)
        return None
    from agent.infra.engines.repository.git.git import GitRepositoryEngine
    return GitRepositoryEngine()


def detect_repo_url(path: Optional[str], remote: str = "origin") -> Optional[str]:
    """Return the URL of a remote for the git repo at path, or None."""
    if not path:
        return None
    abs_path = to_abs(path, settings.ROOT_FOLDER)
    try:
        repo = open_repo(abs_path)
        r = repo.remotes[remote]
        return r.url
    except Exception:
        return None
