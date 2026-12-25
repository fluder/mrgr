"""`mrgr deployment ...` — deployment environments of the agent session's project."""

import sys
import time
from datetime import datetime, timezone

from .client import DEPLOYMENT, PROCESSES, SESSION_DEPLOYMENT, CallError, call, rpc, rpc_raw
from .output import col, fail


_FOLLOW_POLL = 0.5
_LOGS_IDLE = 2.0  # `logs` without --follow: stop once output goes quiet (safety net; the engine exits itself)
_REFRESH_WAIT = 20.0  # for a new status check; below the 30 s limit of a call
_DOT_INTERVAL = 15.0  # quiet deploy: one '.' per this many seconds


def _env(name: str) -> tuple[str, dict]:
    envs = rpc(DEPLOYMENT, "envs")
    match = next(((eid, e) for eid, e in envs.items() if e["name"] == name), None)
    if match is None:
        names = ", ".join(sorted(e["name"] for e in envs.values())) or "none configured"
        fail(f"deployment environment {name!r} not found (available: {names})")
    return match


def _fresh_env(name: str) -> tuple[str, dict]:
    """The environment after a new status check; the state before when that gives no answer in time."""
    env_id, _ = _env(name)
    rpc(DEPLOYMENT, "envs", env_id, call("refresh_services", wait=_REFRESH_WAIT))
    _, env = _env(name)
    state = "no state yet"
    if env["services_at"]:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(env["services_at"])
        state = f"state from {age.total_seconds():.0f} s ago"
    print(state + (", the check is still running" if env["is_refreshing"] else ""), file=sys.stderr)
    return env_id, env


def _env_with(name: str, services: list[str]) -> tuple[str, dict]:
    """The environment, checked anew when it does not list all the services (yet)."""
    env_id, env = _env(name)
    known = {s["name"] for s in env["services"]}
    return (env_id, env) if known and known.issuperset(services) else _fresh_env(name)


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
                    verbose: bool = True) -> bool:
    """Print a DeploymentProcess's output until it finishes (or goes quiet for idle_timeout, or
    time_limit seconds elapse). Returns False when the process failed or was stopped.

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
        try:
            process = rpc_raw(PROCESSES, process["id"])
        except CallError as exc:
            # The only ValueError here: the process is gone, a new one of the same name replaced it.
            fail(f"{name}: cancelled by a newer one" if exc.code == "ValueError" else str(exc))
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
            return bool(process.get("ok"))
        if idle_timeout is not None and time.monotonic() - last_output > idle_timeout:
            return True
        if deadline is not None and time.monotonic() >= deadline:
            return True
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
    _, env = _fresh_env(env_name)
    if env.get("short_error"):
        print(f"error: {env['short_error']}", file=sys.stderr)
    rows = [s for s in env["services"] if not services or s["name"] in services]
    if not rows:
        print("no services")
    for svc in rows:
        build = _build_label(svc.get("source"), svc.get("failed_source"), svc.get("unfinished_source"))
        print(f"{col(svc['name'], 32)}  {col(svc.get('status') or '-', 12)}  {build}".rstrip())
    if env.get("short_error") or env["is_refreshing"]:
        sys.exit(1)


def _build_label(source: str | None, failed: str | None, unfinished: str | None) -> str:
    """The last good deploy, a worktree marked (unreviewed), then later deploys: one the agent
    restarted during, one that failed."""
    parts = []
    if source:
        parts.append(_source_label(source) + (" (unreviewed)" if source.startswith("worktree:") else ""))
    if unfinished:
        parts.append(f"({'earlier' if failed else 'last'} deploy: {_source_label(unfinished)}, result unknown)")
    if failed:
        parts.append(f"(last deploy failed: {_source_label(failed)})")
    return " ".join(parts)


def _source_label(source: str) -> str:
    """branch:<name> -> branch <name>; worktree:<sid> -> worktree <sid8>."""
    kind, _, ref = source.partition(":")
    return f"{kind} {ref[:8] if kind == 'worktree' else ref}".strip()


def cmd_deployment_stream(action: str, env_name: str, services: list[str], *, verbose: bool = True, **kwargs) -> None:
    """deploy / logs: start the service's process (shown in the UI too) and follow its output.
    Every service is deployed; exits non-zero when one of the deploys did not end well."""
    env_id, env = _env_with(env_name, services)
    failed = []
    for service in _service_names(env, services):
        rpc(DEPLOYMENT, "envs", env_id, "services", _service_step(env, service), call(action, **kwargs))
        name = f"{'Deploy' if action == 'deploy' else 'Logs'}: {service} @ {env_name}"
        print(f"── {name}", file=sys.stderr)
        if action == "logs" and kwargs.get("follow"):  # stream for --for seconds
            _follow_process(name, time_limit=kwargs.get("for_seconds"))
        elif action == "logs":  # the last lines (the process ends by itself)
            _follow_process(name, idle_timeout=_LOGS_IDLE)
        elif not _follow_process(name, verbose=verbose):
            failed.append(service)
    _exit_if_failed(failed)


def _exit_if_failed(services: list[str]) -> None:
    if services:
        fail(f"deploy failed or was stopped: {', '.join(services)}")


def cmd_deployment_deploy_worktree(env_name: str, services: list[str], *, verbose: bool = True) -> None:
    """deploy (default): deploy this session's own worktree - a team member's active task's
    folder - and follow the output. Every service is deployed; exits non-zero when one of the
    deploys did not end well."""
    env_id, env = _env_with(env_name, services)
    names = _service_names(env, services)
    for service in names:
        _service_step(env, service)  # fails early on an unknown service
    target = rpc(SESSION_DEPLOYMENT, call("target"))
    if not target:  # a plain folder project: no task folders, only the branch deploys
        return cmd_deployment_deploy_branch(env_name, services, verbose=verbose)
    print(f"deploying {', '.join(names)} from {target}", file=sys.stderr)
    failed = []
    for service in names:
        result = rpc(SESSION_DEPLOYMENT, call("deploy", env_id, service))
        name = result["process"]
        print(f"── {name}", file=sys.stderr)
        if not _follow_process(name, verbose=verbose):
            failed.append(service)
    _exit_if_failed(failed)


def cmd_deployment_deploy_branch(env_name: str, services: list[str], *, verbose: bool = True) -> None:
    """deploy --branch: deploy the project's branch (reviewed work) and follow the output."""
    env_id, env = _env_with(env_name, services)
    names = _service_names(env, services)
    for service in names:
        _service_step(env, service)
    print(f"deploying {', '.join(names)} from {rpc(SESSION_DEPLOYMENT, call('target', env_id, branch=True))}",
          file=sys.stderr)
    cmd_deployment_stream("deploy", env_name, names, verbose=verbose)


def cmd_deployment_control(action: str, env_name: str, services: list[str]) -> None:
    """stop / restart: run per service and exit with the first non-zero return code."""
    env_id, env = _env_with(env_name, services)
    rc = 0
    for service in services:
        result = rpc(DEPLOYMENT, "envs", env_id, "services", _service_step(env, service), call(action), timeout=None)
        rc = rc or _print_engine_result(result or {})
    sys.exit(rc)
