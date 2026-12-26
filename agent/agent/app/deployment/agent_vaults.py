"""Vaults marked for agents: an environment that agents manage takes only a marked vault."""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Callable, Coroutine, Iterable

from agent.shared.interfaces.vault import IVault

if TYPE_CHECKING:
    from .deployment_environment import DeploymentEnvironment

_NOT_LOADED = "the vaults and environments of this project are not loaded yet, try again in a moment"


async def whole_save(save: Coroutine) -> None:
    """Awaits save to its end also when the caller is cancelled: a file is written in a thread, which goes on
    after a cancel and would overwrite what the caller then saves to take the change back."""
    task = asyncio.ensure_future(save)
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        raise


class AgentVaults:
    """The rule in both directions. Its callers hold `lock` from the check until the change is saved
    (or taken back), so no two changes can break the rule together. Environments saved before the rule
    existed are not touched: it is checked when they change."""

    def __init__(self, get_vault: Callable[[str | None], IVault | None],
                 get_envs: Callable[[], Iterable[DeploymentEnvironment]]) -> None:
        self.lock = asyncio.Lock()
        # Set when the project has restored them.
        self.vaults_loaded = False
        self.envs_loaded = False
        self._get_vault = get_vault
        self._get_envs = get_envs

    @property
    def _loaded(self) -> bool:
        return self.vaults_loaded and self.envs_loaded

    def check_env(self, vault_id: str | None, agents_manage: bool) -> None:
        """ValueError when an environment may not have this vault (without a vault: always allowed)."""
        if not agents_manage or not vault_id:
            return
        if not self._loaded:
            raise ValueError(_NOT_LOADED)
        vault = self._get_vault(vault_id)
        if vault is None:
            raise ValueError("agents may only manage environments with a vault marked for them: the chosen vault "
                             "does not exist any more, choose another one or turn the switch off")
        if vault.agents_allowed is not True:
            raise ValueError("agents may only manage environments with a vault marked for them: "
                             f"mark {vault.name or 'the vault'} or turn the switch off")

    def check_release(self, vault_id: str) -> None:
        """ValueError when the vault may not lose its mark or be removed: agents manage environments with it."""
        if not self._loaded:
            raise ValueError(_NOT_LOADED)
        names = [env.name for env in self._get_envs() if env.agents_manage and env.vault_id == vault_id]
        if names:
            raise ValueError(f"agents manage {', '.join(names)} with this vault: choose another vault there "
                             "or turn the switch off first")
