from __future__ import annotations

import asyncio
import contextlib
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import sys
import tempfile
import time
import weakref
from asyncio import subprocess

import yaml

_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_JINJA_STATEMENT_LINE = re.compile(r"^[ \t]*\{%.*%\}[ \t]*$", re.MULTILINE)

from agent import settings
from agent.shared.interfaces.deployment_engine import DeployPhases, IDeploymentEngine
from common import mask_url_credentials
from common.tracing import without_parsed_content

# Steps of a `d deploy` run, told apart by the fixed lines d prints when it starts each one (ANSI stripped).
# Matched by text: a line that matches none starts no step, so a changed d only loses step spans.
_PHASE_MARKERS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"^Building docker image$"), "build"),
    (re.compile(r"^\s*- \[[^\]]*\] Executing docker push "), "push"),
    (re.compile(r"^ - Cleaning docker build cache"), "cleanup"),
    (re.compile(r"^ - Creating kubernetes deployment$"), "apply"),
]
_SSH_SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ssh_server.py")
_CLEANUP_FAILED = re.compile(r"^\[cleanup\] FAILED")

# A bootstrap prints what lets a machine join the cluster: join token, certificate key, CA hash.
_TERMINAL_CODE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|[()][A-Z0-9])")
_JOIN_WORD = r"(?:--(?:token|certificate-key|discovery-token-ca-cert-hash)(?:\s+|=)|certificate key:\s*)"
_QUOTE = r"['\"]?"
_VALUE = r"[^\s'\"\\]+"
_JOIN_WORD_AND_VALUE = re.compile(f"({_JOIN_WORD}{_QUOTE}){_VALUE}")
_FIRST_VALUE = re.compile(rf"^(\s*{_QUOTE}){_VALUE}")
# The line ends before the value or, by a backslash, inside of it.
_VALUE_GOES_ON = re.compile(rf"{_JOIN_WORD}{_QUOTE}(?:{_VALUE}\\|\\?)\s*$")
_REST_GOES_ON = re.compile(rf"^\s*(?:{_QUOTE}{_VALUE}\\\s*)?$")
# The same values without their word before them. Any 64 hex characters: image digests are masked too.
_BARE_JOIN_VALUE = re.compile(r"(?:sha256:)?[0-9a-fA-F]{64,}|[a-z0-9]{6}\.[a-z0-9]{16}(?![a-z0-9])")

# How the output of d starts when it ends by an error, and the frames of a stack it could not read.
_ERROR_START = re.compile(r"^(?:Traceback \(most recent call last\):|Usage:)")
_STACK_FRAME = re.compile(r'/deploy/(?:stack\.py", line \d+, in (?:__init__|_process_templates)'
                          r'|__init__\.py", line \d+, in known_envs)$', re.MULTILINE)
_ERROR_KIND = re.compile(r"^(?:\w+\.)*(\w+)(?::|$)")
_ERROR_PLACE = re.compile(r'^\s+(?:File|in) "(?:[^"\n]*/)?(_stack/[\w./-]+)", line (\d+)', re.MULTILINE)
_MISSING_FILE = re.compile(r"^'?(?:\./)?(_stack/[\w./-]+)")


# An unused folder goes only after this time without a change: when the agent deploys itself, the d of
# the agent before still reads its key there.
_UNUSED_AFTER = 3600.0

# One lock per folder that a project is copied into: a parallel rsync would delete the temporary files of
# the other. An entry goes with the last call that uses it.
_copy_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = weakref.WeakValueDictionary()


def _mask_join_values(line: str, is_value: bool = False) -> tuple[str, bool]:
    """line without join values, and whether the next line starts with one (is_value: this one does).
    A line with such a value loses its colours: they may stand inside of the value."""
    text = _TERMINAL_CODE.sub("", line)
    masked = _FIRST_VALUE.sub(r"\1***", text) if is_value else text
    masked = _BARE_JOIN_VALUE.sub("***", _JOIN_WORD_AND_VALUE.sub(r"\1***", masked))
    is_next = bool(_VALUE_GOES_ON.search(text + " ") or is_value and _REST_GOES_ON.match(text))
    return (line if masked == text else masked), is_next


