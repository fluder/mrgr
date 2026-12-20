import hashlib
import os

from agent.infra.engines.sandbox.local.local import LocalSandboxEngine


def get_local_sandbox_engine(path: str = "") -> LocalSandboxEngine:
    # Absolute paths (e.g. project paths already resolved against ROOT_FOLDER) are kept as-is.
    import agent.settings as settings
    from agent.utils import to_abs
    return LocalSandboxEngine(to_abs(path, settings.ROOT_FOLDER))


def get_local_storage_sandbox_engine(project_path: str, path: str) -> LocalSandboxEngine:
    import agent.settings as settings
    project_hash = hashlib.sha256(project_path.encode()).hexdigest()[:16]
    cwd = os.path.join(settings.LOCAL_STORAGE_FOLDER, project_hash, path)
    return LocalSandboxEngine(cwd)


def get_global_storage_sandbox_engine(path: str) -> LocalSandboxEngine:
    # Not scoped to any project; "_global" can't collide with a project hash.
    import agent.settings as settings
    cwd = os.path.join(settings.LOCAL_STORAGE_FOLDER, "_global", path)
    return LocalSandboxEngine(cwd)
