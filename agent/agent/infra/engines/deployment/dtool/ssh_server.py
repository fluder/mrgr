"""Run by DToolDeploymentEngine in a folder with a rendered _stack and root.pem:
`ssh_server.py <env>` prints the servers of env, `ssh_server.py <env> <server>` becomes ssh to it
(root).

d's own library resolves the address. `d ssh` itself is not used: it keeps ssh's escape character
(local commands and forwards) and a shell of this machine around the connection."""

import os
import sys

_OPTIONS = [
    "-F", "/dev/null", "-i", "root.pem", "-e", "none", "-a", "-x",
    # Like d: any host key is accepted.
    *(arg for option in (
        "BatchMode=yes", "IdentitiesOnly=yes", "IdentityAgent=none", "ClearAllForwardings=yes",
        "PermitLocalCommand=no", "StrictHostKeyChecking=no", "UserKnownHostsFile=/dev/null", "LogLevel=ERROR",
        "ConnectTimeout=10", "ServerAliveInterval=15", "ServerAliveCountMax=4",
    ) for arg in ("-o", option)),
]


def main(env: str, server: str | None = None) -> None:
    try:
        from deploy.stack import Stack
        instances = Stack(env, stack_file="_stack/stack.yml", vault_file="_stack/vault.yml",
                          stack_vars_file="_stack/vars.yml").instances
    except Exception as e:  # its text may quote the vault
        sys.exit(f"cannot read the servers of {env}: {type(e).__name__}")
    if server is None:
        print("\n".join(instances))
        return
    if server not in instances:
        sys.exit(f"no server {server} in {env}")
    target = instances[server]
    os.execvp("ssh", ["ssh", *_OPTIONS, "-tt", "-p", str(target.public_port),
                      "--", f"root@{target.public_ip}"])


if __name__ == "__main__":
    main(*sys.argv[1:])
