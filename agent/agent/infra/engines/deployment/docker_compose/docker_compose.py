from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile

import yaml

logger = logging.getLogger(__name__)

_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_USAGE_LINE = re.compile(r"\s*(Usage:|(Run|See) '.*--help')")
_INVALID_PROJECT_CHARS = re.compile(r"[^-_a-z0-9]")
# What reading a compose file raises when it can't be used. A tag its value doesn't fit is no YAMLError:
# '!!bool x' is a KeyError, '!!int x' a ValueError, '!!int ""' an IndexError, '!!timestamp x' an AttributeError.
_UNREADABLE = (OSError, yaml.YAMLError, ValueError, LookupError, AttributeError)

from agent.shared.interfaces.deployment_engine import IDeploymentEngine

_ATTACH_SCRIPT = (
    's=$1; shift; '
    'docker compose "$@" exec "$s" sh -c "command -v bash >/dev/null && exec bash || exec sh"; '
    'c=$?; '
    'if [ "$c" = 127 ] && ! docker compose "$@" exec -T "$s" sh -c true </dev/null >/dev/null 2>&1; then '
    'echo "No shell in the image of this service."; fi; '
    'exit "$c"'
)



class ComposeError(RuntimeError):
    """A docker compose error; detail is its output with server paths shortened."""

    def __init__(self, message: str, detail: str) -> None:
        super().__init__(message)
        self.detail = detail


