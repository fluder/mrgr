# TODO: We should rethink where to place this

"""
Env vars ACP registry agents read for auth/config.

ACP dropped the ``env_var`` auth method, so agents don't advertise these;
``env_vars.json`` is a researched table.
"""

import json
import os
from functools import cache

from agent.log import claude as logger
from agent.shared.types import HarnessEnvVar

_PATH = os.path.join(os.path.dirname(__file__), "env_vars.json")


@cache
def _table() -> dict[str, dict]:
    try:
        with open(_PATH) as f:
            return {a["id"]: a for a in json.load(f).get("agents", [])}
    except Exception:
        logger.warning("acp-env-vars: table unreadable at %s", _PATH, exc_info=True)
        return {}


def env_vars_for(agent_id: str) -> list[HarnessEnvVar]:
    entry = _table().get(agent_id) or {}
    result = []
    for v in entry.get("envVars", []):
        try:
            result.append(HarnessEnvVar(**{k: v[k] for k in ("name", "kind", "secret", "sufficient", "description") if k in v}))
        except Exception:
            continue
    return result


def agent_meta(agent_id: str) -> dict:
    """multiProvider/notes for an agent, empty when the table doesn't know it."""
    entry = _table().get(agent_id) or {}
    return {"multi_provider": bool(entry.get("multiProvider")), "notes": entry.get("notes") or None}


def credential_files_for(agent_id: str) -> list[str]:
    """Home-relative paths (`~/...`) where the agent keeps its login; annotations like "(read-only)" dropped."""
    entry = _table().get(agent_id) or {}
    paths = []
    for raw in entry.get("credentialFiles") or []:
        path = str(raw).split(" ", 1)[0]
        if path.startswith("~/") and len(path) > 2:
            paths.append(path)
    return paths
