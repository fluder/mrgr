"""
mrgr-jaild — the root launcher for agent jails (``python -m agent.infra.jail.daemon``, run by
supervisord as root).

Why root: on hosts that restrict unprivileged user namespaces (Ubuntu ≥ 23.10,
``kernel.apparmor_restrict_unprivileged_userns=1``) a non-root process can't build a jail. Root
can, without touching the host. The restriction stays on for everything inside the jails.

Protocol (Unix socket ``/run/mrgr/jaild.sock``, mode 0660 root:mrgr, peer uid checked):
one JSON object per line.

- ``{"op": "run", ...request}`` + 3 fds (stdin, stdout, stderr) via SCM_RIGHTS
  → ``{"ok": true, "jail_id", "cgroup", "pid"}``, later ``{"exit": <code>}``.
  The client may send ``{"signal": <n>}``. **Closing the connection kills the jail**, so jails
  never outlive the mrgr-agent that started them.
- ``{"op": "connect", "jail_id", "port"}`` → ``{"ok": true}`` + 1 fd: a TCP connection to
  127.0.0.1:<port> inside that jail (dev servers, browsers).
- ``{"op": "enter", "jail_id"}`` + 3 fds (a pty) → ``{"ok": true, "pid"}``, later ``{"exit": <code>}``:
  an interactive shell **inside a running jail** (its mount, PID, net, IPC, UTS, user and cgroup
  namespaces, and its cgroup) as uid 1000 with no capabilities and no_new_privs, for the user to
  inspect an agent's jail. It has no seccomp filter of its own. Closing the connection kills it.

The request is validated by agent.infra.jail.policy; nothing in it is passed to nsjail verbatim.
"""

from __future__ import annotations

import json
import logging
import os
import pwd
import re
import signal
import socket
import socketserver
import subprocess
import threading
import time

from agent.infra.jail import netns, policy

logger = logging.getLogger("agent.jaild")

SOCKET_PATH = os.getenv("MRGR_JAILD_SOCKET", "/run/mrgr/jaild.sock")
NSJAIL = os.getenv("MRGR_NSJAIL", "/usr/local/bin/nsjail")
_USER = os.getenv("MRGR_JAIL_USER", "mrgr")
_PIDS_MAX = os.getenv("MRGR_JAIL_PIDS_MAX", "4096")
_OOM_BOOST = 300
_KILL_GRACE = 3.0
_MAX_LINE = 1 << 20
_CLEAN_ENV = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"}


def _roots() -> policy.Roots:
    return policy.roots_from_env(_USER)


def _cgroup_root() -> str | None:
    root = os.getenv("MRGR_JAIL_CGROUP")
    return root if root and os.path.isdir(root) else None


def _write(path: str, value: str) -> None:
    with open(path, "w") as f:
        f.write(value)


