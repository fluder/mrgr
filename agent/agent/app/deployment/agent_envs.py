"""Environments that agents add and remove themselves (`mrgr deployment add|remove`): only with a vault
marked for them (agent_vaults.py) and never one the user made."""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import TYPE_CHECKING

from .deployment_environment import ALLOW_AGENT_MANAGE, ALLOW_WORKTREE_DEPLOY, DeploymentEnvironment

if TYPE_CHECKING:
    from agent.app.project import Project

logger = logging.getLogger(__name__)

# The name gets into paths, commands and prompts.
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}")
# The words after `mrgr deployment`: an environment called so could not be named in a command.
_COMMANDS = {"add", "remove", "envs", "list", "deploy", "bootstrap", "stop", "restart", "status", "logs", "ssh"}


async def add(project: Project, session_id: str, name: str, vault: str, instance: str, engine: str) -> dict:
    """Adds the environment. Returns what is there already for its first deploy."""
    from agent.app.vault_cli import marked_vault
    context = project.deployment
    name, instance = name.strip(), instance.strip()
    if engine != "dtool":
        raise ValueError(f"not added: agents can only add environments with the engine dtool, {engine!r} would run "
                         "on the machine of mrgr itself")
    for what, value in (("name", name), ("instance", instance)):
        if not _NAME.fullmatch(value):
            raise ValueError(f"not added: the {what} may have letters, digits, '.', '_' and '-', starts with a letter "
                             "or digit and has at most 40 characters")
        if _same(value, "prod"):
            raise ValueError("not added: only the user can add an environment for prod")
    if name.lower() in _COMMANDS:
        raise ValueError(f"not added: {name!r} is a word of the `mrgr deployment` commands, take another name")
    async with context._agent_vaults.lock:
        vault_id = marked_vault(project, vault).id
        for env in context.envs.values():
            if _same(env.name, name):
                raise ValueError(f"not added: there is an environment {env.name!r} already")
            if _same(str(env.engine_settings.get("env") or ""), instance):
                raise ValueError(f"not added: the instance {instance!r} belongs to the environment {env.name!r}")
        env = await context._add_env(name, engine, vault_id, {
            "env": instance, ALLOW_AGENT_MANAGE: True, ALLOW_WORKTREE_DEPLOY: False}, made_by_agent=True)
    logger.info("deployment environment %r added by %s", name, project._session_label(session_id))
    root = project.vaults[vault_id].get_vault_engine().cwd
    return {"name": name, "instance": instance, "branch": env._branch,
            "files": await asyncio.to_thread(lambda: {f: os.path.isfile(os.path.join(root, f))
                                                      for f in ("root.pem", "vault.yml")}),
            "in_stack": await asyncio.to_thread(_in_stack, env, instance)}


def _in_stack(env: DeploymentEnvironment, instance: str) -> bool | None:
    """Whether _stack of the project's branch names the instance; None without project files."""
    return instance in env._engine._known_envs() if env._engine is not None else None


async def remove(project: Project, session_id: str, env_id: str) -> None:
    context = project.deployment
    async with context._agent_vaults.lock:
        env = context.envs.get(env_id)
        if env is None:
            raise ValueError("this environment does not exist any more")
        if not env.made_by_agent:
            raise PermissionError(f"not removed: the user made {env.name!r}, only the user can remove it")
        if not env.agents_manage:
            raise PermissionError(f"not removed: the user has turned off 'Allow agents to manage' for {env.name!r}")
        if any(_same(str(value or ""), "prod") for value in (env.name, env.engine_settings.get("env"))):
            raise PermissionError("not removed: only the user can remove prod")
        if env._deploy_lock.locked() or any(lock.locked() for lock in env._locks.values()):
            raise ValueError(f"not removed: a deploy, stop or restart is running in {env.name!r}, "
                             "try again when it has ended")
        await context.remove_env(env_id)
    logger.info("deployment environment %r removed by %s", env.name, project._session_label(session_id))


def _same(a: str, b: str) -> bool:
    return a.strip().casefold() == b.strip().casefold()
