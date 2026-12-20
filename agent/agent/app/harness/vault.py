"""The agents vault: harnesses are per machine, so their credentials can't live in a project vault."""

from __future__ import annotations

import json
import os
import re
from urllib.parse import quote

from agent.infra.engines.vault.local_folder.local_folder import LocalFolderVaultEngine
import agent.settings as settings
from agent.shared.interfaces.vault_engine import IVaultEngine

AGENTS_VAULT_NAME = "Agents"

SECRET_MASK = "*******"

_VALID_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_agents_vault_engine: IVaultEngine | None = None


def agents_vault() -> IVaultEngine:
    """Shared instance: projects mount it in their vault sandbox, so edits there reach the catalog's watcher."""
    global _agents_vault_engine
    if _agents_vault_engine is None:
        _agents_vault_engine = LocalFolderVaultEngine(os.path.join(settings.LOCAL_STORAGE_FOLDER, "_global", "vault"))
    return _agents_vault_engine


def env_path(harness_id: str) -> str:
    # Quote (reversibly) any filename-forbidden chars: ids are not ours to format.
    return f"agents/{quote(harness_id, safe='')}.env"


def format_env(env: dict[str, str]) -> str:
    # Quote (JSON-style) only values a plain line would mangle.
    def value(v: str) -> str:
        return json.dumps(v) if v != v.strip() or "\n" in v or v[:1] in ('"', "'") else v
    return "".join(f"{k}={value(v)}\n" for k, v in env.items())


def parse_env(text: str) -> dict[str, str]:
    env: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, v = line.partition("=")
        name, v = name.strip(), v.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        if not _VALID_ENV_NAME.match(name):
            continue
        if len(v) >= 2 and v[0] == v[-1] == '"':
            try:
                v = json.loads(v)
            except ValueError:
                v = v[1:-1]
        elif len(v) >= 2 and v[0] == v[-1] == "'":
            v = v[1:-1]
        env[name] = v
    return env


def restrict_env_files(folder: str) -> None:
    # Files created from the editor get the default umask; credentials must stay owner-only.
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if os.path.isfile(path) and os.stat(path).st_mode & 0o077:
            os.chmod(path, 0o600)


async def read_env(vault: IVaultEngine, harness_id: str) -> dict[str, str] | None:
    """None when the harness has no env file yet."""
    try:
        return parse_env(await vault.read_file(env_path(harness_id)))
    except FileNotFoundError:
        return None

