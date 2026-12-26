"""`mrgr vault …` on the server: the `vault` chain root (agent.api.handlers.cli). Agents work with the
files of the vaults the user marked for them; of the others they get only the names.

The mark is checked in the same thread as the action, right before it. Neither contents nor keys go into
a log line, a trace or an error text."""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import stat
from typing import TYPE_CHECKING, Any, Callable

import paramiko
import yaml

from agent.shared.exposure import cli_exposed

if TYPE_CHECKING:
    from agent.app.project import Project
    from agent.app.vault import Vault

KEY_FILE = "root.pem"  # the deployment engine logs in with it
VALUES_FILE = "vault.yml"  # the deployment engine reads the values from it
MAX_FILE = 256 * 1024
_KEY_BITS = 3072
_KEYS_FILE = ".vault_keys.json"  # the vault's own store of single values
_PRIVATE_KEY = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY|PuTTY-User-Key-File-")


class VaultCli:
    def __init__(self, project: Project) -> None:
        self._project = project

    @cli_exposed
    async def list(self) -> list[dict]:
        return [{"name": v.name, "marked": v.agents_allowed is True} for v in self._project.vaults.values()]

    @cli_exposed
    async def files(self, vault: str) -> dict:
        """The files, and the names of the single values the user has set on the page."""
        def _files(root: str) -> dict:
            found = []
            for folder, _, names in os.walk(root):
                for name in names:
                    path = os.path.join(folder, name)
                    rel = os.path.relpath(path, root)
                    if rel != _KEYS_FILE and not os.path.islink(path):
                        found.append({"path": rel, "size": os.path.getsize(path)})
            values = os.path.join(root, _KEYS_FILE)
            names = []
            if os.path.exists(values):
                with open(values) as f:
                    names = sorted(json.load(f))
            return {"files": sorted(found, key=lambda f: f["path"]), "values": names}
        return await self._run(vault, _files)

    @cli_exposed
    async def read(self, vault: str, file: str) -> str:
        def _read(root: str) -> str:
            data = _load(_inside(root, file), file)
            if _PRIVATE_KEY.search(data):
                hint = f" (its public line: `mrgr vault key {vault}`)" if _is(KEY_FILE, root, file) else ""
                raise ValueError(f"{file!r} holds a private key and is not shown: the deployment uses it, "
                                 f"nobody needs it on the screen{hint}")
            try:
                return data.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError(f"{file!r} is not a text file (UTF-8), it cannot be shown") from None
        return await self._run(vault, _read, file)

    @cli_exposed
    async def write(self, vault: str, file: str, content: str) -> bool:
        """Whether a file was replaced."""
        def _write(root: str) -> bool:
            data = _encoded(content)
            path = _inside(root, file)
            if _is(VALUES_FILE, root, file):
                try:
                    empty = _values(content) is None
                except ValueError as e:
                    raise ValueError(f"not written: {e}") from None
                if empty:
                    raise ValueError(f"not written: {file!r} would have no values")
            exists = os.path.lexists(path)
            if exists and not stat.S_ISREG(os.lstat(path).st_mode):
                raise ValueError(f"not written: {file!r} is not a file")
            if exists and _is(KEY_FILE, root, file) and _PRIVATE_KEY.search(_load(path, file)):
                raise ValueError(f"not written: {file!r} holds a private key, which is never replaced. "
                                 "Delete the file first if no server needs it any more")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            _store(root, path, data, replace=True)
            return exists
        return await self._run(vault, _write)

    @cli_exposed
    async def set(self, vault: str, key: str, value: str) -> bool:
        """Changes one value of VALUES_FILE, in the same turn as it is read. Whether comments were lost."""
        def _set(root: str) -> bool:
            parts = key.split(".")
            if not all(part.strip() for part in parts):
                raise ValueError(f"not written: {key!r} has an empty part")
            if not value:
                raise ValueError("not written: the value is empty")
            _encoded(value)
            path = _inside(root, VALUES_FILE)
            text, values = "", {}
            if os.path.lexists(path):
                try:
                    text = _load(path, VALUES_FILE).decode("utf-8")
                    values = _values(text) or {}
                except UnicodeDecodeError:
                    raise ValueError(f"not written: {VALUES_FILE!r} is not a text file (UTF-8)") from None
                except ValueError as e:
                    raise ValueError(f"not written, correct the file first: {e}") from None
            changed = yaml.safe_dump(_with_value(values, parts, value), sort_keys=False, allow_unicode=True)
            _store(root, path, _encoded(changed), replace=True)
            return _has_comments(text)
        return await self._run(vault, _set)

    @cli_exposed
    async def delete(self, vault: str, file: str) -> None:
        def _delete(root: str) -> None:
            path = _inside(root, file)
            if os.path.isdir(path):
                raise ValueError(f"{file!r} is a folder, only files can be deleted")
            os.remove(path)
        await self._run(vault, _delete, file)

    @cli_exposed
    async def key(self, vault: str) -> dict:
        """The public line of the vault's key; the key is made when there is none ("created")."""
        def _key(root: str) -> dict:
            path = _inside(root, KEY_FILE)
            if os.path.lexists(path):
                try:
                    key = paramiko.RSAKey.from_private_key(io.StringIO(_load(path, KEY_FILE).decode("utf-8")))
                except Exception:  # its text may quote the file
                    raise ValueError(f"{KEY_FILE!r} exists and is not a readable RSA key without a password. "
                                     "Nothing was changed; delete it first to make a new key") from None
                return {"created": False, "public": f"{key.get_name()} {key.get_base64()}"}
            key, text = paramiko.RSAKey.generate(_KEY_BITS), io.StringIO()
            key.write_private_key(text)
            try:
                _store(root, path, text.getvalue().encode("ascii"), replace=False)
            except FileExistsError:
                raise ValueError(f"{KEY_FILE!r} was added meanwhile, nothing was changed: try again") from None
            return {"created": True, "public": f"{key.get_name()} {key.get_base64()}"}
        return await self._run(vault, _key)

    async def _run(self, name: str, action: Callable[[str], Any], file: str = "") -> Any:
        """action(real folder of the vault) in a thread, one at a time per vault, if agents may use it."""
        vault = marked_vault(self._project, name)

        def _locked() -> Any:
            with vault._files_lock:
                if self._project.vaults.get(vault.id) is not vault:
                    raise ValueError(f"the vault {name!r} does not exist any more")
                _check_marked(vault)
                try:
                    return action(os.path.realpath(vault.get_vault_engine().cwd))
                except FileNotFoundError:
                    raise ValueError(f"no file {file!r} in {name!r} (see `mrgr vault files`)") from None
                except OSError as e:  # its text names folders of this machine
                    raise ValueError(f"the vault {name!r} could not be used: {e.strerror or type(e).__name__}") from None
        return await asyncio.to_thread(_locked)