class Jail:
    def __init__(self, req: policy.Request, roots: policy.Roots) -> None:
        self.req = req
        self.net = netns.JailNet(req.jail_id, open_net=bool(req.browser_dir) and policy.browser_net_open())
        self.cgroup: str | None = None
        self.proc: subprocess.Popen | None = None
        self.roots = roots

    def start(self, fds: list[int]) -> None:
        root = _cgroup_root()
        if root:
            self.cgroup = os.path.join(root, self.req.jail_id)
            os.makedirs(self.cgroup, exist_ok=True)
            _write(os.path.join(self.cgroup, "memory.oom.group"), "0")
            try:
                _write(os.path.join(self.cgroup, "pids.max"), _PIDS_MAX)
            except OSError:
                pass
        self.net.up()
        script = (
            ('echo $$ > "$0/cgroup.procs" || exit 112\n' if self.cgroup else "")
            + f'a=$(( $(cat /proc/self/oom_score_adj) + {_OOM_BOOST} )); [ "$a" -gt 1000 ] && a=1000\n'
            + 'echo "$a" > /proc/self/oom_score_adj || exit 111\n'
            + 'exec "$@"'
        )
        argv = [
            "/bin/sh", "-c", script, self.cgroup or "-",
            "nsenter", f"--net={self.net.path}", "--",
            NSJAIL, *policy.nsjail_args(self.req, self.roots, resolv_conf=self.net.resolv, hosts=self.net.hosts,
                                       hostname=netns.JAIL_HOSTNAME), "--", *self.req.argv,
        ]
        self.proc = subprocess.Popen(
            argv, stdin=fds[0], stdout=fds[1], stderr=fds[2], env=_CLEAN_ENV,
            close_fds=True, start_new_session=not self.req.tty, cwd="/",
            preexec_fn=_take_tty if self.req.tty else None,
        )

    def init_pid(self) -> int | None:
        """PID (in the pod) of the jail's first process: nsjail's only child."""
        if self.proc is None:
            return None
        try:
            with open(f"/proc/{self.proc.pid}/task/{self.proc.pid}/children") as f:
                kids = f.read().split()
        except OSError:
            return None
        return int(kids[0]) if kids else None

    def signal(self, sig: int) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.send_signal(sig)
            except OSError:
                pass

    def kill(self) -> None:
        """SIGTERM, then everything left in the cgroup gets SIGKILL."""
        if self.proc and self.proc.poll() is None:
            self.signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=_KILL_GRACE)
            except subprocess.TimeoutExpired:
                pass
        if self.cgroup:
            try:
                _write(os.path.join(self.cgroup, "cgroup.kill"), "1")
            except OSError:
                pass
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.kill()
                self.proc.wait(timeout=_KILL_GRACE)
            except (OSError, subprocess.TimeoutExpired):
                pass

    def cleanup(self) -> None:
        self.net.down()
        if self.cgroup:
            for _ in range(50):
                try:
                    os.rmdir(self.cgroup)
                    break
                except FileNotFoundError:
                    break
                except OSError:
                    try:
                        _write(os.path.join(self.cgroup, "cgroup.kill"), "1")
                    except OSError:
                        pass
                    time.sleep(0.1)


def _take_tty() -> None:
    """(In the child, tty mode.) New session with the passed pty as its controlling terminal.

    Forced (arg 1, needs root): the pty is still the controlling terminal of the caller's session.
    nsjail runs with --skip_setsid, so the jailed command stays in this session and /dev/tty works.
    """
    import fcntl
    import termios
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 1)


def _jail_ids() -> tuple[int, int]:
    pw = pwd.getpwnam(_USER)
    return pw.pw_uid, pw.pw_gid


_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _shell_env(pid: int, label: object) -> list[str]:
    """``K=V`` args for ``env -i``: the jailed process's environment, as its own commands see it.

    Read from /proc/<pid>/environ, which the jailed process can rewrite: it's only ever passed to the
    unprivileged shell (after setpriv), never to the root steps, and LD_* is dropped anyway.
    """
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            raw = f.read(1 << 20)
    except OSError:
        raw = b""
    env: dict[str, str] = {}
    for item in raw.split(b"\0"):
        name, sep, value = item.decode("utf-8", "replace").partition("=")
        if sep and _ENV_NAME.match(name) and not name.startswith("LD_"):
            env[name] = value
    env.setdefault("PATH", _CLEAN_ENV["PATH"])
    env["TERM"] = "xterm-256color"
    # Debian's bash.bashrc shows this in the prompt: "(jail:<label>)mrgr@mrgr-jail:/workspace/x$".
    tag = re.sub(r"[^A-Za-z0-9_.-]", "", str(label or ""))[:40]
    env["debian_chroot"] = f"jail:{tag}" if tag else "jail"
    return [f"{k}={v}" for k, v in env.items()]


def _kill_session(sid: int, sig: int) -> None:
    """Signal every process of session ``sid`` (an interactive shell puts jobs in their own groups)."""
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat") as f:
                stat = f.read()
            fields = stat[stat.rindex(")") + 2:].split()
            if int(fields[3]) == sid:  # fields after "(comm) ": state ppid pgrp session ...
                os.kill(int(name), sig)
        except (OSError, ValueError, IndexError):
            pass


_jails: dict[str, Jail] = {}
_jails_lock = threading.Lock()


