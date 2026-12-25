"""
``fence``: jails built with Fence (https://github.com/fencesandbox/fence): bubblewrap (mount,
PID and network namespaces), seccomp, Landlock, and host-side HTTP/SOCKS proxies. No root
launcher: Fence runs as mrgr, as a child of this process, and the sandbox dies with it
(bwrap --die-with-parent).

Layout per jail, under MRGR_JAIL_RUN_ROOT (default /tmp/mrgr-jails, 0700, never mounted itself):

    <jail_id>.json        Fence settings (host side only)
    <jail_id>.spec.json   the spec without env, for sibling "enter" shells
    <jail_id>/            the jail's runtime dir, the only part mounted (read-write) into the jail:
        ports.sock        in-jail port helper (connect_port)
        rpc.sock          the session's CLI RPC socket (served by mrgr-agent)

Browser jails (role ``browser``) get their browser dir instead of a cwd/home: MRGR_FENCE_BROWSER_ROOT
(default /tmp/mrgr-browsers)/<id>, not under /run (denied, see DENY_READ). See
agent.infra.browser.jailed for the X11 and proxy plumbing.

bwrap needs unprivileged user namespaces: bubblewrap >= 0.12 can't run setuid (agent/Dockerfile).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import dataclasses
import logging
import shutil
import signal
import socket
import stat
import sys
import tempfile

from agent.infra.engines.jail.common import egress_proxy, port_helper
from agent.infra.engines.jail.common.spawn import spawn_on_fds, spawn_piped
from agent.infra.jail import client as nsjail_client
from agent.infra.jail import policy
from agent.infra.jail.env import CA_VARS
from agent.shared.interfaces.jail_engine import Capabilities, IJailEngine, JailError, JailSpec

logger = logging.getLogger(__name__)

FENCE = os.getenv("MRGR_FENCE", "/usr/local/bin/fence")
RUN_ROOT = os.getenv("MRGR_JAIL_RUN_ROOT", "/tmp/mrgr-jails")
BROWSER_ROOT = os.getenv("MRGR_FENCE_BROWSER_ROOT", "/tmp/mrgr-browsers")
_USER = os.getenv("MRGR_JAIL_USER", "mrgr")

# Fence's read base (defaultDenyRead) is fixed: /bin /sbin /usr /lib /lib64 /etc /sys /opt /run
# /usr/local, $HOME tooling dirs, fresh /proc /dev /tmp. Hide what in it must never be reachable:
# /run holds docker.sock (the jail keeps mrgr's `docker` group), the launcher socket and the
# other sessions' sockets; /opt/deploy the deploy tooling. Never a parent of a writable path:
# Fence applies denyRead after the writable binds, so that would hide them too.
DENY_READ = ("/run", "/var/run", "/sys", "/opt/deploy")
# Binaries the jail must not run: docker is host root. git and jj may run; repository metadata
# stays read-only (denyWrite), so repository writes still go through mrgr-agent.
DENY_COMMANDS = ("docker",)
REPO_METADATA = (".git", ".jj")


def _jail_dir(jail_id: str) -> str:
    return os.path.join(RUN_ROOT, jail_id)


def _ensure_root() -> None:
    os.makedirs(RUN_ROOT, mode=0o700, exist_ok=True)
    os.chmod(RUN_ROOT, 0o700)


# The namespaces Fence gives an agent's jail. --unshare-net must be in it: where only that fails,
# Fence starts the jail without a network namespace instead of reporting it.
_TRIAL = ("--die-with-parent", "--unshare-net", "--unshare-pid", "--ro-bind", "/", "/",
          "--dev", "/dev", "--proc", "/proc", "--", "/bin/true")
_TRIAL_TIMEOUT = 10.0  # a loaded host is slow, not blocked


async def _bwrap_usable() -> str | None:
    """Starts bwrap once (for up to _TRIAL_TIMEOUT); None if that works, else the reason."""
    path = shutil.which("bwrap")
    if not path:
        return "bubblewrap is missing in this image. Update the agent image."
    with tempfile.TemporaryFile() as err:
        try:
            proc = await asyncio.create_subprocess_exec(
                path, *_TRIAL, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
                stderr=err, start_new_session=True)
        except OSError as e:
            return f"bubblewrap can't start here: {e.strerror}"
        try:
            async with asyncio.timeout(_TRIAL_TIMEOUT):
                code = await proc.wait()
        except TimeoutError:
            return f"The test start of bubblewrap took too long (over {_TRIAL_TIMEOUT:.0f} seconds). Try again."
        finally:
            if proc.returncode is None:  # too long, or cancelled
                with contextlib.suppress(ProcessLookupError):  # ended just now
                    os.killpg(proc.pid, signal.SIGKILL)
                await proc.wait()
        if code == 0:
            return None
        err.seek(0)
        lines = err.read().decode(errors="replace").strip().splitlines()
    line = lines[-1] if lines else f"exit code {code}"
    logger.warning("bwrap test start failed: %s", line)
    return await asyncio.to_thread(_bwrap_reason, path, line)


def _bwrap_reason(path: str, line: str) -> str:
    """What to do about a failed start of bwrap, which ended with ``line`` on stderr."""
    nsjail = ", or choose nsjail." if nsjail_client.available() else "."
    if os.stat(path).st_mode & stat.S_ISUID:
        return ("bubblewrap in this image has the setuid bit and refuses to start. "
                f"Update the agent image{nsjail}")
    if _sysctl("user/max_user_namespaces") == "0":
        return ("This host allows no user namespaces. On the host, set user.max_user_namespaces "
                f"above 0{nsjail}")
    if _sysctl("kernel/unprivileged_userns_clone") == "0":
        return ("This host blocks user namespaces. On the host, set "
                f"kernel.unprivileged_userns_clone=1{nsjail}")
    if "No permissions to create" in line:
        return "The container may not create namespaces. Run it with --privileged."
    if _sysctl("kernel/apparmor_restrict_unprivileged_userns") == "1":
        return ("This host blocks user namespaces. On the host, set "
                f"kernel.apparmor_restrict_unprivileged_userns=0{nsjail}")
    return f"bubblewrap can't start here: {line.removeprefix('bwrap: ')[:200]}"


def _sysctl(name: str) -> str | None:
    try:
        with open(f"/proc/sys/{name}") as f:
            return f.read().strip()
    except OSError:
        return None


def _with_aliases(paths) -> list[str]:
    """``paths`` plus their usr-merge aliases: Fence binds /bin, /sbin, /lib, /lib64 (symlinks to
    /usr/...) as separate mounts, so a mask on /usr/bin/git doesn't cover /bin/git."""
    out: list[str] = []
    for p in paths:
        out.append(p)
        for top in ("/bin", "/sbin", "/lib", "/lib64"):
            if os.path.islink(top):
                real = os.path.realpath(top)
                if p.startswith(real + "/"):
                    out.append(top + p[len(real):])
    return list(dict.fromkeys(out))


