"""
Per-jail networking, done by the root launcher in the pod's own network namespace (nothing on the
host). Each jail gets a network namespace with a veth pair to the pod:

    pod side  vj<N>  100.80.x.(4N+1)/30   ← the jail's default gateway and DNS server
    jail side eth0   100.80.x.(4N+2)/30

nftables (table ``inet mrgr_jail``, owned by the launcher):
- jails reach the outside world through NAT (masquerade);
- jails can't reach the pod itself (nothing on any pod address, including mrgr-agent's CLI port),
  except the DNS relay;
- jails can't reach each other;
- jails can't reach private or link-local networks (other pods and cluster services such as
  mongo, the LAN of a VPS, cloud metadata at 169.254.169.254) unless MRGR_JAIL_ALLOW_PRIVATE=1;
  jails whose address is in the set ``open_jails`` (browser jails with MRGR_BROWSER_NET=open,
  see agent.infra.jail.policy.browser_net_open) skip that drop.
The kernel forwards the packets, so no user-space packet parser runs as root. A jail's 127.0.0.1
is its own: dev servers inside a jail are only reachable through ``connect_port`` (setns).

DNS: a small UDP/TCP relay listens on each gateway address and forwards to the pod's resolvers
(``/etc/resolv.conf``). This works under Kubernetes (cluster DNS) and plain Docker (127.0.0.11,
which a jail couldn't reach directly).
"""

from __future__ import annotations

import ipaddress
import logging
import os
import socket
import subprocess
import threading

logger = logging.getLogger(__name__)

_NET = ipaddress.ip_network(os.getenv("MRGR_JAIL_SUBNET", "100.80.0.0/16"))
_TABLE = "mrgr_jail"
_PREFIX = "vj"
_OPEN_SET = "open_jails"
RESOLV_DIR = "/run/mrgr/jail-resolv"


