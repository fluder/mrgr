"""The quick way for simple commands: no library, so `mrgr` starts in a fraction of the time.

It takes a command only when it knows it fully. Everything else (other commands, help, wrong
arguments, no agent on the socket) goes to the full client (main.py), which starts from scratch: so
the way back is open only as long as nothing was sent, never after (a message would go out twice).
MRGR_FULL_CLIENT=1 turns the quick way off.

A new command of a group below needs its line in the usage text (usage.py) and its code in team.py,
nothing here. team.py must not import a library at its top."""

import os

from . import client

# The groups whose code (team.py) needs no library.
_GROUPS = ("now", "msg", "notes", "task", "queue", "submit", "kb", "reminder", "team", "usage", "inbox")


def run(argv: list[str]) -> bool:
    """Run the command. False: nothing was sent or printed, the full client has to run it."""
    base = os.environ.get("MRGR_RPC_URL", "").rstrip("/")
    if os.environ.get("MRGR_FULL_CLIENT") or not base.startswith("unix:") or not argv or argv[0] not in _GROUPS:
        return False
    try:
        from . import arguments, usage
        args = arguments.read(usage.__doc__, argv)
        if args is None:
            return False
        client.set_command(args, argv)
        from .output import install_marker_escaping
        from .socket_client import SocketClient
        from .team import run_command
        connection = SocketClient(base)
    except Exception:  # an unreadable usage text, broken code, no agent there: must not stop the command
        return False
    client.use_client(connection)
    install_marker_escaping()
    try:
        run_command(args)
    except Exception:
        if connection.used:
            raise
        client.use_client(None)
        return False
    return True
