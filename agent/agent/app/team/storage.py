"""Where team data lives, and small file helpers.

Team data is the user's, not the project's: it never goes into a repository and is never
reachable from an agent's sandbox (agents change it only through the `mrgr` CLI).

    <local_storage>/_global/teams/
        teams.json                                  teams and their members
        project_links.json                          links between projects
        templates/                                  template overrides, all teams
        teams/<team-id>/templates/                  template overrides, one team
        teams/<team-id>/members/<member-id>/templates/   template overrides, one member
        teams/<team-id>/members/<member-id>/knowledge.yaml   what it starts with in each project
    <local_storage>/<project hash>/team/
        project_team.json                           team, members off, contact, branch, settings, sessions
        inbox.jsonl                                 every message of the project's team
        tasks/<task-id>.json                        one task each (task_store.py)
        notes/<member-id>.md                        state notes
        notes/<member-id>.history.jsonl             notes history log (`mrgr notes log`)
        log/<member-id>.jsonl                       scheduler log
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from typing import Any

import agent.settings as settings

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
_SAFE_TEMPLATE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.j2$")


def safe_id(value: str) -> str:
    if not _SAFE_ID.match(value or ""):
        raise ValueError(f"invalid id {value!r}")
    return value


def safe_template(name: str) -> str:
    if not _SAFE_TEMPLATE.match(name or "") or ".." in name:
        raise ValueError(f"invalid template name {name!r}")
    return name


def global_root() -> str:
    return os.path.join(settings.LOCAL_STORAGE_FOLDER, "_global", "teams")


def teams_file() -> str:
    return os.path.join(global_root(), "teams.json")


def all_teams_templates_dir() -> str:
    return os.path.join(global_root(), "templates")


def team_templates_dir(team_id: str) -> str:
    return os.path.join(global_root(), "teams", safe_id(team_id), "templates")


def member_templates_dir(team_id: str, member_id: str) -> str:
    return os.path.join(global_root(), "teams", safe_id(team_id), "members", safe_id(member_id), "templates")


def member_knowledge_file(team_id: str, member_id: str) -> str:
    """The knowledge file a member was added with: each project starts the member with it."""
    return os.path.join(os.path.dirname(member_templates_dir(team_id, member_id)), "knowledge.yaml")


def project_root(location: str) -> str:
    # Same hashing as get_local_storage_sandbox_engine: next to the project's agent sessions.
    project_hash = hashlib.sha256(location.encode()).hexdigest()[:16]
    return os.path.join(settings.LOCAL_STORAGE_FOLDER, project_hash, "team")


def read_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def write_json_all(files: dict[str, Any]) -> None:
    """Write several files (path -> data), all or none: an error leaves every file as it was."""
    ready: list[tuple[str, str]] = []
    old: dict[str, str | None] = {}
    try:
        for path, data in files.items():
            new = f"{path}.new"
            ready.append((new, path))
            write_json(new, data)
        for new, path in ready:
            before = read_text(path) if os.path.exists(path) else None
            os.replace(new, path)
            old[path] = before
    except BaseException:
        for path, text in old.items():
            os.remove(path) if text is None else write_text(path, text)
        for new, _ in ready:
            if os.path.exists(new):
                os.remove(new)
        raise


def read_text(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def write_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def append_jsonl(path: str, record: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", errors="replace") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def read_jsonl(path: str) -> list[dict]:
    out: list[dict] = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return out