def render_settings(spec: JailSpec, roots: policy.Roots, *, upstream_port: int) -> dict:
    """The Fence settings for ``spec`` (validated by agent.infra.jail.policy first)."""
    jdir = _jail_dir(spec.jail_id)
    write = [spec.cwd, jdir]
    read: list[str] = []
    if spec.browser_dir:
        # Browsers: only their own dir (profile, home, x11/, proxy.sock); no caches, no ACP cache.
        write = list(dict.fromkeys([spec.browser_dir, spec.cwd, jdir]))
    else:
        if spec.home:
            write.append(spec.home)
        if spec.opener_dir:
            write.append(spec.opener_dir)
        for rel in roots.caches:  # shared package caches (no credentials)
            p = os.path.join(roots.user_home, rel)
            if os.path.isdir(p):
                write.append(p)
        read = [p for p in roots.ro_extra if os.path.isdir(p)]
    # Paths in the home the agent mustn't see (team members: its own memory). Fence replaces a
    # denied folder by an empty tmpfs and a denied file by /dev/null (both on top of the home).
    hidden = [p for p in spec.hidden if spec.home and not spec.browser_dir and os.path.lexists(p)]
    deny_write = [os.path.join(spec.cwd, n) for n in REPO_METADATA
                  if os.path.lexists(os.path.join(spec.cwd, n))]
    if spec.browser_dir and policy.browser_net_open():
        # Open browser network (MRGR_BROWSER_NET): the "*" wildcard makes Fence skip
        # --unshare-net, so the jail has the pod's network: UDP (WebRTC), private addresses (the
        # stack's mediamtx), and the pod's loopback too. Browser ports are picked per jail
        # (agent.infra.browser.jailed), since all such jails share that loopback.
        network = {"allowedDomains": ["*"], "allowLocalBinding": True, "allowLocalOutbound": True}
    else:
        network = {
            # Every domain, but only through our egress proxy (refuses non-public addresses).
            "allowedDomains": [],
            "defaultAction": "proxy",
            "upstreamProxy": f"http://127.0.0.1:{upstream_port}",
            "allowLocalBinding": True,     # dev servers bind the jail's own loopback
            "allowLocalOutbound": False,   # never the pod's loopback
        }
    return {
        "network": network,
        "filesystem": {
            "defaultDenyRead": True,       # not strictDenyRead: broken on usr-merged images
            "allowRead": read,
            # Plus the same binaries nsjail masks (docker): command.deny only masks the first
            # match on PATH, so another copy elsewhere on PATH would still run.
            "denyRead": [p for p in _with_aliases((*DENY_READ, *roots.masked, *roots.masked_dirs))
                         if os.path.lexists(p)] + hidden,
            "allowWrite": write,
            "denyWrite": deny_write,
        },
        "devices": {"mode": "minimal"},
        "command": {"deny": list(DENY_COMMANDS)},
        "allowPty": bool(spec.tty),
    }


