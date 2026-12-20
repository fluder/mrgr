from __future__ import annotations

import agent.settings as settings
from agent.shared.interfaces.code_search_engine import ICodeSearchEngine
from agent.utils import to_abs


def get_code_search_engine(path: str) -> ICodeSearchEngine:
    """Engine for the checkout at *path* (absolute, or relative to ROOT_FOLDER)."""
    from agent.infra.engines.code_search.ripgrep import RipgrepCodeSearchEngine
    return RipgrepCodeSearchEngine(project_dir=to_abs(path, settings.ROOT_FOLDER))
