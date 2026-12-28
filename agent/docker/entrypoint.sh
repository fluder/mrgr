#!/bin/bash
# Runs as root before n.eko's supervisor starts.
#
# Remaps the in-container `mrgr` user to PUID:PGID so that bind-mounted
# host directories (e.g. ~/.claude) are accessible without touching host
# file ownership.
#
# Environment variables:
#   PUID  — desired UID for the mrgr user (default: 1000)
#   PGID  — desired GID for the mrgr group (default: 1000)
#   MRGR_EXTRA_CA — optional path to a PEM file (one or more CA certificates) to trust
#                   at runtime, e.g. a TLS-intercepting proxy's CA (default: unset)

set -e

# ── extra CA (optional) ──────────────────────────────────────────────────────
# Added to the system bundle (curl, git, apt, Go) and exported for tools that ship
# their own roots (Python httpx/requests, pip, Node). The copy lives under /usr and
# the bundle under /etc, both visible read-only inside agent jails.
if [ -n "${MRGR_EXTRA_CA:-}" ]; then
    EXTRA_CA_CRT=/usr/local/share/ca-certificates/mrgr-extra-ca.crt
    if [ -f "$MRGR_EXTRA_CA" ] && [ -r "$MRGR_EXTRA_CA" ] \
        && cp "$MRGR_EXTRA_CA" "$EXTRA_CA_CRT" \
        && update-ca-certificates >/dev/null 2>&1; then
        export SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
        export REQUESTS_CA_BUNDLE=$SSL_CERT_FILE
        export PIP_CERT=$SSL_CERT_FILE
        export NODE_EXTRA_CA_CERTS=$EXTRA_CA_CRT
        echo "extra CA from $MRGR_EXTRA_CA added to the system trust store"
    else
        echo "MRGR_EXTRA_CA=$MRGR_EXTRA_CA is not a readable CA file — starting without it"
    fi
fi

# True if the group id $1 already belongs to another group than $2.
gid_taken() {
    local owner
    owner=$(getent group "$1" | cut -d: -f1)
    [ -n "$owner" ] && [ "$owner" != "$2" ]
}

# The mounted Docker socket belongs to a group id the image uses for another group (Docker Desktop
# may give 0). mrgr must not join that group, so socat, run by supervisord as root, serves a socket
# of the docker group at the usual path. The mounted one moves to a root-only folder of this
# container; its owner, group and mode stay as they are, it is the host's.
DOCKER_HOST_SOCK=/run/mrgr-docker/host.sock
DOCKER_FORWARD_CONF=/etc/supervisor/conf.d/mrgr-docker-forward.conf
no_docker() { echo "WARNING: Docker is not available in this agent: $1"; }
forward_docker_socket() {
    local sock=/run/docker.sock host=$DOCKER_HOST_SOCK dir
    dir=$(dirname "$host")
    command -v socat >/dev/null || { no_docker "socat is missing"; return; }
    getent group docker >/dev/null || { no_docker "the group docker is missing"; return; }
    mountpoint -q "$sock" || { no_docker "$sock is not a mount of its own"; return; }
    { mkdir -p "$dir" && chmod 700 "$dir" && touch "$host"; } || { no_docker "cannot make $dir"; return; }
    mount --bind "$sock" "$host" \
        || { no_docker "cannot move its socket, the container needs --privileged"; return; }
    if ! [ -S "$host" ] || ! umount "$sock"; then
        umount "$host" || true
        no_docker "cannot move its socket, the container needs --privileged"
        return
    fi
    # Still a mount, or the host's own file below it (/run of the host is mounted): hands off.
    if mountpoint -q "$sock" || [ "$sock" -ef "$host" ]; then
        umount "$host" || true
        no_docker "$sock is mounted more than once"
        return
    fi
    # -t: after one side has closed, wait up to an hour of silence for the rest of the answer
    # (docker exec -i … < file). startsecs=0: supervisord never gives up restarting.
    if ! rm -f "$sock" || ! cat > "$DOCKER_FORWARD_CONF" <<EOF
[program:mrgr-docker-forward]
command=/bin/sh -c 'echo "docker socket forwarder: starting"; socat -t 3600 UNIX-LISTEN:$sock,fork,unlink-early,group=docker,mode=660 UNIX-CONNECT:$host; echo "docker socket forwarder: ended with status \$?, starting again"; sleep 2'
user=root
autostart=true
autorestart=true
startsecs=0
stopasgroup=true
killasgroup=true
priority=5
stdout_logfile=/dev/stdout
stdout_logfile_maxbytes=0
redirect_stderr=true
EOF
    then
        rm -f "$DOCKER_FORWARD_CONF"
        { touch "$sock" && mount --bind "$host" "$sock"; } || true
        umount "$host" || true
        no_docker "cannot set up the socket forwarder"
        return
    fi
    # The forwarder stays either way: it serves the socket again once Docker answers.
    if curl -sf -m 3 --noproxy '*' --unix-socket "$host" http://localhost/_ping >/dev/null; then
        echo "docker socket of the host is in use through a forwarder"
    else
        no_docker "the Docker of the host does not answer. It works here once it answers again; if it stays away after Docker runs again, restart this container"
    fi
}

