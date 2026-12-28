"""Connection to mrgr-agent's CLI endpoint: ObservableRPC over WebSocket,
the same protocol as the frontend↔agent link (see agent/infra/transport/cli_server.py).

Calls are `rpc_call` chains rooted at the agent session's `project` or `container`
(see agent/api/handlers/cli.py), e.g. `rpc(TERMINALS, terminal_id, call("send_keys", "ls\\n"))`.

The connection itself is one of two: SocketClient (socket_client.py, standard library only, set by
quick.py) or WsClient (ws_client.py, the full client). Importing this module
stays cheap: ws_client and its libraries load with the first call that needs them."""

import atexit
import os
import sys

from .output import fail, print_added, refuse_if

# Chain roots: `project` (the owning Project) or `container` (its opened container); see agent/api/handlers/cli.py.
DEPLOYMENT = "project.deployment"
TERMINALS = "project.deployment.terminal_sessions"
BROWSERS = "project.deployment.browser_sessions"
PROCESSES = "project.deployment.processes.processes"
WORKSPACE = "container.workspace"
SESSION_DEPLOYMENT = "session_deployment"  # deploys of this session's own worktree

# The docopt command words of this invocation ("task show"), sent in the connect query: mrgr-agent names
# the command's trace after them. Never raw argv: arguments carry message text, paths, ids.
_command = ""
# Wall clock (ns) when this process started (scripts/mrgr sets it): sent at connect, so mrgr-agent starts the
# command's trace then and shows the start-up time. 0: not sent (the agent then starts the trace at connect).
started_ns = 0


def set_command(args: dict, argv: list[str]) -> None:
    """Keep the argv tokens that are docopt commands of this invocation (keys without <> or --, set
    True), each once: only words of the usage text, never argument values."""
    words: list[str] = []
    for token in argv:
        if (token not in words and not token.startswith(("-", "<")) and args.get(token) is True):
            words.append(token)
    global _command
    _command = " ".join(words)


class CallError(RuntimeError):
    """An error reported by mrgr-agent, or a lost connection."""

    def __init__(self, code: str, message: str, fields: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.fields = fields or {}


def connect_query(session_id: str | None) -> str:
    """The query of the connect request (empty values left out)."""
    from urllib.parse import quote
    return "&".join(f"{k}={quote(v)}" for k, v in (("session_id", session_id), ("command", _command),
                                                   ("started_ns", str(started_ns or ""))) if v)


def connect_failed(base: str, exc: Exception):
    print(f"error: cannot connect to mrgr-agent at {base}: {exc}", file=sys.stderr)
    print("       is mrgr-agent running? check MRGR_RPC_URL env var", file=sys.stderr)
    sys.exit(1)


def agent_session_id() -> str:
    sid = os.environ.get("MRGR_AGENT_SESSION_ID")
    if sid:
        return sid
    import uuid
    cwd_name = os.path.basename(os.getcwd())
    try:
        uuid.UUID(cwd_name)
    except ValueError:
        print("error: MRGR_AGENT_SESSION_ID not set — run mrgr from inside an mrgr agent session", file=sys.stderr)
        sys.exit(1)
    return cwd_name


def call(name: str, *args, **kwargs) -> dict:
    """A method-call step of a chain."""
    return {"method": name, "args": list(args), "kwargs": kwargs}


def _chain(steps) -> list[dict]:
    chain: list[dict] = []
    for step in steps:
        if isinstance(step, dict):
            chain.append(step)
        else:
            chain.extend({"method": part} for part in str(step).split("."))
    return chain


_client = None  # the connection of this invocation: a SocketClient or WsClient


def use_client(client) -> None:
    global _client
    _client = client


def _get_client():
    if _client is None:
        from .ws_client import WsClient
        use_client(WsClient())
    return _client


@atexit.register
def _close() -> None:
    if _client is not None:
        _client.close()


def rpc_raw(*steps, timeout: float | None = 30.0):
    """Resolve a chain on this agent session's Session, like a frontend rpc_call.

    Steps are dotted attribute paths / list item ids (str) or `call(...)` steps.
    Raises CallError (code + fields) for errors reported by mrgr-agent."""
    result = _get_client().request(_chain(steps), timeout)
    refuse_if(result)
    return result


def run_async(main) -> object:
    """Run ``main(rpc_async, closed)`` on the CLI's event loop, for commands that serve connections
    (`mrgr browser cdp`): ``await rpc_async(*steps)`` is rpc_raw without blocking the loop, ``closed``
    a future done when mrgr-agent closes the connection."""
    client = _get_client()

    async def _run():
        if not client.connected:
            await client.connect()

        async def rpc_async(*steps, timeout: float | None = 30.0):
            return await client.request_async(_chain(steps), timeout)

        return await main(rpc_async, client.reader)
    return client.loop.run_until_complete(_run())


def rpc(*steps, timeout: float | None = 30.0):
    """Like _call_raw, but prints the error and exits."""
    try:
        return rpc_raw(*steps, timeout=timeout)
    except CallError as exc:
        fail(str(exc))


def _preview_messages() -> None:
    """Team members: messages that arrived during the turn, after any command that reached
    mrgr-agent (see ProjectTeam.preview). Silent for sessions that aren't members."""
    if _client is None or not _client.connected:
        return
    try:
        text = _client.request(_chain([TEAM, call("preview")]), 2.0)  # never holds a command up
    except Exception:
        return
    if text:
        print_added(text)


TEAM = "team"
atexit.register(_preview_messages)  # runs before _close (atexit is last-in, first-out)
