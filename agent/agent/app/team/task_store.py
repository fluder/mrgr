"""Where a project's tasks are kept: one key per task in the key-value engine of its team folder,
tasks/<name>.json (TeamTask; `n` is its place in the list). An older version kept them all in
tasks.json: agent/migrations/0001_team_tasks.py moves them before a team is loaded."""
from __future__ import annotations

import hashlib
import logging
import os
import re

from agent.migrations.back_0001_team_tasks import lost
from agent.migrations.runner import applied

logger = logging.getLogger(__name__)

PREFIX = "tasks/"
_PLAIN = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


def task_key(task_id: str) -> str:
    """The key of a task: its id, or "_<hash>" for an id with capitals (two ids must not share a file
    on a disk that ignores case) or with anything else that is no plain file name."""
    if _PLAIN.fullmatch(task_id):
        return PREFIX + task_id
    return f"{PREFIX}_{hashlib.sha256(task_id.encode('utf-8', 'surrogatepass')).hexdigest()}"


def check_moved(root: str, keys: list[str]) -> None:
    """Refuse tasks that were not moved from tasks.json: the board would be empty, or miss them."""
    old = os.path.join(root, "tasks.json")
    unfinished = not keys and any(os.path.exists(p) for p in (old + ".part", os.path.join(root, "tasks.moving")))
    if not unfinished and not os.path.exists(old):
        backup = None if keys else lost(old)
        if backup:
            raise RuntimeError(f"tasks/ in {root} is empty or gone, but {backup} has tasks: put tasks/ back, or "
                               "rename that backup to tasks.json and remove the line 0001_team_tasks from .migrations")
        return
    if not keys or "0001_team_tasks" not in applied(root):
        raise RuntimeError(f"the tasks in {old} were not moved to the new form, see the log of the agent's start")
    logger.error("team: %s is NOT READ: the tasks are in tasks/ since the move, an older version of the agent "
                 "wrote this file later", old)
