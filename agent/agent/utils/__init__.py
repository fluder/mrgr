import asyncio
import functools
import os
import re
import time

from agent.log import repo_lock as logger

# TODO: isnt it only related to acp engine?
def error_text(e: BaseException) -> str:
    """User-facing text for an error, including a JSON-RPC error's `data`.

    ACP agents often send a generic message ("Internal error") and put the real reason in
    `data` (e.g. `{"details": "No API key found..."}`), which `str(e)` drops.
    """
    message = str(e) or type(e).__name__
    data = getattr(e, "data", None)
    if isinstance(data, dict):
        detail = next((data[k] for k in ("details", "detail", "message", "error") if isinstance(data.get(k), str)), None)
        if detail is None and data:
            detail = ", ".join(f"{k}={v}" for k, v in data.items())
    else:
        detail = data if isinstance(data, str) else None
    if not detail or detail.strip() in message:
        return message
    return f"{message}: {detail.strip()}"


_AUTH_REQUIRED_CODE = -32000  # ACP `auth_required`
# For agents that fail auth with a generic error instead of -32000. No bare "token": "too many tokens".
_AUTH_HINTS = re.compile(
    r"\bauth(?:enticat\w*|ori[sz]\w*)?\b|\blog ?in\b|\bsign ?in\b|api[ _-]?key|unauthori[sz]ed|\b40[13]\b"
    r"|credential|not logged|(?:access|auth|bearer|api|oauth)[ _-]?token|invalid token|token (?:is )?(?:expired|invalid|revoked)",
    re.IGNORECASE,
)

# TODO: is it really needed in uitls?
def is_auth_error(e: BaseException) -> bool:
    """Whether an agent error means it needs (re)authentication."""
    if getattr(e, "code", None) == _AUTH_REQUIRED_CODE:
        return True
    return bool(_AUTH_HINTS.search(error_text(e)))


def to_abs(rel_path: str, root_folder: str) -> str:
    return os.path.normpath(os.path.join(root_folder, rel_path))


def safe_abs_path(base: str, path: str) -> str:
    """Resolve ``path`` relative to ``base`` and raise PermissionError if the result escapes ``base``."""
    abs_path = os.path.normpath(os.path.join(base, path))
    if not abs_path.startswith(os.path.normpath(base) + os.sep) and abs_path != os.path.normpath(base):
        raise PermissionError(f"path {path!r} is outside {base!r}")
    return abs_path


def scan_dir_entries(base: str, rel_path: str = "") -> list[dict]:
    """List the immediate children of ``rel_path`` (relative to ``base``) as plain dicts
    shaped like ``ListDirEntrySchema``. Returns [] if the directory doesn't exist."""
    abs_path = safe_abs_path(base, rel_path)
    entries: list[dict] = []
    if not os.path.isdir(abs_path):
        return entries
    with os.scandir(abs_path) as it:
        for entry in it:
            if entry.name in (".jj", ".git"):
                continue  # repository metadata (.git is a file in a worktree or submodule): never user content
            is_dir = entry.is_dir(follow_symlinks=False)
            try:
                mtime = entry.stat(follow_symlinks=False).st_mtime
            except OSError:
                mtime = 0.0
            rel = os.path.join(rel_path, entry.name) if rel_path else entry.name
            entries.append({"path": rel, "sys_path": entry.path, "is_dir": is_dir, "is_empty": False, "modified_at": mtime})
    return entries


class _locked:
    """Descriptor that wraps a to_coroutine or async method to acquire self._lock first.

    For to_coroutine-wrapped methods, exposes .sync pointing to the raw callable so
    internal callers within an already-locked method can bypass the lock.
    """

    def __init__(self, fn):
        self._inner = fn
        functools.update_wrapper(self, fn)

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        inner = self._inner.__get__(obj, objtype)

        qualname = getattr(inner, "__qualname__", str(inner))

        @functools.wraps(inner)
        async def wrapper(*args, **kwargs):
            waited = time.monotonic()
            logger.info("repo-lock: %s waiting for %r._lock", qualname, obj)
            async with obj._lock:
                logger.info("repo-lock: %s acquired %r._lock after %.3fs", qualname, obj, time.monotonic() - waited)
                started = time.monotonic()
                try:
                    return await inner(*args, **kwargs)
                finally:
                    logger.info("repo-lock: %s released %r._lock after %.3fs held", qualname, obj, time.monotonic() - started)

        if hasattr(inner, 'sync'):
            wrapper.sync = inner.sync
        return wrapper


class to_coroutine:
    """Descriptor that wraps a sync method to run via asyncio.to_thread.

    Exposes the original sync callable as `.sync` on the bound method so it can
    be called directly from within another to_coroutine body (same thread, no await).
    """

    def __init__(self, fn):
        self._fn = fn
        functools.update_wrapper(self, fn)

    def __get__(self, obj, objtype=None):
        if obj is None:
            return self
        fn = self._fn
        qualname = getattr(fn, "__qualname__", str(fn))

        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            logger.info("repo-thread: starting %s on %r", qualname, obj)
            started = time.monotonic()
            try:
                return await asyncio.to_thread(fn, obj, *args, **kwargs)
            finally:
                logger.info("repo-thread: %s on %r finished after %.3fs", qualname, obj, time.monotonic() - started)

        wrapper.sync = functools.partial(fn, obj)
        return wrapper