# A restart of the container makes its mounts anew but keeps the files of the forwarder: remove them,
# its old socket is not a mounted one. While the moved socket is a mount, the forwarder is in use.
if [ -e "$DOCKER_FORWARD_CONF" ] && ! mountpoint -q "$DOCKER_HOST_SOCK"; then
    mountpoint -q /run/docker.sock || rm -f /run/docker.sock
    rm -f "$DOCKER_FORWARD_CONF"
fi

# ── docker daemon (DinD mode) ─────────────────────────────────────────────────
# If no host Docker socket is mounted, start dockerd inside the container.
# Requires --privileged (or equivalent capabilities) on the outer container.
# To use the host daemon instead, mount: -v /var/run/docker.sock:/var/run/docker.sock
if mountpoint -q "$DOCKER_HOST_SOCK"; then
    echo "docker socket forwarder is already set up"
elif [ -e /var/run/docker.sock ] && [ ! -S /var/run/docker.sock ]; then
    # Docker makes a folder for a mount whose source is missing on the host. It is the host's: leave it.
    no_docker "the host has no Docker socket at the path mounted to /var/run/docker.sock. In Docker Desktop turn on \"Allow the default Docker socket to be used\" in the settings, then remove this container and create it again with the same command"
elif [ ! -S /var/run/docker.sock ]; then
    echo "no host docker socket — starting dockerd (DinD mode)"
    dockerd --host=unix:///var/run/docker.sock \
            --log-level=error \
            &>/var/log/dockerd.log &
    # wait up to 30 s for the socket to appear
    timeout 30 sh -c 'until [ -S /var/run/docker.sock ]; do sleep 0.2; done' \
        || { echo "dockerd failed to start; check /var/log/dockerd.log"; exit 1; }
    echo "dockerd ready"
else
    # Socket pass-through: the host socket's GID may differ from the docker
    # group GID that was baked into the image.  Re-sync the in-container group
    # so that the mrgr user (member of docker) can reach the socket.
    SOCK_GID=$(stat -c '%g' /var/run/docker.sock)
    DOCKER_GID=$(getent group docker | cut -d: -f3)
    if [ "$SOCK_GID" != "$DOCKER_GID" ]; then
        if gid_taken "$SOCK_GID" docker; then
            echo "GID $SOCK_GID of the host docker socket is taken in the image"
            forward_docker_socket || true
        else
            echo "syncing docker group GID $DOCKER_GID → $SOCK_GID (host socket)"
            groupmod -g "$SOCK_GID" docker || no_docker "cannot change the GID of the group docker"
        fi
    fi
fi

