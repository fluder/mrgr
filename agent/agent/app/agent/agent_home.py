# TODO: Should be in infra

"""A separate HOME for each ACP agent.

Agents keep logins and config in their home (`~/.codex`, `~/.config/...`). Giving each its own keeps
that data apart, so one agent can be reset (or inspected) without touching the others or the mrgr
user's own files. Homes live in settings.AGENT_HOMES_ROOT, inside the mrgr home volume.
"""
import json
import logging
import os
import re
from datetime import datetime
import shutil

import agent.settings as settings
from agent.infra.engines.agent.acp import env_vars as _env_vars
from agent.infra.engines.agent.acp.env_vars import credential_files_for

logger = logging.getLogger(__name__)

# Linked from the real home: the identity agents need to work on repos.
_SHARED = (".gitconfig", ".config/git", ".ssh")
# Copied instead of linked: a jail sees only the agent's home, so a link to the real home dangles
# there, and Fence (bwrap) fails to start when it protects $HOME/.gitconfig through such a link
# ("Can't create file at …/.gitconfig").
_COPIED = (".gitconfig", ".config/git")


def _share(real: str, home: str) -> None:
    """Give a home the identity files of the real home (git config copied, the rest linked)."""
    for rel in _SHARED:
        src, dst = os.path.join(real, rel), os.path.join(home, rel)
        if rel in _COPIED:
            if os.path.islink(dst):
                os.unlink(dst)  # a link made before: dangles in a jail
            if not os.path.exists(src) or os.path.lexists(dst):
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                if os.path.isdir(src):
                    shutil.copytree(src, dst, symlinks=False)
                else:
                    shutil.copy2(src, dst)
            except OSError:
                logger.warning("Agent home: copying %s failed", rel, exc_info=True)
            continue
        if os.path.exists(src) and not os.path.lexists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.symlink(src, dst)
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _real_home() -> str:
    return os.path.expanduser("~")


def home_dir(harness_id: str) -> str:
    if not _SAFE_ID.match(harness_id or ""):
        raise ValueError(f"invalid harness id {harness_id!r}")
    return os.path.join(settings.AGENT_HOMES_ROOT, harness_id)


def _registry_id(harness_id: str) -> str:
    return harness_id[4:] if harness_id.startswith("acp-") else harness_id


def ensure_home(harness_id: str) -> str:
    """Create the agent's home on first use; returns its path."""
    global _retired
    if not _retired:
        _retired = True
        retire_member_homes()
    home = home_dir(harness_id)
    real = _real_home()
    os.makedirs(home, mode=0o700, exist_ok=True)
    # Once per agent, ever: the marker sits outside the home so a reset doesn't bring old logins back.
    marker = os.path.join(settings.AGENT_HOMES_ROOT, f".{harness_id}.imported")
    if not os.path.exists(marker):
        _import_logins(harness_id, home, real)
        open(marker, "w").close()
    _share(real, home)
    return home


def _import_logins(harness_id: str, home: str, real: str) -> None:
    # Logins made before agents had their own home live in the shared one; copy them once
    # so existing setups keep working.
    for path in credential_files_for(_registry_id(harness_id)):
        rel = path[2:].rstrip("/")
        src, dst = os.path.join(real, rel), os.path.join(home, rel)
        try:
            if os.path.isdir(src):
                shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
            elif os.path.isfile(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
            else:
                continue
            logger.info("Agent home %s: imported %s", harness_id, path)
        except OSError:
            logger.warning("Agent home %s: failed to import %s", harness_id, path, exc_info=True)


def home_env(harness_id: str) -> dict[str, str]:
    """Env that points the agent at its own home."""
    home = ensure_home(harness_id)
    real = _real_home()
    return {
        "HOME": home,
        # Set explicitly: the container may set XDG_* to the shared home.
        "XDG_CONFIG_HOME": os.path.join(home, ".config"),
        "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
        "XDG_STATE_HOME": os.path.join(home, ".local", "state"),
        "XDG_CACHE_HOME": os.path.join(home, ".cache"),
        # Package caches stay shared: install() fills them, and they hold no credentials.
        "npm_config_cache": os.environ.get("npm_config_cache") or os.path.join(real, ".npm"),
        "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR") or os.path.join(real, ".cache", "uv"),
        "UV_PYTHON_INSTALL_DIR": os.environ.get("UV_PYTHON_INSTALL_DIR") or os.path.join(real, ".local", "share", "uv", "python"),
    }


def remove_home(harness_id: str) -> None:
    """Delete everything the agent stored in its home (links to shared files are removed, not followed)."""
    shutil.rmtree(home_dir(harness_id), ignore_errors=True)


# -- team members: the agent's own memory hidden in the jail (team PoC) ---------------------
#
# A team member's memory is mrgr's (state note, knowledge base). Members run in their agent's
# own home, so they share its login (one login, refreshed in one place). The folders and files
# where the agent keeps its own memory (Claude's ~/.claude/projects, Codex's ~/.codex/memories,
# ...) are replaced in the member's jail: a folder by an empty one that lives as long as the jail,
# a file by an empty read-only file. The locations come from memory_paths.json; an agent that
# isn't listed, or a session without a jail (engine "none"), keeps its memory.

