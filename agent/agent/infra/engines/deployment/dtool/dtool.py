from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
from asyncio import subprocess

import yaml

_ANSI = re.compile(r'\x1b\[[0-9;]*m')
_JINJA_STATEMENT_LINE = re.compile(r"^[ \t]*\{%.*%\}[ \t]*$", re.MULTILINE)

from agent import settings
from agent.shared.interfaces.deployment_engine import IDeploymentEngine


class DToolDeploymentEngine(IDeploymentEngine):
    restart_rebuilds = True  # `d restart` is stop + deploy

    def __init__(self, project_dir: str, *, skip_sync: bool = False) -> None:
        self._project_dir = project_dir
        self._skip_sync = skip_sync

    @staticmethod
    def work_dir_for(project_dir: str, env: str | None) -> str:
        """Private copy of project_dir that d runs in for env (holds env's rendered vault files
        too). One per env, so a sync for one env never swaps the vault under another env's d."""
        project_id = hashlib.sha256(project_dir.encode()).hexdigest()[:16]
        return os.path.join(settings.DEPLOYMENTS_ROOT, project_id, env or "_default")

    def get_vault_requirements(self) -> dict:
        return {"keys": ["*"], "files": ["/vault.yml", "/root.pem"]}

    @classmethod
    async def get_metadata(cls, project_path: str | None, settings: dict) -> dict:
        if not project_path:
            return {}
        engine = cls(project_dir=project_path)
        return {"envs": await engine.list_envs()}

    async def get_status(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(self._env_args(env) + ["list"], vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def get_attach_command(self, service: str, vault_data: dict, env: str | None = None) -> dict:
        args = self._env_args(env) + ["attach", service]
        await self._sync(vault_data, env)
        d_bin = shutil.which("d") or "d"
        return {"cmd": [d_bin] + args, "cwd": self.work_dir_for(self._project_dir, env)}

    def service_folders(self, service: str) -> list[str] | None:
        """`source_folders` of service's entry in the stack (_stack/services.yml, next to its
        build include); d itself ignores the key."""
        try:
            services = self._load_stack().get("services")
        except (OSError, yaml.YAMLError):
            return None
        opts = services.get(service) if isinstance(services, dict) else None
        folders = opts.get("source_folders") if isinstance(opts, dict) else None
        if not isinstance(folders, list):
            return None
        return [str(f) for f in folders]

    async def list_envs(self) -> list[str]:
        return self._known_envs()

    async def list_services(self, vault_data: dict, env: str | None = None) -> list[tuple[str, str]]:
        code, out, err = await self._run(self._env_args(env) + ["list"], vault_data, env)
        if code != 0:
            last = next((l for l in reversed(_ANSI.sub("", err).splitlines()) if l.strip()), err.strip())
            raise RuntimeError(last)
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
        code, out, err = await self._run(self._env_args(env) + ["stop"] + services, vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def restart(self, services: list[str], vault_data: dict, env: str | None = None) -> dict:
        code, out, err = await self._run(self._env_args(env) + ["restart"] + services + ["--no-follow"], vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def logs(self, services: list[str], vault_data: dict, lines: int = 100, env: str | None = None) -> dict:
        code, out, err = await self._run(self._env_args(env) + ["logs"] + services + [f"--tail={lines}", "--no-follow"], vault_data, env)
        return {"returncode": code, "stdout": out, "stderr": err}

    async def stream_deploy(self, services: list[str], vault_data: dict, env: str | None = None):
        args = self._env_args(env) + ["deploy", *services, "--no-follow"]
        await self._sync(vault_data, env)
        d_bin = shutil.which("d") or "d"
        proc = await asyncio.create_subprocess_exec(
            d_bin, *args,
            cwd=self.work_dir_for(self._project_dir, env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            async for raw_line in proc.stdout:
                yield raw_line.decode(errors="replace").rstrip('\n')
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

    async def stream_logs(self, services: list[str], vault_data: dict, lines: int = 100, follow: bool = False, env: str | None = None):
        args = self._env_args(env) + ["logs", *services, f"--tail={lines}"]
        if not follow:
            args.append("--no-follow")
        await self._sync(vault_data, env)
        d_bin = shutil.which("d") or "d"
        proc = await asyncio.create_subprocess_exec(
            d_bin, *args,
            cwd=self.work_dir_for(self._project_dir, env),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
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

    def _env_args(self, env: str | None) -> list[str]:
        # d without an env would pick one itself.
        if not env:
            raise ValueError("no env set in this environment settings")
        # No list (unreadable or empty): d decides. d itself always knows "dev".
        known = self._known_envs()
        if known and env not in [*known, "dev"]:
            raise ValueError(f"unknown environment {env!r} (known: {', '.join(map(str, known))})")
        return [env]

    def _known_envs(self) -> list[str]:
        # Envs are the stack's instance names (see deploy.stack.Stack.known_envs).
        try:
            stack = self._load_stack()
        except (OSError, ValueError, yaml.YAMLError):
            return []
        instances = stack.get("instances") if isinstance(stack, dict) else None
        if not isinstance(instances, dict):
            return []
        return list(instances.keys())

    async def _sync(self, vault_data: dict, env: str | None) -> None:
        """Sync project_dir into env's work dir, then write vault files."""
        if self._skip_sync:
            return
        work_dir = self.work_dir_for(self._project_dir, env)
        os.makedirs(work_dir, exist_ok=True)

        files = vault_data.get("files", {})
        keys = vault_data.get("keys", {})
        written: dict[str, str] = {}

        # Merge vault.yml (from vault file) with individual vault keys.
        # Keys take precedence, so they can override file-based values.
        # Key names are split on '.' to build nested dicts: "db.host" -> {"db": {"host": ...}}
        vault_raw = files.get("vault.yml")
        vault_dict = yaml.safe_load(vault_raw) if vault_raw else {}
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
        proc = await asyncio.create_subprocess_exec(
            "rsync", "-a", "--delete", "--delete-excluded", "--exclude=/.jj", *filters, src, work_dir,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"rsync failed: {stderr.decode().strip()}")

        os.makedirs(os.path.join(work_dir, "_stack"), exist_ok=True)
        for name, text in written.items():
            # Outside work_dir, where a parallel rsync would delete it; mkstemp creates it with 0600.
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

    async def _run(self, args: list[str], vault_data: dict, env: str | None) -> tuple[int, str, str]:
        await self._sync(vault_data, env)
        d_bin = shutil.which("d") or "d"
        proc = await asyncio.create_subprocess_exec(
            d_bin,
            *args,
            cwd=self.work_dir_for(self._project_dir, env),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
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
            except (OSError, yaml.YAMLError):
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