class StackError(ValueError):
    """The project's _stack is missing or cannot be read."""


def _stack_error(output: str, env: str | None) -> StackError | None:
    """The error for a d that ended because it could not read the stack, None when it ended by another one.
    Only the kind and the place: the message of d and its source lines may quote the vault."""
    if output.startswith("Usage:"):  # it took the env for a command
        return StackError(f"_stack/instances.yml is missing or does not name the environment {env!r}. "
                          "Add it there with its servers.")
    if not _STACK_FRAME.search(output):
        return None
    last = output.rpartition("Traceback (most recent call last):\n")[2]
    error = next((line for line in last.splitlines() if line and not line[0].isspace()), "")
    match = _ERROR_KIND.match(error)
    kind = match[1] if match else "unknown error"
    if kind == "TemplateNotFound":
        missing = _MISSING_FILE.match(error.partition(": ")[2])
        name = missing[1] if missing else "a file the stack includes"
        advice = "Choose a vault for this environment" if name == "_stack/vault.yml" else "Add it to the project"
        return StackError(f"{name} is missing. {advice}.")
    places = _ERROR_PLACE.findall(last)
    name, line_number = places[-1] if places else ("", "")
    if name == "_stack/vault.yml":  # written by us: its lines are not those of the vault
        return StackError(f"The vault of this environment cannot be read: {kind}. "
                          "A value in it may hold signs of a template, {{ or {%.")
    where = f" in {name}, line {line_number}" if name else ", a file may be empty or incomplete"
    if kind == "UndefinedError":
        where += " (a vault key or variable used there is missing)"
    return StackError(f"The files in _stack cannot be read: {kind}{where}. Correct them and try again.")


def _report_phase(phases: DeployPhases, line: str) -> None:
    """Start the step a line of d's output marks (if any). Never raises: the deploy goes on regardless."""
    try:
        text = _ANSI.sub("", line)
        if _CLEANUP_FAILED.match(text):
            phases.fail_phase("cleanup failed")
            return
        for pattern, phase in _PHASE_MARKERS:
            if pattern.match(text):
                phases.start(phase)
                return
    except Exception:
        pass


