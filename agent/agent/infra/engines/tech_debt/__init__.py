from __future__ import annotations

import agent.settings as settings
from agent.shared.interfaces.tech_debt_engine import ITechDebtEngine
from agent.utils import to_abs


def get_tech_debt_engine(path: str) -> ITechDebtEngine:
    """Engine for the checkout at *path* (absolute, or relative to ROOT_FOLDER)."""
    from agent.infra.engines.tech_debt.ripgrep.ripgrep import RipgrepTechDebtEngine
    return RipgrepTechDebtEngine(project_dir=to_abs(path, settings.ROOT_FOLDER))
