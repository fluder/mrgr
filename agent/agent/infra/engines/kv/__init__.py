from __future__ import annotations

import os

from agent.infra.engines.sandbox.local.local import LocalSandboxEngine

from .base import KVStorageEngine
from .file import FileKVStorageEngine

_FILE_ENGINES: dict[str, FileKVStorageEngine] = {}


def get_file_kv_storage_engine(root: str) -> FileKVStorageEngine:
    """The file engine of a local storage folder: one per folder in the process, so everyone
    using that folder shares its locks and cache."""
    root = os.path.realpath(root)
    engine = _FILE_ENGINES.get(root)
    if engine is None:
        engine = _FILE_ENGINES[root] = FileKVStorageEngine(LocalSandboxEngine(root))
    return engine


__all__ = ["KVStorageEngine", "FileKVStorageEngine", "get_file_kv_storage_engine"]
