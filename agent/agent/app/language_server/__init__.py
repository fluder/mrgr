"""Language server catalog: what LSP servers can be installed and what is (global, per machine).

- `language_server_catalog.py` — LanguageServerCatalog and LanguageServer

LanguageServerInfo lives in agent.shared.types; the installable list and the installs come from the
mason registry (agent.infra.engines.lsp.mason_registry).
"""

from __future__ import annotations

from agent.shared.types.language_server import LanguageServerInfo

from .language_server_catalog import LanguageServer, LanguageServerCatalog

__all__ = [
    "LanguageServer",
    "LanguageServerCatalog",
    "LanguageServerInfo",
    "language_server_catalog",
    "initialize_language_server_catalog",
]

language_server_catalog = LanguageServerCatalog(available={}, installed={})


async def initialize_language_server_catalog() -> None:
    await language_server_catalog._restore()
    # Keep the cached registry fresh without blocking startup (fetches only when stale).
    language_server_catalog.create_task(language_server_catalog._refresh_loop(), name="lsp-registry-refresh")
