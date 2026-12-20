"""Harness catalog: what agent backends can be installed and what is, with its config.

- `harness.py` — Harness, an installed harness, its env and probe/auth flows
- `harness_catalog.py` — HarnessCatalog, the registry of available and installed harnesses
- `vault.py`   — the global agents vault holding harness credentials

HarnessInfo lives in agent.shared.types; the installable list comes from the
ACP agent registry (agent.infra.engines.agent.acp.registry).
"""

from __future__ import annotations

from agent.shared.types import HarnessInfo

from .harness_catalog import HarnessCatalog
from .harness import Harness
from .vault import AGENTS_VAULT_NAME, agents_vault
from agent.infra.engines.agent.acp import registry as acp_registry

__all__ = [
    "Harness",
    "HarnessCatalog",
    "HarnessInfo",
    "AGENTS_VAULT_NAME",
    "agents_vault",
    "harness_catalog",
    "initialize_harness_catalog",
]

harness_catalog = HarnessCatalog(available={}, installed={})

# TODO: think how async stuff may be started during constructing app entities singletons
async def initialize_harness_catalog() -> None:
    harness_catalog.available = dict(acp_registry.agents())
    await harness_catalog._restore()
    # Keep the cached registry fresh without blocking startup; registry.refresh
    # only re-fetches when the cache is stale (see acp.registry._MAX_AGE).
    harness_catalog.create_task(harness_catalog._refresh_loop(), name="harness-registry-refresh")