class DockerComposeDeploymentEngine(IDeploymentEngine):
    def __init__(
        self,
        compose_file: str,
        env_file: str | None = None,
        project_name: str | None = None,
        project_dir: str | None = None,
    ) -> None:
        self._compose_file = compose_file
        self._env_file = env_file
        self._project_name = project_name
        self._project_dir = project_dir

    def effective_project_name(self) -> str:
        """The Compose project this engine acts on, resolved the way `docker compose` does:
        -p, then COMPOSE_PROJECT_NAME, then the file's top-level `name:`, then the
        normalised name of the compose file's folder."""
        if self._project_name:
            return self._project_name
        if os.environ.get("COMPOSE_PROJECT_NAME"):
            return os.environ["COMPOSE_PROJECT_NAME"]
        try:
            with open(self._compose_file) as f:
                name = (yaml.safe_load(f) or {}).get("name")
            if name:
                return str(name)
        except _UNREADABLE:
            pass
        folder = os.path.basename(os.path.dirname(os.path.abspath(self._compose_file)))
        return _INVALID_PROJECT_CHARS.sub("", folder.lower()).lstrip("-_")

    def sharing_project_with(self, other: "DockerComposeDeploymentEngine") -> "DockerComposeDeploymentEngine":
        """This engine's compose file, but acting on other's project (and env file / vault keys).
        Used for worktree deploys: without it the project would be named after the worktree
        folder (the session id) and start a second, parallel stack instead of replacing it."""
        return DockerComposeDeploymentEngine(
            compose_file=self._compose_file,
            env_file=other._env_file,
            project_name=other.effective_project_name(),
            project_dir=self._project_dir,
        )

    def get_vault_requirements(self) -> dict:
        files = [self._env_file] if self._env_file else []
        return {"keys": ["*"], "files": files}

    @classmethod
    async def get_metadata(cls, project_path: str | None, settings: dict) -> dict:
        compose_file = settings.get("compose_file") or "docker-compose.yml"
        if project_path and not os.path.isabs(compose_file):
            compose_file = os.path.join(project_path, compose_file)
        if not os.path.isfile(compose_file):
            return {}
        try:
            with open(compose_file) as f:
                config = yaml.safe_load(f) or {}
        except _UNREADABLE:
            return {}
        profiles: list[str] = []
        services: list[str] = []
        for svc_name, svc in (config.get("services") or {}).items():
            services.append(svc_name)
            if isinstance(svc, dict):
                for profile in svc.get("profiles") or []:
                    if profile not in profiles:
                        profiles.append(profile)
        return {"profiles": profiles, "services": services}

    async def get_status(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(["ps"] + services, vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def get_attach_command(self, service: str, vault_data: dict, env: str | None = None) -> dict:
        options = ["-p", self._project_name] if self._project_name else []
        options += ["-f", self._compose_file]
        return {"cmd": ["sh", "-c", _ATTACH_SCRIPT, "sh", service, *options], "cwd": None}

    async def get_ssh_command(self, server: str, vault_data: dict, env: str | None = None) -> dict:
        raise ValueError("SSH is not available for Docker Compose environments: they run on the machine of "
                         "mrgr itself and have no server login")

    async def list_envs(self) -> list[str]:
        # Envs map to compose profiles; collect the distinct ones declared across services.
        try:
            with open(self._compose_file) as f:
                config = yaml.safe_load(f) or {}
        except _UNREADABLE:
            return []

        envs: list[str] = []
        for service in (config.get("services") or {}).values():
            if not isinstance(service, dict):
                continue
            for profile in service.get("profiles") or []:
                if profile not in envs:
                    envs.append(profile)
        return envs

    def _shorten_paths(self, text: str) -> str:
        """Show paths in a compose error without the server's folder: paths under the
        project root become relative, the compose file outside it only its name."""
        compose = os.path.normpath(self._compose_file)
        root = os.path.normpath(self._project_dir) if self._project_dir else None
        name = os.path.basename(compose)
        if root:
            rel = os.path.relpath(compose, root)
            if rel != os.curdir and rel != os.pardir and not rel.startswith(os.pardir + os.sep):
                name = rel
        for path in (self._compose_file, compose):
            text = re.sub(r"(?<![\w./-])" + re.escape(path), lambda _: name, text)
        if root and root != os.sep:
            text = re.sub(r"(?<![\w./-])" + re.escape(root + os.sep), "", text)
        return text

    async def list_services(self, vault_data: dict, env: str | None = None) -> list[tuple[str, str]]:
        code, out, err = await self._run(["config", "--services"], vault_data, env)
        if code != 0:
            raw = [l for l in _ANSI.sub("", err).splitlines() if l.strip() and not _USAGE_LINE.match(l)]
            logger.warning("docker compose config --services failed (exit %s): %s", code, raw[-1] if raw else "no output")
            lines = [l for l in self._shorten_paths("\n".join(raw)).splitlines() if l.strip()]
            last = lines[-1] if lines else f"docker compose failed with exit code {code}"
            # The hint names plain docker only when docker itself refused the call: it does not know
            # `compose` and complains about the first flag after it instead.
            if "'docker --help'" in err:
                raise ComposeError("docker: unknown command: docker compose. "
                                   "Install the Docker Compose plugin where the agent runs.", last)
            raise ComposeError(last, last)
        names = [s for s in out.strip().splitlines() if s]

        statuses: dict[str, str] = {}
        ps_code, ps_out, _ = await self._run(["ps", "--all", "--format", "{{.Service}},{{.State}}"], vault_data, env)
        if ps_code == 0:
            for line in ps_out.strip().splitlines():
                if "," in line:
                    svc, state = line.split(",", 1)
                    statuses[svc.strip()] = state.strip().lower()

        return [(name, statuses.get(name, "")) for name in names]

    async def deploy(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(["up", "-d", "--build"] + services, vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def stop(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(["stop"] + services, vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def restart(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(["restart"] + services, vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def logs(self, services: list[str], vault_data: dict, lines: int = 100, env: str | None = None) -> dict:
        code, out, err = await self._run(["logs", f"--tail={lines}"] + services, vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def stream_deploy(self, services: list[str], vault_data: dict, env: str | None = None, phases=None):
        # phases: no steps reported (compose prints no fixed step markers).
        environment = {**os.environ}
        for key, value in vault_data.get("keys", {}).items():
            environment[key] = value

        cmd = ["docker", "compose"]
        if self._project_name:
            cmd += ["-p", self._project_name]
        cmd += ["-f", self._compose_file]
        if env:
            cmd += ["--profile", env]

        env_file_content = vault_data.get("files", {}).get(self._env_file, b"") if self._env_file else b""
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".env", delete=False) as tmp:
            env_file_path = tmp.name
            tmp.write(env_file_content)

        try:
            if self._env_file and env_file_content:
                cmd += ["--env-file", env_file_path]
            cmd += ["up", "-d", "--build"] + services

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                env=environment,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            try:
                async for line in proc.stdout:
                    yield line.decode(errors="replace").rstrip('\n')
                await proc.wait()  # its output ends before it exits: don't terminate it below
            finally:
                if proc.returncode is None:
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=3.0)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()
            if proc.returncode != 0:
                raise RuntimeError(f"deploy failed: exit code {proc.returncode}")
        finally:
            os.unlink(env_file_path)

    async def stream_logs(self, services: list[str], vault_data: dict, lines: int = 100, follow: bool = False, env: str | None = None):
        environment = {**os.environ}
        for key, value in vault_data.get("keys", {}).items():
            environment[key] = value

        cmd = ["docker", "compose"]
        if self._project_name:
            cmd += ["-p", self._project_name]
        cmd += ["-f", self._compose_file]
        if env:
            cmd += ["--profile", env]

        env_file_content = vault_data.get("files", {}).get(self._env_file, b"") if self._env_file else b""
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".env", delete=False) as tmp:
            env_file_path = tmp.name
            tmp.write(env_file_content)

        try:
            if self._env_file and env_file_content:
                cmd += ["--env-file", env_file_path]
            cmd += ["logs", f"--tail={lines}"]
            if follow:
                cmd.append("--follow")
            cmd += services

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                env=environment,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                limit=64 * 1024 * 1024,  # raise readline limit to prevent LimitOverrunError on long lines
            )
            try:
                async for raw_line in proc.stdout:
                    line = raw_line.decode(errors="replace").rstrip('\n')
                    if len(line) > 4096:
                        line = line[:4096] + f"...[truncated {len(line) - 4096} bytes]"
                    yield line
            finally:
                if proc.returncode is None:
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=3.0)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()
        finally:
            os.unlink(env_file_path)

    async def _run(self, args: list[str], vault_data: dict, env: str | None = None) -> tuple[int, str, str]:
        environment = {**os.environ}
        for key, value in vault_data.get("keys", {}).items():
            environment[key] = value

        cmd = ["docker", "compose"]
        if self._project_name:
            cmd += ["-p", self._project_name]
        cmd += ["-f", self._compose_file]
        if env:
            cmd += ["--profile", env]

        env_file_content = vault_data.get("files", {}).get(self._env_file, b"") if self._env_file else b""
        with tempfile.NamedTemporaryFile(mode="wb", suffix=".env", delete=False) as tmp:
            env_file_path = tmp.name
            tmp.write(env_file_content)

        try:
            if self._env_file and env_file_content:
                cmd += ["--env-file", env_file_path]
            cmd += args

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                env=environment,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()
            return proc.returncode, stdout.decode(), stderr.decode()
        finally:
            os.unlink(env_file_path)
