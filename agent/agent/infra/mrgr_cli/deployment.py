"""`mrgr deployment ...` — deployment environments of the agent session's project."""

import sys
import time
from datetime import datetime, timezone

from .client import DEPLOYMENT, PROCESSES, SESSION_DEPLOYMENT, CallError, call, rpc, rpc_raw
from .output import col, fail


_FOLLOW_POLL = 0.5
_LOGS_IDLE = 2.0  # `logs` without --follow: stop once output goes quiet (safety net; the engine exits itself)
_LOGS_FIRST_LINE = 30.0  # `logs` without --follow: the engine syncs and reads the log before its first line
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


def _call_failed(exc: CallError, who: str, env_name: str | None) -> None:
    """A deploy RPC got no answer: the process on the server may still run."""
    if env_name:
        fail(f"{who}: {exc}; result unknown, the deploy may still be running: mrgr deployment {env_name} status")
    fail(f"{who}: {exc}")


def _follow_process(name: str, *, process_id: str | None = None, service: str = "", env_name: str | None = None,
                    idle_timeout: float | None = None, first_line_timeout: float | None = None,
                    time_limit: float | None = None, verbose: bool = True) -> str | None:
    """Print the output of a DeploymentProcess (by process_id, else by name) until it finishes (or waits
    first_line_timeout for a first line, goes quiet for idle_timeout after output, or time_limit seconds
    elapse). Returns None on success or when the wait ends, 'stopped' when it was stopped, else the failure cause.

    verbose=False: quiet mode — emit one '.' per _DOT_INTERVAL while running; on failure
    (last line starts with 'Error:') print the last 100 output lines instead.
    """
    who = service or name
    try:
        processes = rpc_raw(PROCESSES)
    except CallError as exc:
        _call_failed(exc, who, env_name)
    process = next((p for p in processes.values() if (p["id"] == process_id if process_id else p["name"] == name)), None)
    if process is None:
        fail(f"process {name!r} did not start")
    printed = 0  # absolute index of the next line to print
    started = time.monotonic()
    deadline = started + time_limit if time_limit is not None else None
    last_output = started
    last_dot = started
    dots_printed = False
    buffered: list[str] = []
    while True:
        try:
            process = rpc_raw(PROCESSES, process["id"])
        except CallError as exc:
            # The only ValueError here: the process is gone, a new one of the same name replaced it.
            if exc.code == "ValueError":
                fail(f"{who}: cancelled by a newer one")
            _call_failed(exc, who, env_name)
        base, lines = process["output_base_index"], process["output_lines"]
        if base > printed:
            marker = f"... {base - printed} lines left out ..."
            if verbose:
                print(marker)
            else:
                buffered.append(marker)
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
            if printed == 0 and first_line_timeout is not None:
                print("no log output")
            if process.get("ok") is not False:
                return None
            last = lines[-1] if lines else ""
            if last.startswith("Error: "):
                return " ".join(last[len("Error: "):].splitlines()) or "unknown error"
            return "stopped"
        if printed == 0 and first_line_timeout is not None:
            if time.monotonic() - started > first_line_timeout:
                print(f"no log output after {first_line_timeout:g}s (the log is empty or takes too long)")
                return None
        elif idle_timeout is not None and time.monotonic() - last_output > idle_timeout:
            return None
        if deadline is not None and time.monotonic() >= deadline:
            return None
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
        sys.stdout.flush()  # with 2>&1 into a file the error stays last
        print(result["stderr"], end="", file=sys.stderr)
    return result.get("returncode") or 0


def cmd_deployment_envs() -> None:
    envs = rpc(DEPLOYMENT, "envs")
    if not envs:
        print("no environments")
    for e in envs.values():
        print(e["name"])


def cmd_deployment_add(name: str, vault: str, instance: str, engine: str) -> None:
    added = rpc(SESSION_DEPLOYMENT, call("add_env", name, vault, instance, engine))
    name, instance = added["name"], added["instance"]
    print(f"added: {name} (instance {instance}, vault {vault}, agents manage it, deploys only from the branch)")
    if added["files"]["root.pem"]:
        print("root.pem: is in the vault")
    else:
        print(f"root.pem: missing, `mrgr vault key {vault}` makes the key")
    print(f"vault.yml: {'is in the vault' if added['files']['vault.yml'] else 'missing in the vault'}")
    branch = f"_stack of the branch {added['branch']}".rstrip()
    if added["in_stack"]:
        print(f"{branch}: names {instance}")
    elif added["in_stack"] is None:
        print(f"{branch}: cannot be read, the project files are not available yet")
    else:
        print(f"{branch}: does not name {instance}. Add it to _stack/instances.yml and hand it in; "
              "the user has to land it before the server can be set up")


def cmd_deployment_remove(name: str) -> None:
    env_id, _ = _env(name)
    rpc(SESSION_DEPLOYMENT, call("remove_env", env_id))
    print(f"removed: {name}. Its services on the server go on running, the vault and its key stay")


