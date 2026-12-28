from __future__ import annotations

import asyncio
import logging
import os
import shutil
import uuid
from typing import Optional

from pydantic import Field, PrivateAttr

from common import Observable
from agent.app.agent import agent_home
from agent.app.browser.browser_session import BrowserSession
from agent.app.deployment.terminal_session import TerminalSession
from agent.infra.browser import url_opener
from agent.infra.engines import jail as jail_engines
from agent.infra.engines.agent.acp import registry as acp_registry
from agent.infra.jail import run as jail_run
from agent.infra.jail.env import jail_env
from agent.shared.interfaces.vault_engine import IVaultEngine
from agent.shared.types import AgentOption, HarnessAuthMethod, HarnessInfo
import agent.settings as settings
from agent.utils import error_text, is_auth_error

from .vault import SECRET_MASK, _VALID_ENV_NAME, env_path, format_env, read_env, restrict_env_files
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

_PROBE_TIMEOUT = 120.0  # starting an agent can include an npx/uvx fetch
_AUTH_TIMEOUT = 300.0  # agent-driven login may wait on the user (browser, device code)


def _probe_cwd() -> str:
    # Agents need a cwd for session/new; the probe must not touch any project.
    path = os.path.join(settings.ACP_CACHE_ROOT, "probe")
    os.makedirs(path, exist_ok=True)
    return path


def auth_method(m) -> tuple[HarnessAuthMethod, dict | None]:
    """The client-facing method, plus how to run it in a terminal (None if it isn't a terminal method)."""
    from acp import schema as s
    terminal = None
    if isinstance(m, s.AuthMethodTerminal):
        # Spec: re-run the agent's own command with these extra args/env.
        terminal = {"command": None, "args": list(m.args or []), "env": dict(m.env or {})}
    else:
        # Pre-spec convention (Zed): `_meta["terminal-auth"]` names a full command line.
        legacy = (getattr(m, "field_meta", None) or {}).get("terminal-auth")
        if isinstance(legacy, dict) and legacy.get("command"):
            terminal = {"command": str(legacy["command"]), "args": [str(a) for a in legacy.get("args") or []],
                        "env": {str(k): str(v) for k, v in (legacy.get("env") or {}).items()}}
    kind = "env_var" if isinstance(m, s.AuthMethodEnvVar) else "terminal" if terminal else "agent"
    # Convention (Codex, Gemini): `_meta["api-key"]` / `_meta["gateway"]` mark methods fed a key or config.
    meta = getattr(m, "field_meta", None) or {}
    setup = next((k for k in ("api-key", "gateway") if k in meta), None) if kind == "agent" else None
    env_vars = [v.name for v in m.vars] if isinstance(m, s.AuthMethodEnvVar) else []
    return HarnessAuthMethod(id=m.id, name=m.name, description=m.description, type=kind, setup=setup,
                             vars=env_vars), terminal


