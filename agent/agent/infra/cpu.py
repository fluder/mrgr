"""The processor this agent runs on."""

import platform


def is_arm64() -> bool:
    """Linux names it ``aarch64``, macOS ``arm64``."""
    return platform.machine().lower() in ("aarch64", "arm64")