class DToolDeploymentEngine(IDeploymentEngine):
    supports_bootstrap = True

    def __init__(self, project_dir: str, *, environment_id: str = "") -> None:
        self._project_dir = project_dir
        self._environment_id = environment_id

    @staticmethod
    def project_folder(project_dir: str) -> str:
        """Holds a folder for each mrgr environment that runs d for project_dir."""
        return os.path.join(settings.DEPLOYMENTS_ROOT, hashlib.sha256(project_dir.encode()).hexdigest()[:16])

    @classmethod
    def remove_environment(cls, environment_id: str) -> None:
        """Delete what a removed environment left behind, for its worktree deploys too."""
        if not environment_id:
            return
        with contextlib.suppress(FileNotFoundError):
            for project in os.scandir(settings.DEPLOYMENTS_ROOT):
                if project.is_dir(follow_symlinks=False):
                    shutil.rmtree(os.path.join(project.path, environment_id), ignore_errors=True)

    @classmethod
    def remove_unused(cls, project_dir: str, environment_ids: set[str]) -> None:
        """Delete what belongs to none of these environments (their folders hold keys) and was not
        changed lately."""
        with contextlib.suppress(FileNotFoundError):
            for entry in os.scandir(cls.project_folder(project_dir)):
                if entry.name in environment_ids or time.time() - cls._last_change(entry.path) < _UNUSED_AFTER:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path, ignore_errors=True)
                else:
                    os.unlink(entry.path)

    def get_vault_requirements(self) -> dict:
        return {"keys": ["*"], "files": ["/vault.yml", "/root.pem"]}

    @classmethod
    async def get_metadata(cls, project_path: str | None, settings: dict) -> dict:
        if not project_path:
            return {}
        engine = cls(project_dir=project_path)
        return {"envs": engine._known_envs()}

    async def get_status(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(self._env_args(env) + ["list"], vault_data, env, stack_only=True, ends_with_call=True)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def get_attach_command(self, service: str, vault_data: dict, env: str | None = None) -> dict:
        args = self._env_args(env) + ["attach", service]
        await self._sync(vault_data, env, stack_only=True)
        d_bin = shutil.which("d") or "d"
        return {"cmd": [d_bin] + args, "cwd": self._list_dir(env)}

    async def get_ssh_command(self, server: str, vault_data: dict, env: str | None = None) -> dict:
        # -I: the folder it runs in holds project files, python must not import them.
        cmd = [sys.executable, "-I", _SSH_SERVER, *self._env_args(env)]
        await self._sync(vault_data, env, stack_only=True)  # not the work dir: a deploy may be using it
        cwd = self._list_dir(env)
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, err = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError((err.decode(errors="replace").strip().splitlines() or ["cannot read the servers"])[-1])
        servers = out.decode().split()
        if not servers:
            raise ValueError(f"no servers in environment {env!r}")
        if not server and len(servers) > 1:
            raise ValueError(f"choose a server with --server=<name>: {', '.join(servers)}")
        server = server or servers[0]
        if server not in servers:
            raise ValueError(f"server {server!r} not found (available: {', '.join(servers)})")
        return {"cmd": [*cmd, server], "cwd": cwd, "server": server}

    def service_folders(self, service: str) -> list[str] | None:
        """`source_folders` of service's entry in the stack (_stack/services.yml, next to its
        build include); d itself ignores the key."""
        try:
            services = self._load_stack().get("services")
        except (OSError, KeyError, ValueError, yaml.YAMLError):
            return None
        opts = services.get(service) if isinstance(services, dict) else None
        folders = opts.get("source_folders") if isinstance(opts, dict) else None
        if not isinstance(folders, list):
            return None
        return [str(f) for f in folders]

    async def list_envs(self) -> list[str]:
        self._check_stack()
        try:
            self._load_stack()
        except FileNotFoundError:
            raise StackError("_stack/stack.yml is missing. Add it to the project.") from None
        except (OSError, KeyError, ValueError, yaml.YAMLError) as e:
            reason = without_parsed_content(str(e), e) if isinstance(e, yaml.YAMLError) else type(e).__name__
            raise StackError(f"_stack/stack.yml cannot be read: {reason}. Correct it and try again.") from None
        known = self._known_envs()
        if not known:
            raise StackError("_stack/instances.yml is missing, cannot be read or names no environment. "
                             "Add the environment there with its servers.")
        return known

    async def list_services(self, vault_data: dict, env: str | None = None) -> list[tuple[str, str]]:
        code, out, err = await self._run(self._env_args(env) + ["list"], vault_data, env, stack_only=True, ends_with_call=True)
        if code != 0:
            last = next((l for l in reversed(_ANSI.sub("", err).splitlines()) if l.strip()), err.strip())
            raise _stack_error(_ANSI.sub("", err), env) or RuntimeError(mask_url_credentials(last))
        seen: dict[str, str] = {}
        for line in _ANSI.sub("", out).splitlines():
            parts = line.split()
            if not parts:
                continue
            name = parts[0]
            status = ""
            if len(parts) >= 2 and parts[1].startswith("[") and parts[1].endswith("]"):
                status = parts[1][1:-1]
            if name and name not in seen:
                seen[name] = status
        return list(seen.items())

    async def deploy(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(self._env_args(env) + ["deploy"] + services + ["--no-follow"], vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def stop(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(self._env_args(env) + ["stop"] + services, vault_data, env, stack_only=True)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def restart(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(self._env_args(env) + ["restart"] + services + ["--no-follow"], vault_data, env, stack_only=True)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def logs(self, services: list[str], vault_data: dict, lines: int = 100, env: str | None = None) -> dict:
        code, out, err = await self._run(self._env_args(env) + ["logs"] + services + [f"--tail={lines}", "--no-follow"], vault_data, env, stack_only=True)
        return {"returncode": code, "stdout": out, "stderr": err}

    def stream_deploy(self, services: list[str], vault_data: dict, env: str | None = None,
                      phases: DeployPhases | None = None):
        return self._stream_run(["deploy", *services, "--no-follow"], vault_data, env, phases)

    async def stream_bootstrap(self, vault_data: dict, env: str | None = None):
        is_value = False
        try:
            async with contextlib.aclosing(self._stream_run(["bootstrap"], vault_data, env)) as lines:
                async for line in lines:
                    line, is_value = _mask_join_values(line, is_value)
                    yield line
        except Exception as e:
            masked, is_value = [], False
            for line in str(e).split("\n"):
                line, is_value = _mask_join_values(line, is_value)
                masked.append(line)
            if "\n".join(masked) == str(e):
                raise
            raise RuntimeError("\n".join(masked)) from None

    async def _stream_run(self, command: list[str], vault_data: dict, env: str | None,
                          phases: DeployPhases | None = None):
        """Sync the project, run d with command and yield its output; an error when d fails."""
        args = self._env_args(env) + command
        if phases is not None:
            try:
                phases.start("sync")  # project files into the env's work dir + vault files
            except Exception:
                pass  # tracing only: the deploy goes on regardless
        await self._sync(vault_data, env)
        d_bin = shutil.which("d") or "d"
        proc = await asyncio.create_subprocess_exec(
            d_bin, *args,
            cwd=self._work_dir(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if phases is not None:
            try:
                phases.end_phase()  # until d names its first step
            except Exception:
                pass
        held: list[str] = []  # the error d ends by: it quotes the vault when the stack cannot be read
        previous = ""
        try:
            async for raw_line in proc.stdout:
                line = raw_line.decode(errors="replace").rstrip('\n')
                if held or _ERROR_START.match(line) and not previous.startswith("Exception in thread"):
                    held.append(line)
                    continue
                previous = line
                if phases is not None:
                    _report_phase(phases, line)
                yield line
            await proc.wait()  # its output ends before it exits: don't terminate it below
            stack_error = _stack_error("\n".join(held), env) if proc.returncode else None
            if stack_error is None:
                for line in held:
                    yield line
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
        if stack_error is not None:
            raise stack_error
        if proc.returncode != 0:
            raise RuntimeError(f"{command[0]} failed: exit code {proc.returncode}")

    async def stream_logs(self, services: list[str], vault_data: dict, lines: int = 100, follow: bool = False, env: str | None = None):
        args = self._env_args(env) + ["logs", *services, f"--tail={lines}"]
        if not follow:
            args.append("--no-follow")
        await self._sync(vault_data, env, stack_only=True)
        d_bin = shutil.which("d") or "d"
        proc = await asyncio.create_subprocess_exec(
            d_bin, *args,
            cwd=self._list_dir(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            limit=64 * 1024 * 1024,  # raise readline limit to prevent LimitOverrunError on long lines
        )
        try:
            async for raw_line in proc.stdout:
                line = raw_line.decode(errors="replace").rstrip('\n')
                if len(line) > 4096:
                    line = line[:4096] + f"...[truncated {len(line) - 4096} bytes]"
                yield line
        finally:
            if proc.returncode is None:  # end d with all it started: in dev mode the log command is its child
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGTERM)
                try:
                    with contextlib.suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(proc.wait(), timeout=3.0)
                finally:  # also when this is cancelled again
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)

    def _work_dir(self, env: str | None) -> str:
        """Private copy of the project that d runs in for env (holds the rendered vault files too).
        One per mrgr environment: another one with the same env may have another vault, so another server."""
        if not self._environment_id:
            raise ValueError("this engine belongs to no environment")
        return os.path.join(self.project_folder(self._project_dir), self._environment_id, env or "_default")

    def _list_dir(self, env: str | None) -> str:
        """Small folder for all that builds nothing (all but deploy and bootstrap): it copies no project
        and never touches the work dir of a running deploy. Same last part as the work dir: a stack may use its name."""
        root, name = os.path.split(self._work_dir(env))
        return os.path.join(root, ".list", name)

    @staticmethod
    def _last_change(path: str) -> float:
        """Newest change of path and the two levels below it, where the vault files are written. By
        ctime: rsync sets the mtime of a folder back to that of its source."""
        found = [path, *(os.path.join(path, name) for pattern in ("*", "*/*")
                         for name in glob.glob(pattern, root_dir=path, include_hidden=True))]
        try:
            return max(os.lstat(p).st_ctime for p in found)
        except FileNotFoundError:  # being changed right now
            return time.time()

    def _env_args(self, env: str | None) -> list[str]:
        # d without an env would pick one itself.
        if not env:
            raise ValueError("no env set in this environment settings")
        self._check_stack()
        # No list (unreadable or empty): d decides. d itself always knows "dev".
        known = self._known_envs()
        if known and env not in [*known, "dev"]:
            raise ValueError(f"unknown environment {env!r} (known: {', '.join(map(str, known))})")
        return [env]

    def _check_stack(self) -> None:
        if not os.path.isdir(self._project_dir):
            raise StackError("The folder of the project does not exist (any more).")
        if not os.path.isdir(os.path.join(self._project_dir, "_stack")):
            raise StackError("This project has no _stack folder, which names its servers and services for DTool. "
                             "Add _stack with stack.yml and instances.yml to the project.")

    def _known_envs(self) -> list[str]:
        # Envs are the stack's instance names (see deploy.stack.Stack.known_envs).
        try:
            stack = self._load_stack()
        except (OSError, KeyError, ValueError, yaml.YAMLError):
            return []
        instances = stack.get("instances") if isinstance(stack, dict) else None
        if not isinstance(instances, dict):
            return []
        return list(instances.keys())

    async def _sync(self, vault_data: dict, env: str | None, stack_only: bool = False) -> None:
        """Sync project_dir into env's work dir, then write vault files. stack_only: into its list
        dir, only _stack and root.pem, with links to the rest of the project."""
        work_dir = self._list_dir(env) if stack_only else self._work_dir(env)
        os.makedirs(work_dir, exist_ok=True)

        files = vault_data.get("files", {})
        keys = vault_data.get("keys", {})
        written: dict[str, str] = {}

        # Merge vault.yml (from vault file) with individual vault keys.
        # Keys take precedence, so they can override file-based values.
        # Key names are split on '.' to build nested dicts: "db.host" -> {"db": {"host": ...}}
        vault_raw = files.get("vault.yml")
        try:
            vault_dict = yaml.safe_load(vault_raw) if vault_raw else {}
        except Exception as e:  # its text quotes the vault
            where = without_parsed_content(str(e), e) if isinstance(e, yaml.YAMLError) else type(e).__name__
            raise ValueError(f"vault.yml is not valid YAML: {where}") from None
        if not isinstance(vault_dict, dict):
            vault_dict = {}
        for key, value in keys.items():
            parts = key.split(".")
            node = vault_dict
            for part in parts[:-1]:
                if not isinstance(node.get(part), dict):
                    node[part] = {}
                node = node[part]
            node[parts[-1]] = value
        if vault_dict or vault_raw is not None:
            written["_stack/vault.yml"] = yaml.dump(vault_dict, default_flow_style=False, allow_unicode=True)
        if "root.pem" in files:
            written["root.pem"] = files["root.pem"]

        # Another command may be reading the files written below: hide the project's own (H) and
        # protect ours from deletion (P). A plain exclude would delete them (--delete-excluded).
        filters = [f"--filter={rule} /{name}" for name in written for rule in "HP"]
        src = self._project_dir.rstrip("/") + "/"
        # The root .jj is repository metadata no build needs; its lock files come and go during the copy.
        # stack_only excludes without --delete-excluded: the links stay.
        selection = (["--include=/_stack", "--include=/_stack/**", "--include=/root.pem", "--exclude=*"] if stack_only
                     else ["--delete-excluded", "--exclude=/.jj"])
        if stack_only and os.path.islink(os.path.join(self._project_dir, "_stack")):
            selection.append("--copy-links")  # links below it are relative to its real place
        async with _copy_locks.setdefault(work_dir, asyncio.Lock()):
            proc = await asyncio.create_subprocess_exec(
                "rsync", "-a", "--delete", *filters, *selection, src, work_dir,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            try:
                _, stderr = await proc.communicate()
            except asyncio.CancelledError:
                # The next call may copy only when this rsync and its children are gone (end of stderr).
                if proc.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                await proc.communicate()
                raise
            if proc.returncode != 0:
                raise RuntimeError(f"rsync failed: {stderr.decode().strip()}")
            if stack_only:
                self._sync_links(work_dir)

            os.makedirs(os.path.join(work_dir, "_stack"), exist_ok=True)
            for name, text in written.items():
                # Outside work_dir, where an rsync of the agent before would delete it; mkstemp creates it with 0600.
                fd, tmp = tempfile.mkstemp(dir=os.path.dirname(work_dir), prefix=".tmp-")
                try:
                    with os.fdopen(fd, "w") as f:
                        f.write(text)
                    try:
                        os.chown(tmp, 0, 0)
                    except PermissionError:
                        pass
                    os.replace(tmp, os.path.join(work_dir, name))
                except BaseException:
                    os.unlink(tmp)
                    raise

    def _sync_links(self, list_dir: str) -> None:
        """Link the project's other root entries into list_dir: _stack templates may include them."""
        own = {"_stack", "root.pem", ".jj", ".git"}
        names = set(os.listdir(self._project_dir)) - own
        # While the agent is updated, the one before may still make or remove the same link: it has its own locks.
        for name in set(os.listdir(list_dir)) - own - names:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(os.path.join(list_dir, name))
        for name in names:
            with contextlib.suppress(FileExistsError):
                os.symlink(os.path.join(self._project_dir, name), os.path.join(list_dir, name))

    async def _run(self, args: list[str], vault_data: dict, env: str | None, stack_only: bool = False,
                   ends_with_call: bool = False) -> tuple[int, str, str]:
        await self._sync(vault_data, env, stack_only)
        d_bin = shutil.which("d") or "d"
        proc = await asyncio.create_subprocess_exec(
            d_bin,
            *args,
            cwd=self._list_dir(env) if stack_only else self._work_dir(env),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=ends_with_call,
        )
        try:
            stdout, stderr = await proc.communicate()
        except asyncio.CancelledError:
            if ends_with_call and proc.returncode is None:  # it only reads: end it with all it started
                os.killpg(proc.pid, signal.SIGKILL)
                # wait() also waits for the pipes: a child that left the session may keep them open.
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
            raise
        return proc.returncode, stdout.decode(), stderr.decode()

    def _load_stack(self) -> dict:
        """Parse _stack/stack.yml, resolving dtool's custom !include/!merge/!json tags.

        No jinja/vault rendering: env names live in the plain `instances` include.
        Lines that are only a jinja statement (`{% if %}`, `{% endif %}`) are dropped, so every
        branch of a condition is read. Service includes with jinja inside a line aren't valid
        YAML, so an include that fails to parse resolves to empty and is skipped.
        """
        stack_dir = os.path.join(self._project_dir, "_stack")

        class _Loader(yaml.SafeLoader):
            pass

        def _include(loader, node):
            path = os.path.join(stack_dir, loader.construct_scalar(node).strip())
            try:
                with open(path) as f:
                    return yaml.load(_JINJA_STATEMENT_LINE.sub("", f.read()), _Loader) or {}
            except (OSError, KeyError, ValueError, yaml.YAMLError):
                return {}

        def _merge(loader, node):
            result: dict = {}
            for bit in loader.construct_sequence(node, True):
                if isinstance(bit, dict):
                    result.update(bit)
            return result

        def _json(loader, node):
            return json.dumps(loader.construct_sequence(node, True))

        _Loader.add_constructor("!include", _include)
        _Loader.add_constructor("!merge", _merge)
        _Loader.add_constructor("!json", _json)

        with open(os.path.join(stack_dir, "stack.yml")) as f:
            return yaml.load(f, _Loader) or {}
