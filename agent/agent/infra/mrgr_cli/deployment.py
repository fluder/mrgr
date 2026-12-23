"""`mrgr deployment ...` — deployment environments of the agent session's project."""

import sys
import time

from .client import DEPLOYMENT, PROCESSES, SESSION_DEPLOYMENT, call, rpc
from .output import col, fail


_FOLLOW_POLL = 0.5
_LOGS_IDLE = 2.0  # `logs` without --follow: stop once output goes quiet (safety net; the engine exits itself)
_DOT_INTERVAL = 15.0  # quiet deploy: one '.' per this many seconds


def _env(name: str) -> tuple[str, dict]:
    envs = rpc(DEPLOYMENT, "envs")
    match = next(((eid, e) for eid, e in envs.items() if e["name"] == name), None)
    if match is None:
        names = ", ".join(sorted(e["name"] for e in envs.values())) or "none configured"
        fail(f"deployment environment {name!r} not found (available: {names})")
    return match


def _service_step(env: dict, service: str) -> str:
    """Chain path to a DeploymentService (services are addressed by list index)."""
    for index, svc in enumerate(env["services"]):
        if svc["name"] == service:
            return str(index)
    reason = f": {env['short_error']}" if env.get("short_error") else ""
    fail(f"service {service!r} not found in environment {env['name']!r}{reason}")


def _service_names(env: dict, services: list[str]) -> list[str]:
    """The given services, else all of env; fails when env's services can't be listed."""
    if not services and not env["services"] and env.get("short_error"):
        fail(f"no services in environment {env['name']!r}: {env['short_error']}")
    return services or [s["name"] for s in env["services"]]


def _follow_process(name: str, *, idle_timeout: float | None = None, time_limit: float | None = None,
                    verbose: bool = True) -> None:
    """Print a DeploymentProcess's output until it finishes (or goes quiet for idle_timeout, or
    time_limit seconds elapse).

    verbose=False: quiet mode — emit one '.' per _DOT_INTERVAL while running; on failure
    (last line starts with 'Error:') print the last 100 output lines instead.
    """
    process = next((p for p in rpc(PROCESSES).values() if p["name"] == name), None)
    if process is None:
        fail(f"process {name!r} did not start")
    printed = 0  # absolute index of the next line to print
    deadline = time.monotonic() + time_limit if time_limit is not None else None
    last_output = time.monotonic()
    last_dot = time.monotonic()
    dots_printed = False
    buffered: list[str] = []
    while True:
        process = rpc(PROCESSES, process["id"])
        base, lines = process["output_base_index"], process["output_lines"]
        start = max(printed, base)
        new_lines = lines[start - base:]
        if verbose:
            for line in new_lines:
                print(line.rstrip("\n"))
        else:
            buffered.extend(new_lines)
        if base + len(lines) > printed:
            printed = base + len(lines)
            last_output = time.monotonic()
        if process["is_finished"]:
            if not verbose:
                if dots_printed:
                    print()
                if process.get("ok") is False:
                    for line in buffered[-100:]:
                        print(line.rstrip("\n"))
                elif buffered:
                    print(buffered[-1].rstrip("\n"))
            return
        if idle_timeout is not None and time.monotonic() - last_output > idle_timeout:
            return
        if deadline is not None and time.monotonic() >= deadline:
            return
        if not verbose:
            now = time.monotonic()
            if now - last_dot >= _DOT_INTERVAL:
                print(".", end="", flush=True)
                last_dot = now
                dots_printed = True
        time.sleep(_FOLLOW_POLL)


def _print_engine_result(result: dict) -> int:
    if result.get("stdout"):
        print(result["stdout"], end="")
    if result.get("stderr"):
        print(result["stderr"], end="", file=sys.stderr)
    return result.get("returncode") or 0


def cmd_deployment_envs() -> None:
    envs = rpc(DEPLOYMENT, "envs")
    if not envs:
        print("no environments")
    for e in envs.values():
        print(e["name"])


def cmd_deployment_status(env_name: str, services: list[str]) -> None:
    _, env = _env(env_name)
    if env.get("short_error"):
        print(f"error: {env['short_error']}", file=sys.stderr)
    rows = [s for s in env["services"] if not services or s["name"] in services]
    if not rows:
        print("no services")
    for svc in rows:
        source = svc.get("source")
        print(f"{col(svc['name'], 32)}  {col(svc.get('status') or '-', 12)}  {_source_label(source) if source else ''}".rstrip())
    if env.get("short_error"):
        sys.exit(1)


def _source_label(source: str) -> str:
    """branch:<name> -> branch <name>; worktree:<sid> -> worktree <sid8> (unreviewed)."""
    kind, _, ref = source.partition(":")
    if kind == "worktree":
        return f"worktree {ref[:8]} (unreviewed)"
    return f"{kind} {ref}".strip()


def cmd_deployment_stream(action: str, env_name: str, services: list[str], *, verbose: bool = True, **kwargs) -> None:
    """deploy / logs: start the service's process (shown in the UI too) and follow its output."""
    env_id, env = _env(env_name)
    for service in _service_names(env, services):
        rpc(DEPLOYMENT, "envs", env_id, "services", _service_step(env, service), call(action, **kwargs))
        name = f"{'Deploy' if action == 'deploy' else 'Logs'}: {service} @ {env_name}"
        print(f"── {name}", file=sys.stderr)
        if action == "logs" and kwargs.get("follow"):  # stream for --for seconds
            _follow_process(name, time_limit=kwargs.get("for_seconds"))
        else:  # deploy, or the last lines of the logs (the process ends by itself)
            _follow_process(
                name,
                idle_timeout=_LOGS_IDLE if action == "logs" else None,
                verbose=True if action == "logs" else verbose,
            )


def cmd_deployment_deploy_worktree(env_name: str, services: list[str], *, verbose: bool = True) -> None:
    """deploy (default): deploy this session's own worktree - a team member's active task's
    folder - and follow the output."""
    env_id, env = _env(env_name)
    names = _service_names(env, services)
    for service in names:
        _service_step(env, service)  # fails early on an unknown service
    target = rpc(SESSION_DEPLOYMENT, call("target"))
    if not target:  # a plain folder project: no task folders, only the branch deploys
        return cmd_deployment_deploy_branch(env_name, services, verbose=verbose)
    print(f"deploying {', '.join(names)} from {target}", file=sys.stderr)
    for service in names:
        result = rpc(SESSION_DEPLOYMENT, call("deploy", env_id, service))
        name = result["process"]
        print(f"── {name}", file=sys.stderr)
        _follow_process(name, verbose=verbose)


def cmd_deployment_deploy_branch(env_name: str, services: list[str], *, verbose: bool = True) -> None:
    """deploy --branch: deploy the project's branch (reviewed work) and follow the output."""
    env_id, env = _env(env_name)
    names = _service_names(env, services)
    for service in names:
        _service_step(env, service)
    print(f"deploying {', '.join(names)} from {rpc(SESSION_DEPLOYMENT, call('target', env_id, branch=True))}",
          file=sys.stderr)
    cmd_deployment_stream("deploy", env_name, names, verbose=verbose)


def cmd_deployment_control(action: str, env_name: str, services: list[str]) -> None:
    """stop / restart: run per service and exit with the first non-zero return code."""
    env_id, env = _env(env_name)
    rc = 0
    for service in services:
        result = rpc(DEPLOYMENT, "envs", env_id, "services", _service_step(env, service), call(action), timeout=None)
        rc = rc or _print_engine_result(result or {})
    sys.exit(rc)