def marked_vault(project: Project, name: str) -> Vault:
    """The one vault of this name; raises when there is none, more than one, or it is not marked for agents."""
    found = [v for v in project.vaults.values() if v.name == name]
    if not found:
        raise ValueError(f"no vault {name!r} (see `mrgr vault list`)")
    if len(found) > 1:
        raise ValueError(f"{len(found)} vaults are called {name!r}: ask the user to rename one")
    _check_marked(found[0])
    return found[0]


def _check_marked(vault: Vault) -> None:
    if vault.agents_allowed is not True:
        raise PermissionError(f"the vault {vault.name!r} is not marked for agents "
                              "(the user can tick 'Agents may use and manage' in its settings)")


def _inside(root: str, file: str) -> str:
    """The path of file in the vault folder root (a real path). Refuses what leads out of it, links too."""
    if not file or "\0" in file or os.path.isabs(file) or ".." in file.split("/"):
        raise ValueError(f"{file!r} is not a path inside the vault")
    path = os.path.normpath(os.path.join(root, file))
    if path == root or path == os.path.join(root, _KEYS_FILE):
        raise ValueError(f"{file!r} is not a file of the vault")
    if os.path.realpath(path) != path:
        raise ValueError(f"{file!r} leads through a link, which is not allowed in a vault")
    return path


def _is(name: str, root: str, file: str) -> bool:
    return os.path.normpath(os.path.join(root, file)) == os.path.join(root, name)


def _encoded(content: str) -> bytes:
    try:
        data = content.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("not written: the content is not text (UTF-8)") from None
    if len(data) > MAX_FILE:
        raise ValueError(f"not written: {len(data)} bytes, at most {MAX_FILE} are allowed")
    return data


def _values(text: str) -> dict | None:
    """The values in the text of VALUES_FILE, None when it has none. The error says only the place: the
    message of a YAML error quotes the content."""
    try:
        values = yaml.safe_load(text)
    except yaml.reader.ReaderError as e:
        before = text[:e.position].split("\n")
        where = f"line {len(before)}, column {len(before[-1]) + 1}"
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        where = f"line {mark.line + 1}, column {mark.column + 1}" if mark else "place unknown"
    except (ValueError, OverflowError):
        where = "a date or number in it does not exist"
    except Exception:
        where = "place unknown"
    else:
        if values is None or isinstance(values, dict):
            return values
        raise ValueError(f"{VALUES_FILE!r} needs names with values (`name: value`) at the top")
    raise ValueError(f"{VALUES_FILE!r} is not valid YAML: {where}") from None


def _with_value(values: dict, parts: list[str], value: str, above: str = "") -> dict:
    """A copy of values with this one changed. Copied on the way down: YAML may use one mapping in
    several places (`&` and `*`), the others keep their value."""
    name = f"{above}{parts[0]}"
    old = values.get(parts[0])
    if len(parts) == 1:
        if isinstance(old, (dict, list, set)):
            raise ValueError(f"not written: {name!r} holds several values, name one of them")
        return {**values, parts[0]: value}
    if old is not None and not isinstance(old, dict):
        raise ValueError(f"not written: {name!r} is a value or a list, there can be no names below it")
    return {**values, parts[0]: _with_value(old or {}, parts[1:], value, f"{name}.")}


def _has_comments(text: str) -> bool:
    end = 0
    for token in yaml.scan(text):
        if "#" in text[end:token.start_mark.index]:
            return True
        end = token.end_mark.index
    return False


def _load(path: str, file: str) -> bytes:
    if os.path.lexists(path) and not os.path.isfile(path):
        raise ValueError(f"{file!r} is not a file")
    with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        data = f.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError(f"{file!r} is larger than {MAX_FILE} bytes")
    return data


def _store(root: str, path: str, data: bytes, *, replace: bool) -> None:
    """The whole file or nothing, readable by the owner only. Without replace: FileExistsError when it
    exists. Written beside the vault first (one name per vault): a rest left there is in no deployment."""
    rest = os.path.join(os.path.dirname(root), f".{os.path.basename(root)}.new")
    try:
        if os.path.lexists(rest):
            os.remove(rest)
        with open(os.open(rest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if replace:
            os.replace(rest, path)
        else:
            os.link(rest, path)
    finally:
        if os.path.lexists(rest):
            os.remove(rest)
