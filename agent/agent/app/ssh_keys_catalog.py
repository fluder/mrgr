from __future__ import annotations

import asyncio
import logging
import os
import re

from pydantic import Field, PrivateAttr

from common import Observable, ObservableRoot
from agent.app.sandbox import Sandbox
from agent.app.sandbox_session import SandboxSession
from agent.infra.engines.sandbox import get_global_storage_sandbox_engine
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

PRIVATE_KEY_MASK = "*******"
PUBLIC_SUFFIX = ".pub"

# The name is used verbatim as a filename, so restrict it to a safe charset:
# must start alphanumeric, then letters/digits/dot/dash/underscore -- no path
# separators, whitespace, leading dot, or traversal.
_VALID_KEY_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _validate_key_name(name: str) -> None:
    if not _VALID_KEY_NAME.match(name or "") or name.endswith(PUBLIC_SUFFIX):
        raise ValueError(f"invalid ssh key name {name!r}")


class SSHKey(Observable):
    # The key name doubles as its identity and its on-disk filename.
    id: str = Field(default="")
    name: str = Field(default="")
    public_key: str = Field(default="")
    # Only the masked form is serialized to the client; the real key lives in _private_key.
    private_key: str = Field(default="")

    _private_key: str = PrivateAttr(default="")

    def __init__(self, *, name: str, private_key: str = "", public_key: str = ""):
        # private_key is the real key; only its mask is exposed to the client.
        super().__init__(id=name, name=name, public_key=public_key, private_key=PRIVATE_KEY_MASK)
        self._private_key = private_key

    def get_private_key(self) -> str:
        return self._private_key


class SSHKeysCatalog(ObservableRoot):
    keys: dict[str, SSHKey] = Field(default_factory=dict)

    _storage_session: SandboxSession = PrivateAttr()

    def __init__(self, **data):
        super().__init__(**data)
        # Global (not project-scoped) so keys persist across projects and restarts.
        storage = Sandbox(engine=get_global_storage_sandbox_engine("ssh_keys"), kind="storage")
        self._storage_session = storage.create_session("ssh_keys")

    @classmethod
    async def restore(cls) -> "SSHKeysCatalog":
        catalog = cls(keys={})
        await catalog._restore()
        return catalog

    async def get_key_path(self, name: str) -> str:
        """Return the on-disk path of the private key named `name`."""
        if name not in self.keys:
            raise ValueError(f"unknown ssh key {name!r}")
        for e in await self._storage_session.list_dir(""):
            if not e.get("is_dir") and e["path"] == name and e.get("sys_path"):
                return e["sys_path"]
        raise FileNotFoundError(f"on-disk path for ssh key {name!r} not found")

    @ui_exposed
    async def add_key(self, name: str, private_key: str, public_key: str = "") -> SSHKey:
        _validate_key_name(name)
        # ssh refuses keys without a trailing LF ("error in libcrypto"); normalize CRLF too.
        private_key = private_key.replace("\r\n", "\n").rstrip("\n") + "\n"
        key = SSHKey(name=name, private_key=private_key, public_key=public_key)
        # Also a file that could not be read at the start: it is not overwritten.
        stored = await self._stored_names()
        if name in self.keys or name in stored:
            raise ValueError(f"A key named “{name}” already exists. Choose another name.")
        self.keys = {**self.keys, name: key}
        try:
            await self._persist(key)
        except Exception as e:
            logger.warning("Failed to persist ssh key %s", name, exc_info=True)
            await self.remove_key(name)
            raise RuntimeError(f"The key could not be saved: {getattr(e, 'strerror', None) or e}") from None
        return key

    @ui_exposed
    async def remove_key(self, name: str) -> None:
        self.keys = {k: v for k, v in self.keys.items() if k != name}
        for path in (name, name + PUBLIC_SUFFIX):
            try:
                await self._storage_session.remove_file(path)
            except Exception:
                logger.debug("No ssh key file to delete %s", path, exc_info=True)

    async def _stored_names(self) -> set[str]:
        try:
            return {e["path"] for e in await self._storage_session.list_dir("")}
        except FileNotFoundError:  # nothing stored yet
            return set()

    async def _restore(self) -> None:
        try:
            entries = await self._storage_session.list_dir("")
        except Exception:
            # Storage dir doesn't exist yet -- nothing persisted.
            return
        names = {e["path"] for e in entries if not e.get("is_dir")}
        sys_paths = {e["path"]: e.get("sys_path", "") for e in entries if not e.get("is_dir")}
        restored = dict(self.keys)
        for name in names:
            # Private keys are stored under the bare name; .pub holds the public half.
            if name.endswith(PUBLIC_SUFFIX) or name in restored:
                continue
            try:
                private_key = await self._storage_session.read_file(name)
                public_key = ""
                if name + PUBLIC_SUFFIX in names:
                    public_key = await self._storage_session.read_file(name + PUBLIC_SUFFIX)
                restored[name] = SSHKey(name=name, private_key=private_key, public_key=public_key)
                # Heal perms on keys persisted before this was enforced.
                await self._restrict_key_perms(sys_paths.get(name, ""))
            except Exception:
                logger.warning("Failed to restore ssh key %s", name, exc_info=True)
        self.keys = restored

    async def _persist(self, key: SSHKey) -> None:
        # Private half under the bare name, public half under <name>.pub.
        await self._storage_session.write_file(key.name, key.get_private_key())
        await self._storage_session.write_file(key.name + PUBLIC_SUFFIX, key.public_key)
        # ssh refuses private keys that are group/world-readable.
        await self._restrict_key_perms(await self.get_key_path(key.name))

    @staticmethod
    async def _restrict_key_perms(sys_path: str) -> None:
        if sys_path:
            await asyncio.to_thread(os.chmod, sys_path, 0o600)


ssh_keys_catalog = SSHKeysCatalog(keys={})
