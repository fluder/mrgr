"""Runs the numbered migrations of this folder (0001_<name>.py, 0002_...), in order, on the agent's
start before any data is opened. By hand, with the agent stopped:

    python -m agent.migrations.runner <local storage folder>

A migration has folders(base): the data folders it is for, and apply(folder): True when the folder is
in the new form (its name then goes into <folder>/.migrations and it is not run there again), False
when there is nothing to migrate yet. One that raises has changed nothing: it is logged and tried
again on the next start; opening that data refuses meanwhile, the other folders go on.
"""
from __future__ import annotations

import fcntl
import logging
import os
import sys
from importlib import import_module
from pathlib import Path

from agent.migrations.back_0001_team_tasks import own

logger = logging.getLogger(__name__)


def applied(folder: str) -> list[str]:
    try:
        return Path(folder, ".migrations").read_text(encoding="utf-8").split()
    except FileNotFoundError:
        return []


def _mark(folder: str, name: str) -> None:
    path = os.path.join(folder, ".migrations")
    with open(path + ".new", "w", encoding="utf-8") as f:
        f.write("\n".join([*applied(folder), name]) + "\n")
        f.flush()
        os.fsync(f.fileno())
    own(path + ".new", folder)
    os.replace(path + ".new", path)


def run_all(base: str) -> None:
    for name in sorted(p.stem for p in Path(__file__).parent.glob("[0-9][0-9][0-9][0-9]_*.py")):
        migration = import_module(f"agent.migrations.{name}")
        for folder in migration.folders(base):
            try:
                fd = os.open(folder, os.O_RDONLY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX)  # another agent process starting meanwhile waits
                    if name not in applied(folder) and migration.apply(folder):
                        _mark(folder, name)
                finally:
                    os.close(fd)
            except Exception:
                logger.exception("MIGRATION %s of %s FAILED: nothing changed, the next start tries again", name, folder)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_all(sys.argv[1])