class Harness(Observable):
    """An installed harness and the env it is launched with."""

    # The catalog entry it was installed from; shared with HarnessCatalog.available.
    info: HarnessInfo
    # Values as shown to the client: secrets are masked, real values live in _env.
    env: dict[str, str] = Field(default_factory=dict)

    # Runtime-only (not persisted), filled by the background probe.
    # unknown | checking | ready | unauthenticated | authenticating | error
    status: str = Field(default="unknown")
    status_message: Optional[str] = Field(default=None)
    models: list[AgentOption] = Field(default_factory=list)
    efforts: list[AgentOption] = Field(default_factory=list)
    # What the agent reports it uses when nothing is picked (None = unknown).
    current_model: Optional[str] = Field(default=None)
    auth_methods: list[HarnessAuthMethod] = Field(default_factory=list)
    # What authenticate() runs without a method id; the client offers the rest as alternatives.
    default_auth_method: Optional[str] = Field(default=None)
    # Method of the current (or last) login, so the client can say what it is doing.
    auth_method: Optional[str] = Field(default=None)
    # Interactive login running in a PTY; the client attaches to its output. Kept after exit so
    # the user can read it, until close_auth().
    auth_terminal: Optional[TerminalSession] = Field(default=None)
    # Streamed Chromium showing the page the login flow tried to open (xdg-open/$BROWSER, see url_opener).
    # Runs next to the agent, so redirects to its localhost callback server land.
    auth_browser: Optional[BrowserSession] = Field(default=None)

    _terminal_auth: dict[str, dict] = PrivateAttr(default_factory=dict)  # method id -> terminal spec
    _auth_task: asyncio.Task | None = PrivateAttr(default=None)  # agent-driven `authenticate` call
    _opener_token: str | None = PrivateAttr(default=None)
    _auth_size: tuple[int | None, int | None] = PrivateAttr(default=(None, None))  # of `auth_browser`
    _browser_lock: asyncio.Lock = PrivateAttr(default_factory=asyncio.Lock)
    _auth_jail_id: str | None = PrivateAttr(default=None)  # jailed login terminal (OAuth callback host)
    _auth_engine: object = PrivateAttr(default=None)       # agent-driven login: its engine (and jail)
    _env: dict[str, str] = PrivateAttr(default_factory=dict)
    _vault: IVaultEngine | None = PrivateAttr(default=None)
    _probe_task: asyncio.Task | None = PrivateAttr(default=None)
    _env_task: asyncio.Task | None = PrivateAttr(default=None)

    def __init__(self, *, env: dict[str, str] | None = None,
                 vault: IVaultEngine | None = None, **data):
        super().__init__(**data)
        self._env = dict(env or {})
        self._vault = vault
        self._sync_env()
        self._start_env_watch()

    @ui_exposed
    async def reset(self) -> None:
        """Forget the agent's login and local data (its home); env settings are kept."""
        await self._end_auth()
        self._cancel_probe()
        await asyncio.to_thread(agent_home.remove_home, self.info.id)
        logger.info("Harness %s: home reset", self.info.id)
        self.check()

    @ui_exposed
    def check(self) -> None:
        """(Re)check in the background whether the agent starts and what models it offers
        (e.g. after logging in outside the app)."""
        if self._probe_task and not self._probe_task.done():
            self._probe_task.cancel()
        self.status, self.status_message = "checking", None
        self._probe_task = self.create_task(self._run_probe(), name=f"harness-probe:{self.info.id}")

    @ui_exposed
    async def authenticate(self, method_id: Optional[str] = None, width: Optional[int] = None,
                           height: Optional[int] = None) -> None:
        """Start a login flow in the background; it ends by re-probing.

        A terminal method opens `auth_terminal`; any flow that opens a URL gets `auth_browser`,
        `width` x `height` large if given (the room the client shows it in).
        Env-var methods are set via set_env instead.
        """
        method = next((m for m in self.auth_methods if m.id == (method_id or self.default_auth_method)), None)
        if method is None:
            env_vars = [m.name for m in self.auth_methods if m.type == "env_var"]
            if env_vars:
                raise RuntimeError(f"This agent authenticates via environment variables ({', '.join(env_vars)}); set them in its settings.")
            raise RuntimeError("This agent offers no login method that can run here.")
        self._auth_size = (width, height)
        if method.type == "terminal":
            self.auth_method = method.id
            spec = self._terminal_auth[method.id]
            if spec["command"] and shutil.which(spec["command"], path={**os.environ, **self._env}.get("PATH")):
                cmd, env = [spec["command"], *spec["args"]], {}
            elif spec["command"]:
                # Pre-spec commands name a CLI that may not be installed (Kilo, an opencode fork, says
                # `opencode`); assume it is the agent's own CLI and run that instead.
                executable, env = await acp_registry.resolve_executable(self.info.id)
                logger.info("Harness %s: login command %r not found, running %r instead",
                            self.info.id, spec["command"], executable)
                cmd = [*executable, *spec["args"]]
            else:
                command, env = await acp_registry.resolve_command(self.info.id)
                cmd = [*command, *spec["args"]]
            await self._open_auth_terminal(cmd, {**env, **spec["env"]})
            return
        if method.type != "agent":
            raise RuntimeError(f"Auth method {method.name!r} ({method.type}) can't be run from here.")
        await self._end_auth()
        self._cancel_probe()
        self.auth_method = method.id
        self.status, self.status_message = "authenticating", None
        opener_env = await self._start_url_opener(self._env.get("PATH"))
        self._auth_task = self.create_task(self._run_agent_auth(method.id, opener_env), name=f"harness-auth:{self.info.id}")

    @ui_exposed
    async def close_auth(self) -> None:
        """Abort the login flow (if still running) and dismiss its terminal and browser."""
        had = self._auth_task is not None or self.auth_terminal is not None or self.auth_browser is not None
        await self._end_auth()
        if had:
            self.check()

    @ui_exposed
    async def set_env(self, name: str, value: str) -> None:
        if not _VALID_ENV_NAME.match(name or ""):
            raise ValueError(f"invalid env var name {name!r}")
        # The client only ever sees the mask; echoing it back means "unchanged".
        if value == SECRET_MASK and name in self._env:
            return
        self._env[name] = value
        self._sync_env()
        await self._persist_env()
        self.check()  # credentials may have changed

    @ui_exposed
    async def delete_env(self, name: str) -> None:
        if name not in self._env:
            return
        del self._env[name]
        self._sync_env()
        await self._persist_env()
        self.check()

    def _is_secret(self, name: str) -> bool:
        spec = next((v for v in self.info.env_vars if v.name == name), None)
        # Unknown variables may hold credentials; mask unless the table says otherwise.
        return spec.secret if spec else True

    def _sync_env(self) -> None:
        self.env = {k: (SECRET_MASK if self._is_secret(k) else v) for k, v in self._env.items()}
        self._sync_default_auth()

    def _sync_default_auth(self) -> None:
        # A set API key wins; otherwise a real login, since a key method fails at once without one
        # (Codex lists it first).
        runnable = [m for m in self.auth_methods if m.type in ("terminal", "agent")]
        key_method = next((m for m in runnable if m.setup == "api-key"), None)
        if key_method and self._has_api_key():
            method = key_method
        else:
            method = next((m for m in runnable if m.type == "terminal"), None) \
                or next((m for m in runnable if m.setup is None), None) \
                or (runnable[0] if runnable else None)
        self.default_auth_method = method.id if method else None

    def _has_api_key(self) -> bool:
        names = {v.name for v in self.info.env_vars if v.kind in ("api_key", "token")}
        return any(v.strip() for k, v in self._env.items() if k in names or k.endswith("_API_KEY")) or \
            any((os.environ.get(n) or "").strip() for n in names)

    def _launch_env(self) -> dict[str, str]:
        # Underscored: RPC must never hand real secrets to the client.
        return {**agent_home.home_env(self.info.id), **self._env}

    def _start_env_watch(self) -> None:
        """Watch for env-file edits made outside set_env (editor, shell, a project's vault sandbox)."""
        if self._vault is None:
            return
        try:
            self._env_task = self.create_task(self._watch_env_file(), name=f"harness-env-watch:{self.info.id}")
        except RuntimeError:  # constructed outside a running loop (e.g. tests)
            self._env_task = None

    async def _start_url_opener(self, path: str | None) -> dict[str, str]:
        """Show URLs the login opens in `auth_browser`; returns the env that routes them here."""
        self._opener_token = await url_opener.register(self._open_auth_url)
        return url_opener.env_for(self._opener_token, path or os.environ.get("PATH"))

    async def _watch_env_file(self) -> None:
        # The shared `agents/` dir, not the file itself: the file may not exist yet and
        # creating it is the edit we most need to catch; watch_path also yields no paths.
        agents_dir = os.path.join(self._vault.cwd, "agents")
        os.makedirs(agents_dir, exist_ok=True)
        async for _ in self._vault.watch_path("agents"):
            try:
                env = await read_env(self._vault, self.info.id) or {}
            except Exception:
                continue
            if env == self._env:
                continue  # our own set_env write, or a re-save that changed no values
            # Files created from the editor get the default umask; credentials must stay owner-only.
            await asyncio.to_thread(restrict_env_files, agents_dir)
            self._env = env
            self._sync_env()
            self.check()

    async def _run_probe(self) -> None:
        try:
            await asyncio.wait_for(self._probe_acp(), timeout=_PROBE_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            self.status, self.status_message = "error", f"Agent didn't start within {int(_PROBE_TIMEOUT)}s"
        except Exception as e:
            logger.info("Harness %s probe failed: %r", self.info.id, e)
            self.status = "unauthenticated" if is_auth_error(e) else "error"
            self.status_message = error_text(e)

    async def _run_agent_auth(self, method_id: str, opener_env: dict[str, str]) -> None:
        try:
            engine = await self._acp_engine(opener_env)
            self._auth_engine = engine
            try:
                await asyncio.wait_for(engine.authenticate(method_id), timeout=_AUTH_TIMEOUT)
            finally:
                self._auth_engine = None
                await engine.close()
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            self.status, self.status_message = "unauthenticated", f"Login didn't finish within {int(_AUTH_TIMEOUT)}s"
        except Exception as e:
            logger.info("Harness %s authenticate(%s) failed: %r", self.info.id, method_id, e)
            self.status, self.status_message = "unauthenticated", error_text(e)
        else:
            self.check()
        finally:
            self._auth_task = None
            await self._stop_url_opener()

    async def _acp_engine(self, extra_env: dict[str, str] | None = None):
        from agent.infra.engines.agent.acp.acp import AcpAgentEngine
        command, env = await acp_registry.resolve_command(self.info.id)
        # Same env precedence as AgentSession: the registry's own env wins.
        return AcpAgentEngine(command=command, cwd=_probe_cwd(), env={**self._launch_env(), **env, **(extra_env or {})})

    async def _probe_acp(self) -> None:
        engine = await self._acp_engine()
        try:
            try:
                await engine.start()
            finally:
                # initialize succeeded even if session/new then failed: keep its auth methods.
                methods = [auth_method(m) for m in engine.auth_methods]
                self.auth_methods = [m for m, _ in methods]
                self._terminal_auth = {m.id: t for m, t in methods if t is not None}
                self._sync_default_auth()
            opts = await engine.options()
            self.models, self.efforts = opts.models, opts.efforts
            self.current_model = opts.current_model
            self.status, self.status_message = "ready", None
        finally:
            await engine.close()

    async def _open_auth_terminal(self, cmd: list[str], extra_env: dict[str, str]) -> None:
        await self._end_auth()
        self._cancel_probe()
        env = {**os.environ, "TERM": "xterm-256color", **self._launch_env(), **extra_env}
        if settings.AGENT_USER:
            env.setdefault("HOME", "/home/mrgr")  # same HOME the agent runs with, so the login sticks
        url_env = await self._start_url_opener(env.get("PATH"))
        env.update(url_env)
        shell = " ".join(cmd)  # what the terminal shows (also when jailed)
        if jail_engines.enabled():
            # Same jail layout as the agent itself (same HOME), so the login sticks. The login
            # browser's localhost (OAuth callback) points at this jail.
            home = env.get("HOME")
            self._auth_jail_id = f"login-{uuid.uuid4().hex[:12]}"
            spec = jail_engines.JailSpec(
                jail_id=self._auth_jail_id, role="login", cwd=_probe_cwd(), argv=cmd,
                # Allowlisted env: base vars + the harness's own, the login's and the URL opener's.
                env=jail_env(env, keep={"TERM", *self._launch_env(), *extra_env, *url_env}),
                home=home if home and home.startswith(settings.AGENT_HOMES_ROOT) else None,
                opener_dir=url_opener.opener_dir() or None, tty=True,
                label=f"{self.info.id}-login",
            )
            cmd = jail_run.command(spec)  # values reach it through `env` below, not argv
        self.auth_terminal = TerminalSession(
            id=str(uuid.uuid4()), shell=shell, rows=24, cols=100,
            name=f"{self.info.name or self.info.id} login", cwd=_probe_cwd(), cmd=cmd, env=env,
        )
        self.status, self.status_message = "authenticating", None
        self.create_task(self._reprobe_after(self.auth_terminal), name=f"harness-auth:{self.info.id}")

    async def _open_auth_url(self, url: str) -> None:
        async with self._browser_lock:
            if self._opener_token is None:
                return  # flow ended while the request was in flight
            if self.auth_browser is not None and self.auth_browser.is_alive:
                await self._attach_auth_browser()
                await self.auth_browser.navigate(url)
                return
            await self._close_auth_browser()
            self.auth_browser = await BrowserSession.open(
                url, name=f"{self.info.name or self.info.id} login", width=self._auth_size[0], height=self._auth_size[1])
            await self._attach_auth_browser()

    async def _reprobe_after(self, terminal: TerminalSession) -> None:
        await terminal._wait_closed()
        if self.auth_terminal is terminal:
            await self._stop_url_opener()
            self.check()

    async def _stop_url_opener(self) -> None:
        # The browser goes too: it holds the login's cookies, and the callback server is gone.
        url_opener.unregister(self._opener_token)
        self._opener_token = None
        await self._close_auth_browser()

    async def _attach_auth_browser(self) -> None:
        """The OAuth callback is served on localhost by the login CLI/agent, inside its jail."""
        jail = getattr(self, "_auth_jail_id", None) or getattr(getattr(self, "_auth_engine", None), "jail_id", None)
        if jail and self.auth_browser is not None:
            await self.auth_browser.attach_jail(jail, "the login")

    async def _close_auth_browser(self) -> None:
        browser, self.auth_browser = self.auth_browser, None
        if browser is not None:
            await browser._close()

    async def _end_auth(self) -> None:
        self._auth_jail_id = None
        task, self._auth_task = self._auth_task, None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except BaseException:
                pass
        terminal, self.auth_terminal = self.auth_terminal, None
        if terminal is not None:
            await terminal.cancel_tasks()
        await self._stop_url_opener()

    def _cancel_probe(self) -> None:
        if self._probe_task and not self._probe_task.done():
            self._probe_task.cancel()

    async def _persist_env(self) -> None:
        if self._vault is None:
            return
        path = env_path(self.info.id)
        await self._vault.write_file(path, format_env(self._env))
        # Plain-text credentials: owner-only, like the vault's own key file.
        await asyncio.to_thread(os.chmod, os.path.join(self._vault.cwd, path), 0o600)