def cmd_deployment_status(env_name: str, services: list[str]) -> None:
    _, env = _fresh_env(env_name)
    rows = [s for s in env["services"] if not services or s["name"] in services]
    if not rows:
        print("no services")
    for svc in rows:
        build = _build_label(svc.get("source"), svc.get("failed_source"), svc.get("unfinished_source"))
        print(f"{col(svc['name'], 32)}  {col(svc.get('status') or '-', 12)}  {build}".rstrip())
    if env.get("short_error"):
        fail(env["short_error"])
    if env["is_refreshing"]:
        fail("the status check did not finish")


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
    failed, stopped = [], []
    for service in _service_names(env, services):
        try:
            process_id = rpc_raw(DEPLOYMENT, "envs", env_id, "services", _service_step(env, service), call(action, **kwargs))
        except CallError as exc:
            if action == "deploy" and exc.code in ("TimeoutError", "RpcError"):
                _call_failed(exc, service, env_name)
            fail(str(exc))
        name = f"{'Deploy' if action == 'deploy' else 'Logs'}: {service} @ {env_name}"
        print(f"── {name}", file=sys.stderr)
        if action == "logs" and kwargs.get("follow"):  # stream for --for seconds
            outcome = _follow_process(name, process_id=process_id, service=service, time_limit=kwargs.get("for_seconds"))
        elif action == "logs":  # the last lines (the process ends by itself)
            outcome = _follow_process(name, process_id=process_id, service=service, idle_timeout=_LOGS_IDLE,
                                      first_line_timeout=_LOGS_FIRST_LINE)
        else:
            outcome = _follow_process(name, service=service, env_name=env_name, verbose=verbose)
        if outcome == "stopped":
            stopped.append(service)
        elif outcome:
            failed.append(f"{service}: {outcome}")
    if action == "logs":
        if failed:
            fail(f"logs failed: {', '.join(failed)}")
        if stopped:
            fail(f"logs stopped: {', '.join(stopped)}")
        return
    _exit_if_failed(failed, stopped)


def _exit_if_failed(failed: list[str], stopped: list[str] | None = None) -> None:
    stopped = stopped or []
    if failed and stopped:
        fail(f"deploy failed: {', '.join(failed)}; deploy stopped: {', '.join(stopped)}")
    if failed:
        fail(f"deploy failed: {', '.join(failed)}")
    if stopped:
        fail(f"deploy stopped: {', '.join(stopped)}")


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
    failed, stopped = [], []
    for service in names:
        try:
            result = rpc_raw(SESSION_DEPLOYMENT, call("deploy", env_id, service))
        except CallError as exc:
            if exc.code in ("TimeoutError", "RpcError"):
                _call_failed(exc, service, env_name)
            fail(str(exc))
        name = result["process"]
        print(f"── {name}", file=sys.stderr)
        outcome = _follow_process(name, service=service, env_name=env_name, verbose=verbose)
        if outcome == "stopped":
            stopped.append(service)
        elif outcome:
            failed.append(f"{service}: {outcome}")
    _exit_if_failed(failed, stopped)


def cmd_deployment_deploy_branch(env_name: str, services: list[str], *, verbose: bool = True) -> None:
    """deploy --branch: deploy the project's branch (reviewed work) and follow the output."""
    env_id, env = _env_with(env_name, services)
    names = _service_names(env, services)
    for service in names:
        _service_step(env, service)
    print(f"deploying {', '.join(names)} from {rpc(SESSION_DEPLOYMENT, call('target', env_id, branch=True))}",
          file=sys.stderr)
    cmd_deployment_stream("deploy", env_name, names, verbose=verbose)


def cmd_deployment_bootstrap(env_name: str, *, verbose: bool = True) -> None:
    """bootstrap: set up the fresh server of env and follow the output like a deploy."""
    env_id, _ = _env(env_name)
    rpc(DEPLOYMENT, "envs", env_id, call("bootstrap"))
    name = f"Bootstrap: {env_name}"
    print(f"── {name}", file=sys.stderr)
    outcome = _follow_process(name, verbose=verbose)
    if outcome is not None:
        fail("bootstrap failed or was stopped")


def cmd_deployment_ssh(env_name: str, server: str) -> None:
    """ssh: open a terminal on a server of the environment and print its id."""
    env_id, _ = _env(env_name)
    terminal = rpc(DEPLOYMENT, call("open_ssh", env_id, server), timeout=None)
    print(terminal["id"])
    print(f"{terminal['name']}: use it with `mrgr terminal run|send|content <id>`; it stays open until "
          "`mrgr terminal close <id>`", file=sys.stderr)


def cmd_deployment_control(action: str, env_name: str, services: list[str]) -> None:
    """stop / restart: run per service and exit with the first non-zero return code."""
    env_id, env = _env_with(env_name, services)
    rc = 0
    for service in services:
        result = rpc(DEPLOYMENT, "envs", env_id, "services", _service_step(env, service), call(action), timeout=None)
        rc = rc or _print_engine_result(result or {})
    sys.exit(rc)