class FenceEngine(IJailEngine):
    name = "fence"
    capabilities = Capabilities(
        isolated=True, fs_model="allowlist", domain_allowlist=True, private_range_block=True,
        per_path_sockets=False, port_access=True, enter="sibling", pid_isolation=True, browsers=True,
    )

    @classmethod
    async def probe(cls) -> str | None:
        if not os.access(FENCE, os.X_OK):
            return "fence is missing in this image. Update the agent image."
        if not shutil.which("socat"):
            return "socat is missing in this image. Update the agent image."
        return await _bwrap_usable()

    def browser_root(self) -> str:
        return BROWSER_ROOT

    def rpc_paths(self, spec: JailSpec):
        path = os.path.join(self._prepare_dir(spec.jail_id), "rpc.sock")
        return path, f"unix:{path}"  # same path inside the jail (the runtime dir is bind-mounted)

    async def spawn(self, spec: JailSpec, *, limit: int = 2 ** 16):
        argv, env = await self._command(spec)
        try:
            return await spawn_piped(spec.jail_id, argv, cwd=spec.cwd, env=env, limit=limit,
                                     cleanup=self._cleanup(spec.jail_id))
        except BaseException:
            self._cleanup(spec.jail_id)()
            raise

    async def run_with_fds(self, spec: JailSpec, fds: tuple[int, int, int]):
        argv, env = await self._command(spec)
        try:
            return await spawn_on_fds(spec.jail_id, argv, fds, cwd=spec.cwd, env=env,
                                      cleanup=self._cleanup(spec.jail_id))
        except BaseException:
            self._cleanup(spec.jail_id)()
            raise

    async def enter(self, jail_id: str, fds: tuple[int, int, int], label: str):
        """A *sibling* jail with the same files and home as ``jail_id``: not its processes
        or localhost. Fixed env and no rc files, so nothing the agent wrote runs in it."""
        try:
            with open(os.path.join(RUN_ROOT, f"{jail_id}.spec.json")) as f:
                meta = json.load(f)
        except (OSError, ValueError):
            raise JailError("no such jail (is the session's agent running?)") from None
        import uuid
        tag = "".join(c for c in (label or "") if c.isalnum() or c in "-_.")[:40]
        home = meta.get("home") or meta["cwd"]
        spec = JailSpec(
            jail_id=f"enter-{uuid.uuid4().hex[:12]}", role="enter", cwd=meta["cwd"], home=meta.get("home"),
            hidden=list(meta.get("hidden") or []),  # it sees what the agent sees
            argv=["/bin/bash", "--norc", "--noprofile", "-i"], tty=True, label=label,
            env={"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME": home,
                 "TERM": "xterm-256color", "LANG": "C.UTF-8",
                 "PS1": f"(files of {tag or 'jail'}) \\w\\$ ",
                 # the agent's own jail gets these too (agent.infra.jail.env)
                 **{k: os.environ[k] for k in CA_VARS if os.environ.get(k)}},
        )
        return await self.run_with_fds(spec, fds)

    # ── ports ────────────────────────────────────────────────────────────────

    def owns(self, jail_id: str) -> bool:
        return os.path.exists(os.path.join(RUN_ROOT, f"{jail_id}.json"))

    async def connect_port(self, jail_id: str, port: int) -> socket.socket:
        path = os.path.join(_jail_dir(jail_id), "ports.sock")
        loop = asyncio.get_running_loop()
        for _ in range(50):  # the helper may still be starting
            if os.path.exists(path):
                break
            await asyncio.sleep(0.1)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.setblocking(False)
        try:
            await loop.sock_connect(s, path)
            await loop.sock_sendall(s, f"{int(port)}\n".encode())
            line = b""
            while not line.endswith(b"\n") and len(line) < 512:
                chunk = await asyncio.wait_for(loop.sock_recv(s, 1), 10)
                if not chunk:
                    break
                line += chunk
        except (OSError, asyncio.TimeoutError) as e:
            s.close()
            raise JailError(f"can't reach the jail's port helper: {e}") from None
        if line != b"OK\n":
            s.close()
            raise JailError(line.decode(errors="replace").removeprefix("ERR ").strip() or "connect failed")
        return s

    def cleanup_stale(self) -> None:
        shutil.rmtree(RUN_ROOT, ignore_errors=True)
        shutil.rmtree(BROWSER_ROOT, ignore_errors=True)

    # ── spawning ─────────────────────────────────────────────────────────────

    def _prepare_dir(self, jail_id: str) -> str:
        _ensure_root()
        d = _jail_dir(jail_id)
        os.makedirs(d, mode=0o700, exist_ok=True)
        return d

    async def _command(self, spec: JailSpec) -> tuple[list[str], dict[str, str]]:
        roots = dataclasses.replace(policy.roots_from_env(_USER), browser_root=BROWSER_ROOT)
        try:
            policy.parse({
                "jail_id": spec.jail_id, "cwd": spec.cwd, "home": spec.home, "argv": spec.argv,
                "env": spec.env, "opener_dir": spec.opener_dir, "tty": spec.tty,
                "browser_dir": spec.browser_dir, "hidden": spec.hidden,
            }, roots)
        except policy.PolicyError as e:
            raise JailError(str(e)) from None
        jdir = self._prepare_dir(spec.jail_id)
        settings = render_settings(spec, roots, upstream_port=await egress_proxy.ensure())
        cfg = os.path.join(RUN_ROOT, f"{spec.jail_id}.json")
        _write_private(cfg, json.dumps(settings, indent=1))
        meta = {"jail_id": spec.jail_id, "role": spec.role, "cwd": spec.cwd, "home": spec.home,
                "opener_dir": spec.opener_dir, "label": spec.label, "hidden": list(spec.hidden)}
        _write_private(os.path.join(RUN_ROOT, f"{spec.jail_id}.spec.json"), json.dumps(meta))
        helper = os.path.abspath(port_helper.__file__)
        argv = [FENCE, "--settings", cfg, "--",
                sys.executable, "-I", helper, os.path.join(jdir, "ports.sock"), "--", *spec.argv]
        # Fence exposes the $HOME tooling dirs of its caller: make that the agent's own home.
        env = {**spec.env, "HOME": spec.home or spec.env.get("HOME") or jdir}
        return argv, env

    def _cleanup(self, jail_id: str):
        def run() -> None:
            shutil.rmtree(_jail_dir(jail_id), ignore_errors=True)
            for suffix in (".json", ".spec.json"):
                try:
                    os.unlink(os.path.join(RUN_ROOT, jail_id + suffix))
                except FileNotFoundError:
                    pass
        return run


def _write_private(path: str, data: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(data)