_MEMORY_TABLE = os.path.join(os.path.dirname(os.path.abspath(_env_vars.__file__)), "memory_paths.json")
_memory_table: dict | None = None


def _memory_entry(harness_id: str) -> dict:
    global _memory_table
    if _memory_table is None:
        try:
            with open(_MEMORY_TABLE, encoding="utf-8") as f:
                _memory_table = json.load(f).get("agents") or {}
        except (OSError, ValueError):
            logger.warning("Agent memory table %s unreadable", _MEMORY_TABLE, exc_info=True)
            _memory_table = {}
    return _memory_table.get(_registry_id(harness_id)) or {}


def _rel_paths(values) -> list[str]:
    return [str(p) for p in values or []
            if p and not str(p).startswith(("/", "..")) and ".." not in str(p).split("/")]


def _memory_entries(harness_id: str) -> list[str]:
    return _rel_paths(_memory_entry(harness_id).get("paths"))


def memory_env(harness_id: str) -> dict[str, str]:
    """Env for every team member session of the agent: the harness's own memory switches."""
    env = _memory_entry(harness_id).get("env") or {}
    return {str(k): str(v) for k, v in env.items()} if isinstance(env, dict) else {}


def memory_paths(harness_id: str) -> list[str]:
    """Absolute paths, in the agent's home, to hide from a team member's agent. Missing ones are
    created (an empty folder or file): a jail can only cover what exists, and a member must not
    create one that the others (or the user's own sessions) would then read."""
    home = ensure_home(harness_id)
    out: list[str] = []
    for rel in _memory_entries(harness_id):
        is_dir = rel.endswith("/")
        path = os.path.join(home, rel.rstrip("/"))
        try:
            if os.path.islink(path):
                continue  # never follow a link out of the home
            if is_dir:
                os.makedirs(path, mode=0o700, exist_ok=True)
                if not os.path.isdir(path):
                    continue
            else:
                os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
                if not os.path.exists(path):
                    open(path, "a").close()
                if not os.path.isfile(path):
                    continue
            out.append(path)
        except OSError:
            logger.warning("Agent home %s: can't prepare %s for hiding", harness_id, rel, exc_info=True)
    return out


# Before this, each member session had a home of its own (".m-<session>" next to the agent's):
# fold a login refreshed there back into the agent's home, then delete those homes.

_OLD_MEMBER_SEP = ".m-"
_retired = False


def _expiry(value) -> float:
    best = 0.0
    if isinstance(value, dict):
        for k, v in value.items():
            if "expir" in str(k).lower():
                t = 0.0
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    t = v / 1000 if v > 1e11 else float(v)
                elif isinstance(v, str):
                    try:
                        t = datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp()
                    except ValueError:
                        t = 0.0
                best = max(best, t)
            else:
                best = max(best, _expiry(v))
    elif isinstance(value, list):
        for v in value:
            best = max(best, _expiry(v))
    return best


def _login_rank(path: str) -> tuple[float, float]:
    """The live copy of a login: the latest expiry inside it, then the newest file."""
    mtime = os.path.getmtime(path)
    try:
        with open(path, encoding="utf-8") as f:
            return _expiry(json.load(f)), mtime
    except (OSError, ValueError):
        return 0.0, mtime


def retire_member_homes() -> None:
    root = settings.AGENT_HOMES_ROOT
    try:
        names = [n for n in os.listdir(root) if _OLD_MEMBER_SEP in n and os.path.isdir(os.path.join(root, n))]
    except OSError:
        return
    for name in names:
        harness_id = name.split(_OLD_MEMBER_SEP, 1)[0]
        old = os.path.join(root, name)
        shared = os.path.join(root, harness_id)
        try:
            if _SAFE_ID.match(harness_id) and os.path.isdir(shared):
                for path in credential_files_for(_registry_id(harness_id)):
                    rel = path[2:].rstrip("/") if path.startswith("~/") else ""
                    if not rel or path.endswith("/"):
                        continue
                    src, dst = os.path.join(old, rel), os.path.join(shared, rel)
                    if not os.path.isfile(src) or os.path.islink(src):
                        continue
                    if os.path.isfile(dst) and (os.path.samefile(src, dst) or _login_rank(dst) >= _login_rank(src)):
                        continue
                    tmp = f"{dst}.mrgr-tmp"
                    shutil.copy2(src, tmp)
                    os.chmod(tmp, 0o600)
                    os.replace(tmp, dst)
                    logger.info("Agent home %s: kept the login refreshed in %s", harness_id, name)
        except OSError:
            logger.warning("Agent home %s: checking the login in %s failed", harness_id, name, exc_info=True)
        shutil.rmtree(old, ignore_errors=True)
        logger.info("Agent home: removed the old member home %s", name)
