"""`mrgr vault …`: the files of the vaults the user marked for agents."""

import sys

from .client import call, rpc
from .output import fail

VAULT = "vault"
MAX_FILE = 256 * 1024  # as in agent.app.vault_cli: a larger file is not even sent


def cmd_vault_list() -> None:
    vaults = rpc(VAULT, call("list"))
    if not vaults:
        print("no vaults in this project")
    for vault in vaults:
        print(f"{vault['name'] or '(no name)'}  {'marked for agents' if vault['marked'] else 'not marked'}")


def cmd_vault_files(vault: str) -> None:
    found = rpc(VAULT, call("files", vault))
    if not found["files"]:
        print("no files in this vault")
    for file in found["files"]:
        print(f"{file['path']}  {file['size']} bytes")
    if found["values"]:
        print("Single values the user has set on the page, they win over vault.yml:")
        for name in found["values"]:
            print(f"  {name}")


def cmd_vault_read(vault: str, file: str) -> None:
    sys.stdout.write(rpc(VAULT, call("read", vault, file)))


def _content(source: str | None) -> str:
    # Read here, with the rights of the caller: mrgr-agent never opens a path it is told.
    try:
        if source:
            with open(source, "rb") as f:
                data = f.read(MAX_FILE + 1)
        else:
            data = sys.stdin.buffer.read(MAX_FILE + 1)
    except OSError as e:
        fail(f"cannot read {source or 'the standard input'}: {e.strerror}")
    if len(data) > MAX_FILE:
        fail(f"not written: more than {MAX_FILE} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        fail("not written: the content is not text (UTF-8)")


def cmd_vault_write(vault: str, file: str, source: str | None) -> None:
    content = _content(source)
    replaced = rpc(VAULT, call("write", vault, file, content))
    print(f"{'replaced' if replaced else 'written'}: {file} ({len(content.encode())} bytes)")


def cmd_vault_set(vault: str, key: str, source: str | None) -> None:
    # Without the line end that echo or an editor adds: it would become a part of the secret.
    value = _content(source).removesuffix("\n").removesuffix("\r")
    lost_comments = rpc(VAULT, call("set", vault, key, value))
    print(f"set: {key} in vault.yml{' (the comments in the file are lost)' if lost_comments else ''}")


def cmd_vault_delete(vault: str, file: str) -> None:
    rpc(VAULT, call("delete", vault, file))
    print(f"deleted: {file}")


def cmd_vault_key(vault: str) -> None:
    key = rpc(VAULT, call("key", vault), timeout=120)
    print("A new key was made in root.pem." if key["created"] else "root.pem has a key already, nothing was changed.")
    print("Add this line for the user root on the server, in /root/.ssh/authorized_keys:")
    print(key["public"])