# /dev/kvm: sync the kvm group GID from the host device so mrgr can open it.
# The image bakes in GID 994 (a common host default); this corrects it for other hosts.
if [ -e /dev/kvm ]; then
    KVM_GID=$(stat -c '%g' /dev/kvm)
    KVM_CUR=$(getent group kvm | cut -d: -f3)
    if [ "$KVM_GID" != "$KVM_CUR" ]; then
        if gid_taken "$KVM_GID" kvm; then
            echo "WARNING: the Android emulator cannot use /dev/kvm: its GID $KVM_GID is taken in the image"
        else
            echo "syncing kvm group GID $KVM_CUR → $KVM_GID (host /dev/kvm)"
            groupmod -g "$KVM_GID" kvm \
                || echo "WARNING: the Android emulator cannot use /dev/kvm: cannot change the GID of the group kvm"
        fi
    fi
fi

PUID=${PUID:-1000}
PGID=${PGID:-1000}

CURRENT_UID=$(id -u mrgr)
CURRENT_GID=$(id -g mrgr)

if [ "$PGID" != "$CURRENT_GID" ]; then
    if gid_taken "$PGID" mrgr; then
        echo "WARNING: PGID $PGID is taken in the image — mrgr keeps GID $CURRENT_GID"
        PGID=$CURRENT_GID
    else
        echo "remapping mrgr GID $CURRENT_GID → $PGID"
        groupmod -g "$PGID" mrgr || {
            echo "WARNING: could not change the GID of mrgr to $PGID — it keeps $CURRENT_GID"
            PGID=$CURRENT_GID
        }
    fi
fi

if [ "$PUID" != "$CURRENT_UID" ]; then
    echo "remapping mrgr UID $CURRENT_UID → $PUID"
    usermod -u "$PUID" mrgr
    # Fix ownership of the home dir itself (not recursive — .claude may be
    # a bind mount whose contents must not be touched).
    chown mrgr:mrgr /home/mrgr
fi

# ── /home/mrgr (single persisted volume) ─────────────────────────────────────
# Only Docker named volumes are seeded from the image: a Kubernetes hostPath
# (or a fresh host dir) is created root:root 755 and empty. Fix only the home
# root, never recursively (a bind mount's contents belong to the host), then
# recreate the dirs the CLIs expect.
if [ "$(stat -c '%u' /home/mrgr)" = "0" ]; then
    echo "fixing /home/mrgr ownership (root → $PUID:$PGID)"
    chown "$PUID:$PGID" /home/mrgr
fi
runuser -u mrgr -- mkdir -p /home/mrgr/.claude /home/mrgr/.pi /home/mrgr/.mrgr/extensions

# ── /mrgr ownership (optional host bind mount) ───────────────────────────────
# /mrgr holds all managed runtime state (repositories, deployments, agent
# sessions). If it is a bind-mounted host directory, its owner is whatever the
# host directory had — not necessarily mrgr:mrgr. Recursively fix it up so the
# mrgr user can read/write, but skip the walk once it already matches (the repo
# cache can be large, and this runs on every container start).
DATA_OWNER=$(stat -c '%u:%g' /mrgr)
if [ "$DATA_OWNER" != "$PUID:$PGID" ]; then
    echo "fixing /mrgr ownership ($DATA_OWNER → $PUID:$PGID)"
    chown -R "$PUID:$PGID" /mrgr
fi

# ── /workspace (project folders) ─────────────────────────────────────────────
# A fresh volume or host dir belongs to root, so mrgr could not create a project
# in it. Fix only the folder itself, never what is inside, and leave a folder of
# any other user alone. A failure (e.g. a read-only mount) must not stop the start.
if [ ! -d /workspace ]; then
    echo "WARNING: /workspace is missing — starting without it"
elif [ "$(stat -Lc '%u' /workspace)" = "0" ]; then
    echo "fixing /workspace ownership (root → $PUID:$PGID)"
    chown "$PUID:$PGID" /workspace 2>/dev/null \
        || echo "WARNING: could not change the owner of /workspace (read-only mount?) — the agent may not be able to create projects there"
