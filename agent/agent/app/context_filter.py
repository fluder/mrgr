"""Context shared with a prompt must never carry vault items (secrets): the UI does not offer them,
this drops them again if they arrive anyway (old client, other caller)."""
import logging
from typing import Any, Iterable

from .harness import AGENTS_VAULT_NAME

logger = logging.getLogger(__name__)

# A vault path is <vault name>/files/<path> or <vault name>/keys/<key> (see VaultSandboxEngine).
_VAULT_AREAS = ("files", "keys")


def vault_names(project: Any) -> set[str]:
    names = {AGENTS_VAULT_NAME}
    for vault_id, vault in (getattr(project, "vaults", None) or {}).items():
        names.add(vault.name or vault_id)
    return names


def drop_vault_files(files: Iterable[str] | None, project: Any) -> list[str]:
    """`files` without vault paths; the count dropped is logged."""
    files = list(files or [])
    names = vault_names(project)
    kept = []
    for f in files:
        parts = f.strip("/").split("/")
        if len(parts) >= 2 and parts[0] in names and parts[1] in _VAULT_AREAS:
            continue
        kept.append(f)
    if len(kept) != len(files):
        logger.warning("context: dropped %d vault item(s) from the shared files", len(files) - len(kept))
    return kept
