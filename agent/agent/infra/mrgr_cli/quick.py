"""The quick way for the commands: no library, so `mrgr` starts in a fraction of the time.

It takes a command only when it knows it fully. Everything else (`browser cdp`, which needs an event
loop, help, wrong arguments, no agent on the socket) goes to the full client (main.py), which starts
from scratch: so the way back is open only as long as nothing was sent, never after (a message would
go out twice).
MRGR_FULL_CLIENT=1 turns the quick way off.

A new command needs its line in the usage text (usage.py) and its code (main.py, team.py), nothing here.
Never import a library at the top of a command module, only in the function that needs it: it would
make every command of the module slow again, without an error."""

import os

from . import client


def run(argv: list[str]) -> bool:
    """Run the command. False: nothing was sent or printed, the full client has to run it."""
    base = os.environ.get("MRGR_RPC_URL", "").rstrip("/")
    if os.environ.get("MRGR_FULL_CLIENT") or not base.startswith("unix:"):
        return False
    try:
        from . import arguments, usage
        args = arguments.read(usage.__doc__, argv)
        if args is None or args.get("cdp"):
            return False
        client.set_command(args, argv)
        from .main import dispatch
        from .output import install_marker_escaping
        from .socket_client import SocketClient
        connection = SocketClient(base)
    except Exception:  # an unreadable usage text, broken code, no agent there: must not stop the command
        return False
    client.use_client(connection)
    install_marker_escaping()
    try:
        dispatch(args)
    except Exception:
        if connection.used:
            raise
        client.use_client(None)
        return False
    return True