fi

# ── /run/mrgr: jail launcher socket (root) + per-session CLI sockets (mrgr) ────
mkdir -p /run/mrgr/rpc /run/mrgr/browser
chmod 755 /run/mrgr
chown "$PUID:$PGID" /run/mrgr/rpc /run/mrgr/browser && chmod 750 /run/mrgr/rpc /run/mrgr/browser

# ── cgroups: per-process OOM kills + a delegated subtree for agent jails ─────
# Needs a writable cgroupfs (privileged pod).
# A privileged pod shares the host's cgroup namespace, so the container's own cgroup is the path in
# /proc/self/cgroup (…/cri-containerd-<id>.scope), not /sys/fs/cgroup itself. Below it:
#   init/         everything that was running before (dockerd in DinD mode)
#   mrgr/agent/   supervisord, mrgr-agent and its unjailed children (memory.min)
#   mrgr/jails/   one cgroup per agent jail, created by mrgr-agent (MRGR_JAIL_CGROUP)
# `mrgr` owns mrgr/, so mrgr-agent can move jailed processes from mrgr/agent into mrgr/jails/*
# without root (the kernel checks the closest common ancestor).
CG="/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup | head -1)"
CG="${CG%/}"
setup_cgroups() {
    if ! [ -w "$CG/cgroup.procs" ] || ! [ -f "$CG/memory.oom.group" ]; then
        echo "cgroupfs is read-only — skipping cgroup setup (agent jails get no cgroup)"
        return 0
    fi
    # Kubelet sets memory.oom.group=1: one OOM would kill every process in the container.
    echo 0 > "$CG/memory.oom.group"
    mkdir -p "$CG/init"
    # cgroup v2: a cgroup holding processes can't enable controllers for its children.
    for _ in 1 2 3; do
        while read -r pid; do
            echo "$pid" > "$CG/init/cgroup.procs" 2>/dev/null || true
        done < "$CG/cgroup.procs"
    done
    local ctl="" c
    for c in memory pids cpu; do
        grep -qw "$c" "$CG/cgroup.controllers" && ctl="$ctl +$c"
    done
    echo "$ctl" > "$CG/cgroup.subtree_control"
    mkdir -p "$CG/mrgr/agent" "$CG/mrgr/jails"
    echo "$ctl" > "$CG/mrgr/cgroup.subtree_control"
    echo "$ctl" > "$CG/mrgr/jails/cgroup.subtree_control"
    for d in "$CG/init" "$CG/mrgr" "$CG/mrgr/agent" "$CG/mrgr/jails"; do
        echo 0 > "$d/memory.oom.group"
    done
    # Keep the core's memory from being reclaimed when the container nears its limit
    # (effective only if the parent protects at least as much).
    local min="${MRGR_CORE_MEMORY_MIN:-300M}"
    echo "$min" > "$CG/mrgr/memory.min"
    echo "$min" > "$CG/mrgr/agent/memory.min"
    # Delegation: mrgr may create/populate cgroups under mrgr/jails and move processes between
    # mrgr/agent and mrgr/jails/*, but not change the limits of mrgr/ or mrgr/agent themselves.
    chown "$PUID:$PGID" "$CG/mrgr" "$CG/mrgr/cgroup.procs" "$CG/mrgr/cgroup.threads" \
        "$CG/mrgr/agent" "$CG/mrgr/agent/cgroup.procs" "$CG/mrgr/agent/cgroup.threads"
    chown -R "$PUID:$PGID" "$CG/mrgr/jails"
    # Supervisord, mrgr-agent and everything they start begin in mrgr/agent.
    echo $$ > "$CG/mrgr/agent/cgroup.procs"
    export MRGR_JAIL_CGROUP="$CG/mrgr/jails"
    echo "cgroups ready in $CG: oom.group=0, controllers:$ctl, core memory.min=$min"
}
setup_cgroups || echo "cgroup setup failed — continuing without agent jail cgroups"

exec "$@"