def _run(*cmd: str, input: str | None = None) -> None:
    r = subprocess.run(cmd, input=input, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {r.stderr.strip() or r.stdout.strip()}")


def _upstream_resolvers() -> list[str]:
    out = []
    try:
        with open("/etc/resolv.conf") as f:
            for line in f:
                parts = line.split()
                if len(parts) >= 2 and parts[0] == "nameserver":
                    out.append(parts[1])
    except OSError:
        pass
    return out or ["1.1.1.1"]


JAIL_HOSTNAME = "mrgr-jail"
# No search domains / ndots from the pod: jails can't reach cluster services, and the cluster
# search list makes every unknown name cost several slow lookups.
_RESOLV_OPTIONS = "options timeout:2 attempts:2\n"
_HOSTS = f"127.0.0.1\tlocalhost {JAIL_HOSTNAME}\n::1\tlocalhost ip6-localhost ip6-loopback {JAIL_HOSTNAME}\n"


def _servfail(query: bytes) -> bytes | None:
    """A SERVFAIL answer to ``query`` (same id and question), so clients don't wait for timeouts."""
    if len(query) < 12:
        return None
    flags = int.from_bytes(query[2:4], "big")
    flags = 0x8000 | (flags & 0x7900) | 0x0080 | 2  # QR, opcode+RD kept, RA, rcode=SERVFAIL
    return query[:2] + flags.to_bytes(2, "big") + query[4:6] + b"\0\0\0\0\0\0" + query[12:]


def setup_base() -> None:
    """Once per launcher start: forwarding + the nftables table (replaced if it exists)."""
    with open("/proc/sys/net/ipv4/ip_forward", "w") as f:  # per network namespace: the pod's
        f.write("1")
    os.makedirs(RESOLV_DIR, exist_ok=True)
    subprocess.run(["nft", "delete", "table", "inet", _TABLE], capture_output=True)
    _run("nft", "-f", "-", input=base_rules(allow_private=os.getenv("MRGR_JAIL_ALLOW_PRIVATE") == "1"))


def base_rules(allow_private: bool) -> str:
    """The launcher's nftables table (see the module docstring)."""
    net = str(_NET)
    private = "" if allow_private else (
        f'iifname "{_PREFIX}*" ip daddr {{ 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, '
        f'100.64.0.0/10, 169.254.0.0/16, 127.0.0.0/8 }} drop'
    )
    return f"""
table inet {_TABLE} {{
    set {_OPEN_SET} {{
        type ipv4_addr;
    }}
    chain input {{
        type filter hook input priority -10; policy accept;
        iifname "{_PREFIX}*" ct state established,related accept
        iifname "{_PREFIX}*" udp dport 53 accept
        iifname "{_PREFIX}*" tcp dport 53 accept
        iifname "{_PREFIX}*" drop
    }}
    chain forward {{
        type filter hook forward priority -10; policy accept;
        iifname "{_PREFIX}*" oifname "{_PREFIX}*" drop
        ip saddr {net} ip daddr {net} drop
        ip saddr @{_OPEN_SET} accept
        {private}
    }}
    chain postrouting {{
        type nat hook postrouting priority 100; policy accept;
        ip saddr {net} oifname != "{_PREFIX}*" masquerade
    }}
}}
"""


class JailNet:
    """Network namespace + veth pair + DNS relay for one jail."""

    _lock = threading.Lock()
    _used: set[int] = set()

    def __init__(self, jail_id: str, open_net: bool = False) -> None:
        with JailNet._lock:
            slot = next(i for i in range(1, _NET.num_addresses // 4) if i not in JailNet._used)
            JailNet._used.add(slot)
        self.slot = slot
        self.name = f"mrgr-{jail_id}"[:60]
        self.path = f"/run/netns/{self.name}"
        base = _NET.network_address + 4 * slot
        self.gw, self.addr = str(base + 1), str(base + 2)
        self.veth = f"{_PREFIX}{slot}"
        self.resolv = os.path.join(RESOLV_DIR, f"{self.name}.conf")
        self.hosts = os.path.join(RESOLV_DIR, f"{self.name}.hosts")
        self._relays: list[_DnsRelay] = []
        self.open_net = open_net  # past the private-range drop (open browser network)

    def up(self) -> None:
        try:
            subprocess.run(["ip", "netns", "del", self.name], capture_output=True)
            _run("ip", "netns", "add", self.name)
            _run("ip", "link", "add", self.veth, "type", "veth", "peer", "name", "eth0", "netns", self.name)
            _run("ip", "addr", "add", f"{self.gw}/30", "dev", self.veth)
            _run("ip", "link", "set", self.veth, "up")
            n = ("ip", "-n", self.name)
            _run(*n, "link", "set", "lo", "up")
            _run(*n, "addr", "add", f"{self.addr}/30", "dev", "eth0")
            _run(*n, "link", "set", "eth0", "up")
            _run(*n, "route", "add", "default", "via", self.gw)
            if self.open_net:
                _run("nft", "add", "element", "inet", _TABLE, _OPEN_SET, f"{{ {self.addr} }}")
            with open(self.resolv, "w") as f:
                f.write(f"nameserver {self.gw}\n{_RESOLV_OPTIONS}")
            with open(self.hosts, "w") as f:
                f.write(_HOSTS)
            os.chmod(self.resolv, 0o644)
            os.chmod(self.hosts, 0o644)
            self._relays = [_DnsRelay(self.gw, socket.SOCK_DGRAM), _DnsRelay(self.gw, socket.SOCK_STREAM)]
        except Exception:
            self.down()
            raise

    def down(self) -> None:
        for r in self._relays:
            r.close()
        self._relays = []
        if self.open_net:  # before the slot (and so the address) can be reused
            subprocess.run(["nft", "delete", "element", "inet", _TABLE, _OPEN_SET, f"{{ {self.addr} }}"],
                           capture_output=True)
        subprocess.run(["ip", "netns", "del", self.name], capture_output=True)  # also removes the veth
        subprocess.run(["ip", "link", "del", self.veth], capture_output=True)
        for path in (self.resolv, self.hosts):
            try:
                os.unlink(path)
            except OSError:
                pass
        with JailNet._lock:
            JailNet._used.discard(self.slot)

    def connect(self, port: int, timeout: float = 5.0) -> socket.socket:
        """A TCP connection to 127.0.0.1:<port> inside the jail (for dev-server access)."""
        result: dict = {}

        def run() -> None:
            # setns on a fresh thread: network namespace membership is per thread, and the
            # socket keeps its namespace after the thread exits.
            try:
                fd = os.open(self.path, os.O_RDONLY)
                try:
                    os.setns(fd, os.CLONE_NEWNET)
                finally:
                    os.close(fd)
                s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
                s.settimeout(None)
                result["sock"] = s
            except Exception as e:
                result["error"] = e

        t = threading.Thread(target=run, name=f"jail-connect-{self.name}")
        t.start()
        t.join()
        if "error" in result:
            raise result["error"]
        return result["sock"]


class _DnsRelay:
    """Forwards DNS from a jail's gateway address to the pod's resolvers (bytes in, bytes out)."""

    def __init__(self, addr: str, kind: int) -> None:
        self._kind = kind
        self._upstreams = _upstream_resolvers()
        self._sock = socket.socket(socket.AF_INET, kind)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((addr, 53))
        if kind == socket.SOCK_STREAM:
            self._sock.listen(16)
        self._closed = False
        threading.Thread(target=self._serve, daemon=True, name=f"dns-{addr}").start()

    def close(self) -> None:
        self._closed = True
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self._sock.close()

    def _serve(self) -> None:
        while not self._closed:
            try:
                if self._kind == socket.SOCK_DGRAM:
                    data, peer = self._sock.recvfrom(4096)
                    threading.Thread(target=self._udp, args=(data, peer), daemon=True).start()
                else:
                    conn, _ = self._sock.accept()
                    threading.Thread(target=self._tcp, args=(conn,), daemon=True).start()
            except OSError:
                return

    def _udp(self, data: bytes, peer) -> None:
        for up in self._upstreams:
            try:
                with socket.socket(socket.AF_INET6 if ":" in up else socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(8)  # upstreams may be slow on unknown names; the client retries meanwhile
                    s.sendto(data, (up, 53))
                    reply, _ = s.recvfrom(65535)
                self._sock.sendto(reply, peer)
                return
            except OSError:
                continue
        fail = _servfail(data)
        if fail:
            try:
                self._sock.sendto(fail, peer)
            except OSError:
                pass

    def _tcp(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(10)
            try:
                head = conn.recv(2)
                if len(head) < 2:
                    return
                n = int.from_bytes(head, "big")
                body = b""
                while len(body) < n:
                    chunk = conn.recv(n - len(body))
                    if not chunk:
                        return
                    body += chunk
                for up in self._upstreams:
                    try:
                        with socket.create_connection((up, 53), timeout=5) as s:
                            s.sendall(head + body)
                            rh = s.recv(2)
                            rn = int.from_bytes(rh, "big")
                            reply = b""
                            while len(reply) < rn:
                                chunk = s.recv(rn - len(reply))
                                if not chunk:
                                    break
                                reply += chunk
                        conn.sendall(rh + reply)
                        return
                    except OSError:
                        continue
            except OSError:
                return
