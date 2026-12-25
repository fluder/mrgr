"""
Which environment variables a jail gets (shared by every jail engine).

An allowlist: a few base variables from mrgr-agent's own
environment, plus every variable the caller names in ``keep`` (the harness launch env: its API
keys, config vars, HOME). Everything else (MRGR_TOKEN, vault/cluster credentials, Kubernetes
service discovery, supervisord's vars) stays out, including variables added in the future.
"""

import re

# CA trust paths set by the entrypoint when MRGR_EXTRA_CA is used (paths, not secrets)
CA_VARS = ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "PIP_CERT", "NODE_EXTRA_CA_CERTS")

_BASE = {
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LANGUAGE", "TERM", "COLORTERM", "TZ",
    "TMPDIR", "EDITOR", "PAGER",
    # mrgr's own vars that jailed processes need (the `mrgr` CLI, the url opener)
    "MRGR_AGENT_SESSION_ID", "MRGR_RPC_URL", "MRGR_FULL_CLIENT", "MRGR_URL_OPENER_SOCKET", "MRGR_URL_OPENER_TOKEN",
    *CA_VARS,
}
_BASE_PREFIX = re.compile(r"^(LC_[A-Z_]+|XDG_[A-Z_]+)$")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def jail_env(env: dict[str, str], keep=()) -> dict[str, str]:
    keep = set(keep)
    return {
        k: v for k, v in env.items()
        if _NAME.match(k) and (k in keep or k in _BASE or _BASE_PREFIX.match(k))
    }