class Handler(socketserver.BaseRequestHandler):
    def setup(self) -> None:
        self.buf = b""
        self.fds: list[int] = []

    def handle(self) -> None:
        uid = _peer_uid(self.request)
        allowed = {0, pwd.getpwnam(_USER).pw_uid}
        if uid not in allowed:
            logger.warning("jaild: rejected peer uid %s", uid)
            return
        try:
            msg = self._readline(with_fds=True)
            if msg is None:
                return
            op = msg.get("op")
            if op == "run":
                self._run(msg)
            elif op == "connect":
                self._connect(msg)
            elif op == "enter":
                self._enter(msg)
            else:
                self._send({"ok": False, "error": f"unknown op {op!r}"})
        except policy.PolicyError as e:
            logger.warning("jaild: refused: %s", e)
            self._send({"ok": False, "error": str(e)})
        except Exception as e:
            logger.exception("jaild: request failed")
            try:
                self._send({"ok": False, "error": f"{type(e).__name__}: {e}"})
            except OSError:
                pass
        finally:
            for fd in self.fds:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def _readline(self, with_fds: bool = False) -> dict | None:
        while b"\n" not in self.buf:
            if with_fds and not self.fds:
                data, fds, _flags, _addr = socket.recv_fds(self.request, 65536, 4)
                self.fds.extend(fds)
            else:
                data = self.request.recv(65536)
            if not data:
                return None
            self.buf += data
            if len(self.buf) > _MAX_LINE:
                raise policy.PolicyError("request too large")
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def _send(self, obj: dict, fds: list[int] | None = None) -> None:
        data = (json.dumps(obj) + "\n").encode()
        if fds:
            socket.send_fds(self.request, [data], fds)
        else:
            self.request.sendall(data)

    def _connect(self, msg: dict) -> None:
        port = msg.get("port")
        if not isinstance(port, int) or not 0 < port < 65536:
            raise policy.PolicyError("invalid port")
        with _jails_lock:
            jail = _jails.get(msg.get("jail_id"))
        if jail is None:
            raise policy.PolicyError("no such jail")
        sock = jail.net.connect(port)
        try:
            self._send({"ok": True}, [sock.fileno()])
        finally:
            sock.close()

    def _enter(self, msg: dict) -> None:
        if len(self.fds) != 3:
            raise policy.PolicyError("enter needs exactly 3 fds (stdin, stdout, stderr)")
        with _jails_lock:
            jail = _jails.get(msg.get("jail_id"))
        if jail is None or jail.proc is None or jail.proc.poll() is not None:
            raise policy.PolicyError("no such jail")
        init = jail.init_pid()
        if init is None:
            raise policy.PolicyError("the jail has no running process")
        uid, gid = _jail_ids()
        script = (
            ('echo $$ > "$0/cgroup.procs" || exit 112\n' if jail.cgroup else "")
            + f'a=$(( $(cat /proc/self/oom_score_adj) + {_OOM_BOOST} )); [ "$a" -gt 1000 ] && a=1000\n'
            + 'echo "$a" > /proc/self/oom_score_adj || exit 111\n'
            + 'exec "$@"'
        )
        # nsenter switches to the jail uid itself (-S/-G, before its exec): uid 0 isn't mapped in
        # the jail's user namespace, so an exec as root there drops all capabilities first.
        argv = [
            "/bin/sh", "-c", script, jail.cgroup or "-",
            "nsenter", "-t", str(init), "--all", "-S", str(uid), "-G", str(gid), "-r", "-w", "--",
            "setpriv", "--no-new-privs", "--inh-caps=-all", "--",
            "env", "-i", *_shell_env(init, msg.get("label")), "/bin/bash", "-i",
        ]
        proc = subprocess.Popen(
            argv, stdin=self.fds[0], stdout=self.fds[1], stderr=self.fds[2], env=_CLEAN_ENV,
            close_fds=True, cwd="/", preexec_fn=_take_tty,
        )
        for fd in self.fds:
            os.close(fd)
        self.fds = []
        logger.info("jaild: enter %s pid=%s (jail init %s)", jail.req.jail_id, proc.pid, init)
        self._send({"ok": True, "jail_id": jail.req.jail_id, "cgroup": jail.cgroup, "pid": proc.pid})
        done = threading.Event()

        def control() -> None:
            try:
                while not done.is_set():
                    m = self._readline()
                    if m is None:
                        break
                    if isinstance(m.get("signal"), int):
                        _kill_session(proc.pid, m["signal"])
            except (OSError, ValueError):
                pass
            if not done.is_set():
                _kill_session(proc.pid, signal.SIGHUP)
                time.sleep(0.2)
                _kill_session(proc.pid, signal.SIGKILL)

        threading.Thread(target=control, daemon=True, name=f"jail-enter-{proc.pid}").start()
        code = proc.wait()
        done.set()
        _kill_session(proc.pid, signal.SIGKILL)  # background jobs started from the shell
        try:
            self._send({"exit": code})
        except OSError:
            pass

    def _run(self, msg: dict) -> None:
        if len(self.fds) != 3:
            raise policy.PolicyError("run needs exactly 3 fds (stdin, stdout, stderr)")
        roots = _roots()
        req = policy.parse(msg, roots)
        with _jails_lock:
            if req.jail_id in _jails:
                raise policy.PolicyError("jail_id in use")
            jail = _jails[req.jail_id] = Jail(req, roots)
        try:
            jail.start(self.fds)
            for fd in self.fds:
                os.close(fd)
            self.fds = []
            assert jail.proc
            logger.info("jaild: started %s pid=%s cwd=%s argv0=%s", req.jail_id, jail.proc.pid, req.cwd, req.argv[0])
            self._send({"ok": True, "jail_id": req.jail_id, "cgroup": jail.cgroup, "pid": jail.proc.pid})
            done = threading.Event()

            def control() -> None:
                # Signals from the client; EOF (mrgr-agent closed or died) kills the jail.
                try:
                    while not done.is_set():
                        m = self._readline()
                        if m is None:
                            break
                        if isinstance(m.get("signal"), int):
                            jail.signal(m["signal"])
                except (OSError, ValueError):
                    pass
                if not done.is_set():
                    jail.kill()

            threading.Thread(target=control, daemon=True, name=f"jail-ctl-{req.jail_id}").start()
            code = jail.proc.wait()
            done.set()
            jail.kill()  # leftovers in the cgroup (daemonized children)
            try:
                self._send({"exit": code})
            except OSError:
                pass
            logger.info("jaild: %s exited code=%s", req.jail_id, code)
        finally:
            jail.kill()
            jail.cleanup()
            with _jails_lock:
                _jails.pop(req.jail_id, None)


