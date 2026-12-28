"""`mrgr` CLI handlers.

CLI calls are `rpc_call` chains rooted at the project that owns the calling
agent session, e.g. `project.deployment.terminal_sessions.<id>.send_keys("ls\\n")`,
or at that project's container, e.g. `container.workspace`, or at `worktree`, the calling
session's own worktree (a team doer's: its task's), e.g. `worktree.status()`,
or at `session_deployment`, the deploys of the calling session's own worktree.
The container is opened on first use and closed with the connection."""

from __future__ import annotations

from typing import Any

from pydantic_core import to_jsonable_python

from api_interface.schemas.rpc import RpcCallSchema
from common.router import Router
from common.tracing import traced, tracing_enabled, untraced

from agent.api.handlers.rpc import _UUID, _resolve_chain
from agent.app.deployment.deploy_caller import _caller_session_id
from agent.app.deployment.session_deployment import SessionDeployment
from agent.app.project import Project
from agent.app.project_catalog import catalog
from agent.infra.transport.cli_server import CliConnection
from agent.shared.exposure import CLI

router = Router()

# What an agent may call is what carries @cli_exposed (agent.shared.exposure): never deployment env
# configuration (an agent able to change it could enable worktree deploys for itself or point an
# env at files in its own worktree, and deploys run outside the jail), team configuration or the
# user's side of the team.


def _project_of(agent_session_id: str) -> Project:
    for project in catalog.projects.values():
        if any(s.id == agent_session_id for s in project.agent_sessions):
            return project
    raise ValueError(f"agent session {agent_session_id!r} is not open in any project")


async def _root(conn: CliConnection, name: str) -> Any:
    project = _project_of(conn.agent_session_id)

    async def container():
        if conn.container is None:
            conn.container = await project.get_container()
        return conn.container

    if name == "project":
        return project
    if name == "container":
        return await container()
    if name == "worktree":
        # The caller's own worktree (a doer's: its task's), never one named by the CLI.
        return await project.session_worktree(conn.agent_session_id, await container())
    if name == "workspace":
        # Bound to the caller's project; only `diff` is reachable (see _handle_cli_rpc_call).
        from agent.app.team.cli_facade import WorkspaceCli
        return WorkspaceCli(project)
    if name == "team":
        # Bound to the caller: a member acts only as itself (see agent.app.team.cli_facade).
        # A session that isn't a member may only read its own project's tasks (TaskReader).
        from agent.app.team.cli_facade import TaskReader, TeamCli
        team = project.team
        if team is None or team.member_of_session(conn.agent_session_id) is None:
            return TaskReader(project)
        return TeamCli(project, conn.agent_session_id)
    if name == "session_deployment":
        # Bound to the caller here, never to a path sent by the CLI.
        return SessionDeployment(project, conn.agent_session_id, container)
    if name == "android":
        # Bound to the caller: an agent drives only its own emulator.
        from agent.app.android.cli_facade import AndroidCli
        return AndroidCli(project, conn.agent_session_id)
    if name == "vault":
        from agent.app.vault_cli import VaultCli
        return VaultCli(project)
    raise ValueError(f"unknown chain root {name!r}; expected 'project', 'container', 'worktree', 'team', 'android', 'vault' or 'session_deployment'")


async def _auto_attach_browser(conn: CliConnection, root: Any, chain) -> None:
    """Any `mrgr browser … <id>` from a session attaches that browser's localhost to it.

    The session comes from the connection (its own socket), not from the request.
    """
    names = [step.method for step in chain[:4]]
    if names[:3] != ["project", "deployment", "browser_sessions"] or len(chain) < 5:
        return
    if chain[4].method in ("attach_session", "attach_jail"):
        # An agent may only attach a browser to itself (that's what auto-attach does).
        raise PermissionError("attaching a browser to another session is only possible from the UI")
    try:
        browser = await _resolve_chain(root, chain[1:4], channel=CLI)
    except Exception:
        return
    if chain[4].method == "detach":
        if getattr(browser, "attached_session_id", None) not in (None, conn.agent_session_id):
            raise PermissionError("this browser is attached to another session")
        return
    attach = getattr(browser, "attach_session", None)
    if attach is None:
        return
    previous = await attach(conn.agent_session_id)
    if previous and previous != conn.agent_session_id:
        await _notify_displaced(previous, browser, conn.agent_session_id)


async def _notify_displaced(session_id: str, browser: Any, by_session: str) -> None:
    try:
        project = _project_of(session_id)
    except ValueError:
        return
    for s in project.agent_sessions:
        if s.id == session_id and hasattr(s, "_push_notice"):
            name = getattr(browser, "name", None) or getattr(browser, "id", "")
            await s._push_notice(f"**Browser taken over:** `{name}` is now attached to session "
                                 f"`{by_session[:8]}`; its `localhost` no longer points at this session.")


