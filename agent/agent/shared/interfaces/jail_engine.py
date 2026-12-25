"""
Jail engines: how agent processes (and their logins, probes, inspection shells) are isolated.

Organised like the repository and deployment engines: this interface, implementations in
``agent/infra/engines/jail/<name>/``, selection in ``agent/infra/engines/jail/__init__.py``
(``MRGR_JAIL_ENGINE``).

A ``JailSpec`` says *what* mrgr wants (cwd, home, env, which mrgr sockets the jail needs). It
names no backend flags; each engine renders it in its own way and reports what it guarantees in
``Capabilities``.
"""

from __future__ import annotations

import asyncio
import json
import socket
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import ClassVar, Protocol


class JailError(RuntimeError):
    """A jail couldn't be started or reached; the message is safe to show to the user."""


@dataclass
class JailSpec:
    jail_id: str
    role: str                          # agent | probe | login | enter | browser
    cwd: str
    argv: list[str]
    env: dict[str, str]
    home: str | None = None            # the agent's HOME (its logins); read-write
    session_id: str | None = None      # agent session the CLI RPC socket serves
    rpc_socket: str | None = None      # host path of that socket (set after rpc_paths())
    opener_dir: str | None = None      # url_opener dir (socket + xdg-open shims); read-write
    browser_dir: str | None = None     # browser jails: the browser's dir (under browser_root())
    tty: bool = False                  # stdio is a pty (login terminal, enter shell)
    # Paths in `home` the jail doesn't show (team members: the agent's own memory): a folder is
    # replaced by an empty one that lives as long as the jail, a file by an empty read-only file.
    hidden: list[str] = field(default_factory=list)
    label: str = ""
    extra: dict = field(default_factory=dict)  # must stay JSON-serialisable (to_json)

    def to_json(self) -> str:
        """The spec as one string, e.g. for a command line (agent.infra.jail.run).

        ``env`` goes as variable *names* only: argv is readable by every process in the pod (and the
        terminal shows its command), while the values (keys, tokens) travel in the receiving
        process's environment, which only the same user can read. See ``from_json``.
        """
        data = asdict(self)
        data["env"] = sorted(self.env)
        return json.dumps(data, separators=(",", ":"))

    @classmethod
    def from_json(cls, text: str, environ: Mapping[str, str]) -> "JailSpec":
        """The spec ``to_json`` wrote; env values are taken from ``environ`` (names it lacks are dropped)."""
        data = json.loads(text)
        names = data.pop("env", None) or []
        known = cls.__dataclass_fields__
        unknown = set(data) - set(known)
        if unknown:
            raise ValueError(f"unknown JailSpec fields: {', '.join(sorted(unknown))}")
        return cls(**data, env={k: environ[k] for k in names if k in environ})


@dataclass(frozen=True)
class Capabilities:
    isolated: bool                 # False: runs unjailed (the `none` engine)
    fs_model: str                  # "allowlist" | "denylist" | "none"
    domain_allowlist: bool         # egress can be limited by domain
    private_range_block: bool      # private/cluster/metadata addresses unreachable
    per_path_sockets: bool         # only the listed unix sockets are reachable
    port_access: bool              # connect_port() into the jail's own localhost
    enter: str                     # "same-jail" | "sibling" | "none"
    pid_isolation: bool
    browsers: bool                 # can run the browser jails (Xvfb + Chromium)


class JailHandle(Protocol):
    """Process-like (the subset of asyncio.subprocess.Process the callers use)."""

    jail_id: str
    pid: int
    cgroup: str | None
    returncode: int | None
    stderr: asyncio.StreamReader | None

    async def wait(self) -> int: ...
    def send_signal(self, sig: int) -> None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...
    def close(self) -> None: ...


class IJailEngine(ABC):
    name: ClassVar[str]
    capabilities: ClassVar[Capabilities]

    @classmethod
    @abstractmethod
    async def probe(cls) -> str | None:
        """None if the engine can run here, else the reason it can't (for the user: what is wrong and
        what helps). May take some seconds: call it through agent.infra.engines.jail.check()."""

    def rpc_paths(self, spec: JailSpec) -> tuple[str | None, str] | None:
        """Where the session's CLI RPC socket goes: (host path or None for the default dir, the
        ``MRGR_RPC_URL`` seen inside the jail). None: the engine gives jails no RPC socket."""
        return None

    @abstractmethod
    async def spawn(self, spec: JailSpec, *, limit: int = 2 ** 16
                    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter, JailHandle]:
        """Start ``spec.argv`` with piped stdio; returns (stdout, stdin, handle)."""

    @abstractmethod
    async def run_with_fds(self, spec: JailSpec, fds: tuple[int, int, int]) -> JailHandle:
        """Start ``spec.argv`` on the given stdio fds (a terminal's pty)."""

    async def enter(self, jail_id: str, fds: tuple[int, int, int], label: str) -> JailHandle:
        """An interactive shell for inspecting the running jail ``jail_id``."""
        raise JailError(f"the {self.name} engine can't open a shell for a running jail")

    async def connect_port(self, jail_id: str, port: int) -> socket.socket:
        """A connected, non-blocking socket to 127.0.0.1:<port> inside the jail."""
        raise JailError(f"the {self.name} engine can't reach ports inside a jail")

    def browser_root(self) -> str:
        """Where browser dirs go (``JailSpec.browser_dir`` must be directly under it)."""
        return "/run/mrgr/browser"

    def owns(self, jail_id: str) -> bool:
        """Whether ``jail_id`` is a jail of this engine (connect_port/enter dispatch)."""
        return False

    def cleanup_stale(self) -> None:
        """Leftovers of a previous mrgr-agent (called once at startup)."""
