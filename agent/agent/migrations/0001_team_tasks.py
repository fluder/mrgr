"""A team's tasks: from one tasks.json with all of them to one file per task.

    <local storage>/<project>/team/tasks.json            before
    <local storage>/<project>/team/tasks/<name>.json     after; `n` is the task's place in the list
    <local storage>/<project>/team/tasks.json.backup[-N] the old file, never overwritten or deleted

Every task is written into tasks.moving/, forced to the disk, read back and compared; only then
tasks.json is renamed to the backup and tasks.moving/ to tasks/. A crash before the first rename starts
again, after it only the second one is left. The way back: back_0001_team_tasks.py.
"""
from __future__ import annotations

import glob
import hashlib
import json
import logging
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from agent.migrations.back_0001_team_tasks import own

logger = logging.getLogger(__name__)


def folders(base: str) -> list[str]:
    return sorted(p for p in glob.glob(os.path.join(glob.escape(base), "*", "team")) if os.path.isdir(p))


def apply(root: str) -> bool:
    old, folder, moving = (os.path.join(root, name) for name in ("tasks.json", "tasks", "tasks.moving"))
    if os.path.isdir(folder) and os.listdir(folder):
        return True  # in the new form (a tasks.json beside it: opening the tasks logs it)
    if os.path.exists(old + ".part"):
        raise ValueError(f"{old}.part is there: going back was interrupted, run back_0001_team_tasks.py again")
    if not os.path.exists(old):
        if not os.path.isdir(moving):
            return False
        os.rename(moving, folder)  # stopped between the two renames
        _sync(root)
        return True
    files, left_out = _read(old)
    try:
        shutil.rmtree(moving, ignore_errors=True)
        _write(moving, files)
        _compare(moving, files)
        backup = _free_name(old + ".backup")
        own(old, root)
        os.rename(old, backup)
    except BaseException:
        shutil.rmtree(moving, ignore_errors=True)
        raise
    _sync(root)
    os.rename(moving, folder)
    _sync(root)
    logger.warning("moved %d tasks of %s to %s (%d unreadable ones only in %s)",
                   len(files), old, folder, left_out, backup)
    return True


def _read(path: str) -> tuple[dict[str, dict], int]:
    """{file name: task} of tasks.json, and how many entries are no task (each named in the log)."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        data = json.loads(text) if text.strip() else []
        if not isinstance(data, list):
            raise ValueError("it has no list of tasks")
    except (OSError, ValueError) as e:
        raise ValueError(f"the tasks file {path} can't be read: {e}") from e
    files: dict[str, dict] = {}
    for i, entry in enumerate(data):
        task_id: Any = entry.get("id") if isinstance(entry, dict) else None
        name = _file(task_id) if isinstance(task_id, str) else ""
        if not name or name in files:
            logger.error("entry %d (id %r) of %s is left out: %s", i + 1, task_id, path,
                         "a task before it has the same id" if name else "it is no task with an id")
            continue
        files[name] = {**entry, "n": i + 1}
    return files, len(data) - len(files)


def _file(task_id: str) -> str:
    # As agent.app.team.task_store.task_key() names them.
    if re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", task_id):
        return task_id + ".json"
    return f"_{hashlib.sha256(task_id.encode('utf-8', 'surrogatepass')).hexdigest()}.json"


def _write(folder: str, files: dict[str, dict]) -> None:
    os.makedirs(folder, mode=0o700)  # for the owner only, as tasks.json was
    for name, task in files.items():
        with open(os.path.join(folder, name), "x", encoding="utf-8",
                  opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
            json.dump(task, f, ensure_ascii=False)
        own(f.name, os.path.dirname(folder))
    own(folder, os.path.dirname(folder))
    with ThreadPoolExecutor(32) as pool:  # the disk takes many at once: one by one is ten times slower
        list(pool.map(lambda name: _sync(os.path.join(folder, name)), files))
    _sync(folder)


def _compare(folder: str, files: dict[str, dict]) -> None:
    back = {}
    for name in os.listdir(folder):
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            back[name] = json.load(f)
    if back != files:
        raise ValueError(f"the tasks read back from {folder} differ")


def _free_name(path: str) -> str:
    name, i = path, 2
    while os.path.lexists(name):
        name, i = f"{path}-{i}", i + 1
    return name


def _sync(path: str) -> None:
    """Force a file or folder to the disk."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