def _peer_uid(sock: socket.socket) -> int:
    import struct
    creds = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    _pid, uid, _gid = struct.unpack("3i", creds)
    return uid


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def _cleanup_stale() -> None:
    """Leftovers from a previous launcher: jail cgroups and network namespaces."""
    root = _cgroup_root()
    if root:
        for name in os.listdir(root):
            path = os.path.join(root, name)
            if os.path.isdir(path):
                try:
                    _write(os.path.join(path, "cgroup.kill"), "1")
                    time.sleep(0.05)
                    os.rmdir(path)
                except OSError:
                    pass
    out = subprocess.run(["ip", "netns", "list"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        name = line.split()[0] if line.split() else ""
        if name.startswith("mrgr-"):
            subprocess.run(["ip", "netns", "del", name], capture_output=True)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [jaild] %(message)s")
    if os.geteuid() != 0:
        raise SystemExit("mrgr-jaild must run as root")
    if not os.path.exists(NSJAIL):
        raise SystemExit(f"nsjail not found at {NSJAIL}")
    _cleanup_stale()
    netns.setup_base()
    os.makedirs(os.path.dirname(SOCKET_PATH), exist_ok=True)
    try:
        os.unlink(SOCKET_PATH)
    except FileNotFoundError:
        pass
    server = Server(SOCKET_PATH, Handler)
    gid = pwd.getpwnam(_USER).pw_gid
    os.chown(SOCKET_PATH, 0, gid)
    os.chmod(SOCKET_PATH, 0o660)
    logger.info("listening on %s", SOCKET_PATH)
    server.serve_forever()


if __name__ == "__main__":
    main()
