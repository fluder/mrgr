"""
Run a command in a jail on this process's own stdio (``python -I -m agent.infra.jail.run``).

For callers that need a plain command line rather than the async API, such as the harness
login terminal and the agent jail inspection shell, whose stdio is a pty. Build the command with
``command(spec)`` / ``enter_command(jail_id, label)``; the format is private to this module.

The spec goes as ``JailSpec.to_json()``: env variable names only, their values come from this
process's environment (the caller passes it to the terminal). The exit code is passed through.
SIGTERM/SIGHUP/SIGINT are forwarded; when this process dies, the jail dies with it.

    python -I -m agent.infra.jail.run --spec JSON
    python -I -m agent.infra.jail.run --enter JAIL_ID [--name LABEL]   # shell for a running jail
"""

import argparse
import asyncio
import os
import shutil
import signal
import sys

from agent.infra.engines import jail as jail_engines
from agent.shared.interfaces.jail_engine import JailSpec

_MODULE = "agent.infra.jail.run"


def command(spec: JailSpec) -> list[str]:
    """argv that runs ``spec`` in a jail on its own stdio (give it ``spec.env``'s values in its env)."""
    # -I: the cwd may be a project; nothing there must be importable.
    return [sys.executable, "-I", "-m", _MODULE, "--spec", spec.to_json()]


def enter_command(jail_id: str, label: str) -> list[str]:
    """argv for an interactive shell inside the running jail ``jail_id``."""
    return [sys.executable, "-I", "-m", _MODULE, "--enter", jail_id, "--name", label]


async def _main(ns: argparse.Namespace) -> int:
    if ns.enter:
        proc = await jail_engines.enter(ns.enter, (0, 1, 2), ns.name)
        return await _wait(proc)
    spec = JailSpec.from_json(ns.spec, os.environ)
    engine = await jail_engines.get_engine()
    argv = list(spec.argv)
    exe = argv[0] if os.path.isabs(argv[0]) else shutil.which(argv[0], path=spec.env.get("PATH"))
    if not exe:
        print(f"jail: {argv[0]}: command not found", file=sys.stderr)
        return 127
    spec.argv = [exe, *argv[1:]]
    proc = await engine.run_with_fds(spec, (0, 1, 2))
    return await _wait(proc)


async def _wait(proc) -> int:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        loop.add_signal_handler(sig, proc.send_signal, sig)
    code = await proc.wait()
    proc.close()
    return code if 0 <= code < 256 else 128 + (-code if code < 0 else 1)


def main() -> None:
    p = argparse.ArgumentParser(prog=_MODULE)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--spec", help="JailSpec.to_json()")
    mode.add_argument("--enter", metavar="JAIL_ID")
    p.add_argument("--name", default="term", help="--enter: the shell's label")
    ns = p.parse_args()
    try:
        sys.exit(asyncio.run(_main(ns)))
    except (jail_engines.JailError, ValueError) as e:
        print(f"jail: {e}", file=sys.stderr)
        sys.exit(126)


if __name__ == "__main__":
    main()
