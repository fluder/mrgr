"""
Jail policy: validates a launch request from mrgr-agent and builds the nsjail command line.

Runs inside the root launcher (``mrgr-jaild``), so this is the security boundary. A request never
contains raw nsjail arguments. It names a cwd, an agent home, the command, its env and a few
known sockets, and every path is checked against fixed roots. The read-only system mounts, the uid
(that of ``mrgr``), dropped capabilities, no_new_privs and the seccomp policy are fixed here.
Callers are already ``mrgr``, who can get host root through docker.sock, so this guards against
mistakes and keeps the jail's contents tight, not against a hostile mrgr-agent.

Pure functions only (no I/O besides path resolution), so it can be unit-tested anywhere.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from agent.infra.cpu import is_arm64

_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_MAX_ARGS = 256
_MAX_ARG_LEN = 64 * 1024
_MAX_ENV = 256

# Syscalls nothing in an agent jail needs, most of them common kernel-exploit entry points.
# Errno instead of kill, so a probing tool fails cleanly.
SECCOMP_POLICY = (
    "ERRNO(1) { kexec_load, kexec_file_load, init_module, finit_module, delete_module, "
    "bpf, perf_event_open, userfaultfd, keyctl, add_key, request_key, "
    # kafel's table predates the new mount API: the numbers (the same on x86_64 and arm64) of
    # open_tree, move_mount, fsopen, fsconfig, fsmount, fspick, mount_setattr.
    # (`umount` is kafel's name for umount2.)
    "mount, umount, pivot_root, SYSCALL[428], SYSCALL[429], SYSCALL[430], SYSCALL[431], SYSCALL[432], "
    "SYSCALL[433], SYSCALL[442], "
    "swapon, swapoff, reboot, settimeofday, clock_settime, adjtimex, acct, "
    "open_by_handle_at, name_to_handle_at, quotactl, lookup_dcookie, vhangup, "
    "iopl, ioperm, syslog, setns } DEFAULT ALLOW"
)
if is_arm64():
    # A name missing in kafel's arm64 table stops the whole policy from compiling: kexec_file_load and
    # umount2 exist there and go by their arm64 numbers, x86 port access (iopl, ioperm) doesn't exist.
    SECCOMP_POLICY = (SECCOMP_POLICY.replace("kexec_file_load", "SYSCALL[294]")
                      .replace("umount", "SYSCALL[39]").replace("iopl, ioperm, ", ""))


class PolicyError(ValueError):
    """The request is not allowed; the message is safe to return to the caller."""


@dataclass(frozen=True)
class Roots:
    """Fixed locations the policy checks against (from the launcher's own environment)."""
    user_uid: int                      # mrgr
    user_gid: int
    user_home: str                     # /home/mrgr
    agent_homes: str                   # /home/mrgr/.mrgr/agents
    cwd_roots: tuple[str, ...]         # e.g. /workspace, /mrgr
    cwd_denied: tuple[str, ...]        # secrets under the cwd roots (deployments, local_storage)
    cwd_exceptions: tuple[str, ...] = ()    # allowed even inside cwd_protected_ro (harness probe dir)
    cwd_protected_ro: tuple[str, ...] = ()  # never mounted rw otherwise (the ACP binary cache)
    ro_extra: tuple[str, ...] = ()     # e.g. the ACP cache (downloaded agent binaries)
    # Managed repositories: <managed_root>/<repo>/sessions/<branch slug>/<session id> is an agent
    # session's own workspace, <managed_root>/<repo>/tasks/<worktree id> a team task's (its
    # holder's doer works there); that one dir may be mounted although managed_root is denied.
    managed_root: str | None = None
    rpc_dir: str = "/run/mrgr/rpc"
    browser_root: str = "/run/mrgr/browser"
    opener_prefix: str = "/tmp/mrgr-open-"
    system_ro: tuple[str, ...] = ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc", "/opt")
    # Binaries hidden in jails (bound over with /dev/null): docker is host root. git and jj may run;
    # repository metadata stays read-only (see REPO_METADATA), so they can read history but not
    # write it: repository writes go through mrgr-agent.
    masked: tuple[str, ...] = ("/usr/bin/docker",)
    masked_dirs: tuple[str, ...] = ()
    # Shared package caches (no credentials); rw so npx/uvx can fill them.
    caches: tuple[str, ...] = (".npm", ".cache/uv", ".local/share/uv/python")


def browser_net_open() -> bool:
    """``MRGR_BROWSER_NET`` = ``open`` (default) | ``strict``: the network of *browser* jails.

    open: any traffic, UDP and private addresses included (WebRTC media, the stack's own mediamtx).
    Fence then gives the jail the pod's network (no network namespace); nsjail lets browser jails
    past its private-range drop. strict: proxied public HTTP(S) only (Fence) / no private ranges
    (nsjail). Agent, login and enter jails are always strict. Unknown values mean strict."""
    return (os.getenv("MRGR_BROWSER_NET") or "open").strip().lower() == "open"


def roots_from_env(user: str = "mrgr") -> Roots:
    """The fixed roots from the environment, shared by the nsjail launcher and the Fence engine
    (one source of truth for what a jail may never see: deployments, local storage, sessions,
    the vault)."""
    import pwd
    pw = pwd.getpwnam(user)
    data = os.getenv("MRGR_DATA_ROOT", "/mrgr")
    acp_cache = os.getenv("MRGR_ACP_CACHE_ROOT") or os.path.join(data, "acp")
    denied = [
        os.getenv("MRGR_DEPLOYMENTS_PATH") or os.path.join(data, "deployments"),
        os.getenv("MRGR_LOCAL_STORAGE_FOLDER") or os.path.join(data, "local_storage"),
        os.getenv("MRGR_AGENT_SESSIONS_PATH") or os.path.join(data, "agent_sessions"),
        os.path.join(os.getenv("MRGR_ROOT_FOLDER", "/workspace"), ".mrgr-vault"),
    ]
    return Roots(
        user_uid=pw.pw_uid, user_gid=pw.pw_gid, user_home=pw.pw_dir,
        agent_homes=os.getenv("MRGR_AGENT_HOMES_ROOT") or os.path.join(pw.pw_dir, ".mrgr", "agents"),
        cwd_roots=(os.getenv("MRGR_ROOT_FOLDER", "/workspace"), data),
        cwd_denied=tuple(os.path.realpath(d) for d in denied),
        cwd_exceptions=(os.path.realpath(os.path.join(acp_cache, "probe")),),
        cwd_protected_ro=(os.path.realpath(acp_cache),),
        ro_extra=(acp_cache,),
        managed_root=os.getenv("MRGR_LOCAL_STORAGE_FOLDER") or os.path.join(data, "local_storage"),
    )


@dataclass
class Request:
    jail_id: str
    cwd: str
    home: str | None
    argv: list[str]
    env: dict[str, str]
    rpc_socket: str | None = None
    opener_dir: str | None = None      # url_opener dir (login terminals): socket + xdg-open shim
    tty: bool = False                  # stdio is a pty (login terminal): keep the session
    browser_dir: str | None = None     # browser jails: profile, X socket dir (x11/), proxy socket
    extra_rw: list[str] = field(default_factory=list)
    hidden: list[str] = field(default_factory=list)  # in home: an empty folder / file instead


def _real(path: str) -> str:
    if not isinstance(path, str) or not os.path.isabs(path) or "\0" in path:
        raise PolicyError(f"not an absolute path: {path!r}")
    return os.path.realpath(path)


def _under(path: str, root: str) -> bool:
    root = root.rstrip("/") or "/"
    return path == root or path.startswith(root + "/")


def session_workspace(path: str, roots: Roots) -> str | None:
    """The managed-repo session workspace ``path`` is in (or is), else None. ``path`` is a realpath."""
    if not roots.managed_root:
        return None
    root = os.path.realpath(roots.managed_root)
    if not _under(path, root) or path == root:
        return None
    parts = os.path.relpath(path, root).split("/")
    if len(parts) >= 3 and parts[1] == "tasks":
        repo, _tasks, wt = parts[:3]
        if not (_SAFE_ID.match(repo) and _SAFE_ID.match(wt)):
            return None
        return os.path.join(root, *parts[:3])
    if len(parts) < 4 or parts[1] != "sessions":
        return None
    repo, _sessions, slug, sid = parts[:4]
    if not (_SAFE_ID.match(repo) and _SAFE_ID.match(sid)) or not slug or slug.startswith("."):
        return None
    return os.path.join(root, *parts[:4])


def _check_rw(path: str, roots: Roots, what: str) -> None:
    """A path that will be mounted read-write must not overlap secrets or shared binaries."""
    denied = roots.cwd_denied
    if session_workspace(path, roots):
        # Inside one session's workspace: the rest of managed_root (repo store, other sessions,
        # state) stays denied because only this subtree is mounted.
        managed = os.path.realpath(roots.managed_root or "")
        denied = tuple(d for d in denied if d != managed)
    if any(_under(path, d) or _under(d, path) for d in denied):
        raise PolicyError(f"{what} overlaps a protected directory: {path}")
    if any(_under(path, e) for e in roots.cwd_exceptions):
        return
    if any(_under(path, d) or _under(d, path) for d in roots.cwd_protected_ro):
        raise PolicyError(f"{what} overlaps a read-only directory: {path}")


def parse(raw: dict, roots: Roots) -> Request:
    """Validate a request dict; raises PolicyError."""
    if not isinstance(raw, dict):
        raise PolicyError("request must be an object")
    jail_id = raw.get("jail_id")
    if not isinstance(jail_id, str) or not _SAFE_ID.match(jail_id):
        raise PolicyError("invalid jail_id")

    browser_dir = raw.get("browser_dir")
    if browser_dir is not None:
        browser_dir = _real(browser_dir)
        broot = os.path.realpath(roots.browser_root)
        if os.path.dirname(browser_dir) != broot or not _SAFE_ID.match(os.path.basename(browser_dir)) \
                or not os.path.isdir(browser_dir):
            raise PolicyError(f"browser_dir must be a directory directly under {broot}")

    cwd = _real(raw.get("cwd"))
    if not os.path.isdir(cwd):
        raise PolicyError(f"cwd is not a directory: {cwd}")
    if browser_dir is None or cwd != browser_dir:
        if not any(_under(cwd, r) and cwd != os.path.realpath(r) for r in roots.cwd_roots):
            raise PolicyError(f"cwd outside the allowed roots: {cwd}")
        _check_rw(cwd, roots, "cwd")

    home = raw.get("home")
    if home is not None:
        home = _real(home)
        agent_homes = os.path.realpath(roots.agent_homes)
        if os.path.dirname(home) != agent_homes or not _SAFE_ID.match(os.path.basename(home)):
            raise PolicyError(f"home must be an agent home under {agent_homes}: {home}")
        if not os.path.isdir(home):
            raise PolicyError(f"home is not a directory: {home}")

    argv = raw.get("argv")
    if (not isinstance(argv, list) or not argv or len(argv) > _MAX_ARGS
            or not all(isinstance(a, str) and "\0" not in a and len(a) <= _MAX_ARG_LEN for a in argv)):
        raise PolicyError("invalid argv")
    if not os.path.isabs(argv[0]):
        raise PolicyError("argv[0] must be an absolute path")

    env = raw.get("env") or {}
    if not isinstance(env, dict) or len(env) > _MAX_ENV:
        raise PolicyError("invalid env")
    for k, v in env.items():
        if not isinstance(k, str) or not _ENV_NAME.match(k) or not isinstance(v, str) or "\0" in v:
            raise PolicyError(f"invalid env entry {k!r}")

    rpc = raw.get("rpc_socket")
    if rpc is not None:
        rpc = _real(rpc)
        if os.path.dirname(rpc) != os.path.realpath(roots.rpc_dir) or not rpc.endswith(".sock"):
            raise PolicyError("rpc_socket must be a socket in the rpc dir")

    opener = raw.get("opener_dir")
    if opener is not None:
        opener = _real(opener)
        if not opener.startswith(roots.opener_prefix) or "/" in opener[len(roots.opener_prefix):]:
            raise PolicyError("invalid opener_dir")

    extra_rw = []
    for p in raw.get("extra_rw") or []:
        rp = _real(p)
        if not any(_under(rp, r) and rp != os.path.realpath(r) for r in roots.cwd_roots):
            raise PolicyError(f"extra_rw outside the allowed roots: {rp}")
        _check_rw(rp, roots, "extra_rw")
        extra_rw.append(rp)

    hidden = []
    raw_hidden = raw.get("hidden") or []
    if not isinstance(raw_hidden, list) or len(raw_hidden) > 32:
        raise PolicyError("invalid hidden")
    for p in raw_hidden:
        if home is None:
            raise PolicyError("hidden needs a home")
        if not isinstance(p, str) or not os.path.isabs(p) or "\0" in p or os.path.islink(p):
            raise PolicyError(f"invalid hidden path: {p!r}")
        rp = _real(p)
        if not _under(rp, home) or rp == home:
            raise PolicyError(f"hidden must be inside the home: {rp}")
        if not (os.path.isdir(rp) or os.path.isfile(rp)):
            raise PolicyError(f"hidden is not a file or folder: {rp}")
        hidden.append(rp)

    return Request(jail_id=jail_id, cwd=cwd, home=home, argv=list(argv), env=dict(env), rpc_socket=rpc,
                   opener_dir=opener, tty=bool(raw.get("tty")), extra_rw=extra_rw, browser_dir=browser_dir,
                   hidden=hidden)


JAIL_RPC_SOCKET = "/run/mrgr/rpc.sock"


# Repository metadata in a writable dir is mounted read-only on top: mrgr-agent runs git/jj on it
# outside the jail, so (although git/jj themselves may run in the jail) a writable .git/config (hooks, core.fsmonitor, …) or .jj/repo pointer would
# let the agent run code as mrgr or redirect mrgr-agent to another repository.
REPO_METADATA = (".git", ".jj")


def _repo_metadata_ro(path: str) -> list[str]:
    a: list[str] = []
    for name in REPO_METADATA:
        p = os.path.join(path, name)
        if os.path.lexists(p) and not os.path.islink(p):
            a += ["-R", p]
    return a


def nsjail_args(req: Request, roots: Roots, *, resolv_conf: str | None, hosts: str | None = None,
                hostname: str = "mrgr-jail") -> list[str]:
    """nsjail options (without the binary and without ``-- argv``)."""
    uid, gid = roots.user_uid, roots.user_gid
    a = [
        "-Mo", "--quiet",
        "--disable_clone_newnet",              # the launcher enters the jail's netns first
        "-u", f"{uid}:{uid}:1", "-g", f"{gid}:{gid}:1",
        "--hostname", hostname,
        "--cwd", req.cwd,
        "--disable_rlimits", "--time_limit", "0",
        "--seccomp_string", SECCOMP_POLICY,
    ]
    if req.tty:
        a.append("--skip_setsid")              # keep the pty as the controlling terminal
    # Order matters: later mounts go on top of earlier ones.
    for p in roots.system_ro:
        if os.path.islink(p):
            # usr-merged layout (/bin -> usr/bin): recreate the link, so masks on /usr apply to it.
            a += ["-s", f"{os.readlink(p)}:{p}"]
        elif os.path.exists(p):
            a += ["-R", p]
    if resolv_conf:
        a += ["-R", f"{resolv_conf}:/etc/resolv.conf"]
    if hosts:
        a += ["-R", f"{hosts}:/etc/hosts"]
    for p in roots.masked:
        if os.path.isfile(p):
            a += ["-R", f"/dev/null:{p}"]
    for p in roots.masked_dirs:
        if os.path.isdir(p):
            a += ["-m", f"none:{p}:tmpfs:ro,size=4k"]
    for p in roots.ro_extra if not req.browser_dir else ():  # the ACP cache: agents only
        if os.path.isdir(p):
            a += ["-R", p]
    a += ["-m", "none:/tmp:tmpfs:mode=1777", "-m", "none:/dev/shm:tmpfs:mode=1777",
          "-m", "none:/var/tmp:tmpfs:mode=1777", "-m", "none:/var/lib/xkb:tmpfs:mode=1777"]
    for dev in ("null", "zero", "full", "random", "urandom", "tty"):
        if os.path.exists(f"/dev/{dev}"):
            a += ["-B", f"/dev/{dev}"]
    for rel in roots.caches:
        p = os.path.join(roots.user_home, rel)
        if os.path.isdir(p):
            a += ["-B", p]
    if req.home:
        a += ["-B", req.home]
        for p in req.hidden:  # on top of the home
            if os.path.isdir(p):
                a += ["-m", f"none:{p}:tmpfs:mode=0777,size=268435456"]
            else:
                a += ["-R", f"/dev/null:{p}"]
    for p in req.extra_rw:
        a += ["-B", p]
        a += _repo_metadata_ro(p)
    if req.browser_dir:
        a += ["-B", req.browser_dir]
        x11 = os.path.join(req.browser_dir, "x11")
        if os.path.isdir(x11):
            a += ["-B", f"{x11}:/tmp/.X11-unix"]
    if req.cwd != req.browser_dir:
        a += ["-B", req.cwd]
        a += _repo_metadata_ro(req.cwd)
    if req.rpc_socket:
        a += ["-B", f"{req.rpc_socket}:{JAIL_RPC_SOCKET}"]
    if req.opener_dir:
        a += ["-B", req.opener_dir]
    for k, v in req.env.items():
        a += ["-E", f"{k}={v}"]
    return a