def _chain_name(req: RpcCallSchema, conn: CliConnection) -> str:
    """'rpc worktree.status', ids as N (like the frontend's rpc spans); a child of
    the command's 'mrgr <command>' span (cli_server). Arguments are never recorded: they carry message text."""
    return "rpc " + ".".join("N" if s.method.isdigit() or _UUID.fullmatch(s.method) else s.method for s in req.chain)


# Reads of the deploy / log processes: `mrgr deployment … deploy|logs` follows one every 0.5 s.
_PROCESS_READ = ["project", "deployment", "processes", "processes"]


def _is_poll(req: RpcCallSchema) -> bool:
    """A plain read of the processes list or of one process (navigation only, no call)."""
    return (len(req.chain) <= len(_PROCESS_READ) + 1 and [s.method for s in req.chain[:4]] == _PROCESS_READ
            and not any(s.args or s.kwargs for s in req.chain))


@router.register("rpc_call")
async def handle_cli_rpc_call(req: RpcCallSchema, conn: CliConnection) -> Any:
    """Polls run without a span each: counted on the command's span (cli.polls), so a follow of a long
    deploy is not hundreds of spans."""
    if tracing_enabled() and _is_poll(req):
        conn.polls += 1
        return await _untraced_cli_rpc_call(req, conn)
    return await _traced_cli_rpc_call(req, conn)


@untraced(strict=True)
async def _untraced_cli_rpc_call(req: RpcCallSchema, conn: CliConnection) -> Any:
    return await _handle_cli_rpc_call(req, conn)


def _diff_refusal(command: str, stat: str) -> str:
    return (f"`mrgr {command}` without `--stat` is refused for a talker: use `mrgr {stat} --stat` for the file "
            f"list with line counts, or `mrgr queue add <task> \"<question>\"` to ask the doer for the code.")


async def _handle_cli_rpc_call(req: RpcCallSchema, conn: CliConnection) -> Any:
    if not req.chain:
        raise ValueError("empty chain")
    head, *rest = req.chain
    if head.args or head.kwargs:
        raise ValueError(f"chain root {head.method!r} takes no arguments")
    if head.method == "project" and not rest:
        # The whole project as JSON would hold its team and the addresses of linked projects.
        raise PermissionError("name what you need of the project")
    if head.method == "project" and rest[0].method == "team":
        # Team members act only through the `team` root, bound to themselves.
        raise PermissionError("use the `team` root: `mrgr team|msg|notes|task …`")
    if head.method == "project" and rest[0].method == "vaults":
        # The names of the values in it, also of a vault not marked for agents.
        raise PermissionError("use the `vault` root: `mrgr vault …`")
    if head.method == "workspace" and (len(rest) != 1 or rest[0].method != "diff"):
        raise PermissionError("`mrgr workspace` only has `diff` (read-only): list and print the user's uncommitted edits")
    from agent.app.team.cli_facade import TALKER, refuse, session_side
    from agent.shared.refusal import refusal
    side = session_side(_project_of(conn.agent_session_id), conn.agent_session_id)
    if side == TALKER:
        step = rest[0] if rest else None
        action = (step.args[0] if step and step.args else step.kwargs.get("action")) if step else None
        task_diff = head.method == "team" and step is not None and step.method == "task" and action == "diff"
        ws_diff = head.method == "workspace" and step is not None and step.method == "diff"
        if (task_diff or ws_diff) and not (step.kwargs.get("stat") or False):
            return refusal(_diff_refusal("task diff", "task diff <task>") if task_diff
                           else _diff_refusal("workspace diff", "workspace diff"))
        if head.method not in ("team", "workspace"):
            # Terminal, browser, deployment and the worktree are a doer's; a talker has
            # only the `team` root (messages, tasks, queue, KB, notes, reminders) and `workspace diff`.
            return refusal(str(refuse(TALKER, {"container": "mrgr worktree", "worktree": "mrgr worktree",
                                               "session_deployment": "mrgr deployment", "vault": "mrgr vault"}.get(
                head.method, "mrgr terminal / browser / deployment"))))
    _caller_session_id.set(conn.agent_session_id)
    root = await _root(conn, head.method)
    await _auto_attach_browser(conn, root, req.chain)
    result = await _resolve_chain(root, rest, channel=CLI)
    # build_frames uses plain json.dumps, which can't serialize entities nested in dicts/lists.
    return to_jsonable_python(result, fallback=str)


_traced_cli_rpc_call = traced(_handle_cli_rpc_call, name=_chain_name, args=False,
                              attrs=lambda req, conn: {"rpc.chain": ".".join(s.method for s in req.chain)})
