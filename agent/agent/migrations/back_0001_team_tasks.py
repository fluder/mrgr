#!/usr/bin/env python3
"""Undoes 0001_team_tasks.py before an OLDER agent version is started: builds tasks.json from the files
of tasks/, with every change made since. Never run by the agent; needs only plain python3. Stop the
agent first, and run this before the older version starts.

    python3 back_0001_team_tasks.py <local storage folder | one team folder> [--write]

Without --write it only says what it would do. Nothing is deleted: tasks/ is renamed to
tasks.moved-back-<time>, the backups stay. Stopped in the middle: run it again. When one team can't go
back, nothing is written for any team.
"""
import glob
import json
import os
import re
import sys
import time

NAME = "0001_team_tasks"


class Refused(Exception):
    pass


def read_tasks(folder):
    """The tasks of the folder in the order of the list, as the older version keeps them."""
    names, rows, ids = sorted(os.listdir(folder)), [], {}
    for name in names:
        path = os.path.join(folder, name)
        if name.endswith((".json.new", ".json.lock")) or (name.endswith(".json.tmp") and name[:-4] in names):
            continue  # leftovers of a save
        if not name.endswith((".json", ".json.tmp")):
            raise Refused(f"{path} is no task file: move it away and run this again")
        try:
            with open(path, encoding="utf-8") as f:
                task = json.load(f)
            n, task_id = task.pop("n", 0), task["id"]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise Refused(f"{path} can't be read as a task ({e!r}): move it away and run this again") from e
        if task_id in ids:
            raise Refused(f"{path} and {ids[task_id]} have the same id {task_id!r}: move one away and run this again")
        ids[task_id] = name
        rows.append((n, task))
    return [task for _, task in sorted(rows, key=lambda row: row[0])]


def lost(old):
    """The newest backup of tasks.json if it has tasks (or can't be read), else None: with no task in
    tasks/ they are lost, not a team that never had one."""
    backups = {int(m[1] or 1): p for p in glob.glob(glob.escape(old) + ".backup*")
               if (m := re.fullmatch(r".*\.backup(?:-(\d+))?", p, re.DOTALL))}
    if not backups:
        return None
    newest = backups[max(backups)]
    try:
        with open(newest, encoding="utf-8") as f:
            text = f.read()
        return newest if text.strip() and any(isinstance(t, dict) and t.get("id") for t in json.loads(text)) else None
    except (OSError, ValueError, TypeError):
        return newest


def marked(root):
    try:
        with open(os.path.join(root, ".migrations"), encoding="utf-8") as f:
            return NAME in f.read().split()
    except FileNotFoundError:
        return False


def sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def own(path, root):
    """Run as root (docker run): give path the owner of the team folder, else the agent can't save."""
    if os.geteuid() == 0:
        os.chown(path, os.stat(root).st_uid, os.stat(root).st_gid)


def unmark(root):
    path = os.path.join(root, ".migrations")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            left = [name for name in f.read().split() if name != NAME]
        with open(path + ".new", "w", encoding="utf-8") as f:
            f.write("".join(name + "\n" for name in left))
        own(path + ".new", root)
        sync(path + ".new")
        os.replace(path + ".new", path)
        sync(root)


def go_back(root, write):
    old, folder = os.path.join(root, "tasks.json"), os.path.join(root, "tasks")
    part = old + ".part"
    if os.path.exists(os.path.join(root, "tasks.moving")):
        raise Refused("tasks.moving is there: the move to the new form did not finish, start the newer version once")
    has_tasks = os.path.isdir(folder) and bool(os.listdir(folder))
    if has_tasks and os.path.lexists(old):
        raise Refused(f"{old} is there beside tasks/ (an older version wrote it?): look at it and rename it, "
                      "nothing is overwritten")
    tasks = read_tasks(folder) if has_tasks else []
    # Beside a tasks.json a backup is normal once the mark is gone: that team went back already.
    backup = None if tasks or os.path.exists(part) or (os.path.lexists(old) and not marked(root)) else lost(old)
    if backup:
        raise Refused(f"tasks/ is empty or gone, but {backup} has tasks or can't be read: put tasks/ back and run this "
                      "again. If it is lost for good: "
                      + ("move the tasks.json that is there away, " if os.path.lexists(old) else "")
                      + f"rename that backup to tasks.json and remove the line {NAME} from .migrations "
                      "(changes since the move are lost then)")
    if not has_tasks:
        if os.path.exists(part) and not os.path.lexists(old):
            if write:
                os.rename(part, old)
                sync(root)
            return "finishes an interrupted run: tasks.json is back"
        if write:
            unmark(root)
        return "tasks.json is in use already" if os.path.exists(old) else "no tasks"
    aside = folder + time.strftime(".moved-back-%Y%m%d-%H%M%S")
    if os.path.lexists(aside):
        raise Refused(f"{aside} exists already: run this again")
    if write:
        with open(part, "w", encoding="utf-8", opener=lambda path, flags: os.open(path, flags, 0o600)) as f:
            json.dump(tasks, f, ensure_ascii=False, indent=1)
        own(part, root)
        sync(part)
        unmark(root)
        os.rename(folder, aside)
        sync(root)
        os.rename(part, old)
        sync(root)
    return f"{len(tasks)} tasks to tasks.json, tasks/ renamed to {os.path.basename(aside)}"


def main():
    args = [a for a in sys.argv[1:] if a != "--write"]
    if len(args) != 1 or args[0].startswith("-"):
        sys.exit(__doc__)
    write, base = "--write" in sys.argv, os.path.abspath(args[0])
    roots = [base] if os.path.basename(base) == "team" else sorted(glob.glob(os.path.join(glob.escape(base), "*", "team")))
    if not roots or not os.path.isdir(base):
        sys.exit(f"NOTHING FOUND in {base}: no <project>/team folder. Is it the right folder or volume? Nothing changed.")
    for writing in ([False, True] if write else [False]):  # look at every team before the first write
        lines, refused = [], False
        for root in roots:
            try:
                lines.append(f"{root}: {'' if writing else 'would do: '}{go_back(root, writing)}")
            except (Refused, OSError) as e:
                refused = True
                lines.append(f"{root}: NOT CHANGED BACK: {e}")
        if refused:
            break
    print("\n".join(lines))
    if refused and not writing:
        print("Nothing was changed, in no team.")
    sys.exit(1 if refused else 0)


if __name__ == "__main__":
    main()
