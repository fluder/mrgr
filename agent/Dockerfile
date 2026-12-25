# TODO: Think about better base image and structure

# syntax=docker/dockerfile:1
#
# Build context: agent/ (docker build -f agent/Dockerfile agent)
# Requires the mrgr_lib base image to be built first: docker build -t mrgr_lib _lib
#
# ── nsjail (agent sandbox; not packaged in bookworm) ─────────────────────────
FROM python:3.12-slim-bookworm AS nsjail-build
ARG NSJAIL_VERSION=3.4
RUN apt-get update && apt-get install -y --no-install-recommends \
        git ca-certificates make g++ pkg-config bison flex protobuf-compiler libprotobuf-dev libnl-route-3-dev \
    && git clone --depth 1 --branch ${NSJAIL_VERSION} https://github.com/google/nsjail.git /src/nsjail \
    && make -C /src/nsjail -j2 \
    && strip /src/nsjail/nsjail

FROM python:3.12-slim-bookworm

# ── system deps ──────────────────────────────────────────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
    # X11 virtual display (Xvfb + xrandr for per-session displays)
    xvfb \
    x11-utils \
    x11-xserver-utils \
    xdotool \
    # Chromium browser
    chromium \
    # Video capture + RTSP streaming
    ffmpeg \
    # Process manager
    supervisor \
    build-essential \
    libgit2-dev \
    pkg-config \
    # X11 C libs used by python-xlib / ctypes XFixes cursor calls
    libx11-dev \
    libxext-dev \
    libxfixes-dev \
    # Network / TLS
    ca-certificates \
    libnss3-tools \
    curl \
    gnupg \
    lsb-release \
    # SSH / Git
    openssh-client \
    git \
    rsync \
    # Code search (tech debt TODO/FIXME scanning)
    ripgrep \
    # Debugging / network utils
    net-tools \
    iproute2 \
    iputils-ping \
    dnsutils \
    telnet \
    netcat-openbsd \
    nmap \
    tcpdump \
    wget \
    unzip \
    # System monitoring
    htop \
    # Agent sandbox: nsjail runtime libs, per-jail networking (veth + NAT)
    libprotobuf32 \
    libnl-route-3-200 \
    nftables \
    # Agent sandbox (fence engine): bubblewrap + socat for Fence's proxy bridges
    bubblewrap \
    socat \
    # SSH server
    openssh-server \
    # Android emulator runtime libs
    libgl1 \
    libpulse0 \
    libnss3 \
    libxrandr2 \
    libxdamage1 \
    libxcomposite1 \
    libdbus-1-3 \
    && rm -rf /var/lib/apt/lists/*

# ── node.js 22.x (LTS) — ACP adapters / npx at runtime; pi needs >=22.19 ─────
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

# ── docker cli + daemon (docker-in-docker support) ────────────────────────────
# Two runtime modes selected automatically in entrypoint.sh:
#   • Socket pass-through: -v /var/run/docker.sock:/var/run/docker.sock
#   • Full DinD:           --privileged  (dockerd starts inside)
RUN curl -fsSL https://download.docker.com/linux/debian/gpg \
        | gpg --dearmor -o /usr/share/keyrings/docker-archive-keyring.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/docker-archive-keyring.gpg] \
        https://download.docker.com/linux/debian bookworm stable" \
        > /etc/apt/sources.list.d/docker.list \
    && apt-get update && apt-get install -y --no-install-recommends \
        docker-ce \
        docker-ce-cli \
        containerd.io \
    && rm -rf /var/lib/apt/lists/*

# ── jj (Jujutsu) — drives managed repositories. Its git backend needs git >= 2.42;
#    bookworm (and its backports) ship 2.39, so git is built from source into
#    /usr/local, which shadows /usr/bin/git on PATH ─────────────────────────────
#    Primary source: the GitHub tag archive (fast from CI runners); fallback: the
#    kernel.org release tarball. They are different files, each pinned by sha256.
#    The GitHub archive has no generated version file, so it is written below.
ARG GIT_VERSION=2.47.1
ARG GIT_SHA256_GITHUB=30654cc6c0142fa68050cc7b0ee6a2a65944288b907821781112efaf24293b23
ARG GIT_SHA256_KERNEL=f4c4e98667800585d218dfdf415eb72f73baa7abcac4569e2ce497970f8d6665
ARG JJ_VERSION=0.47.1
RUN apt-get update && apt-get install -y --no-install-recommends \
        libcurl4-gnutls-dev libexpat1-dev zlib1g-dev libssl-dev \
    && fetch() { curl -fsSL --retry 5 --retry-delay 3 --retry-all-errors --connect-timeout 20 -o /tmp/git.tar.gz "$1" \
                 && echo "$2  /tmp/git.tar.gz" | sha256sum -c -; } \
    && { fetch "https://github.com/git/git/archive/refs/tags/v${GIT_VERSION}.tar.gz" "${GIT_SHA256_GITHUB}" \
         || fetch "https://mirrors.edge.kernel.org/pub/software/scm/git/git-${GIT_VERSION}.tar.gz" "${GIT_SHA256_KERNEL}" \
         || fetch "https://www.kernel.org/pub/software/scm/git/git-${GIT_VERSION}.tar.gz" "${GIT_SHA256_KERNEL}"; } \
    && tar -xzf /tmp/git.tar.gz -C /tmp \
    && echo "${GIT_VERSION}" > /tmp/git-${GIT_VERSION}/version \
    && make -C /tmp/git-${GIT_VERSION} -j"$(nproc)" prefix=/usr/local NO_GETTEXT=1 NO_TCLTK=1 NO_PERL=1 NO_PYTHON=1 all \
    && make -C /tmp/git-${GIT_VERSION} prefix=/usr/local NO_GETTEXT=1 NO_TCLTK=1 NO_PERL=1 NO_PYTHON=1 install \
    && rm -rf /tmp/git.tar.gz /tmp/git-${GIT_VERSION} /var/lib/apt/lists/* \
    && /usr/local/bin/git --version
RUN curl -fsSL "https://github.com/jj-vcs/jj/releases/download/v${JJ_VERSION}/jj-v${JJ_VERSION}-$(uname -m)-unknown-linux-musl.tar.gz" \
        | tar -xz -C /usr/local/bin ./jj \
    && /usr/local/bin/jj --version

# ── mrgr user (runs mrgr-agent; remapped to host UID/GID at runtime) ─────────
# kvm group: GID 994 is a common host default; entrypoint.sh re-syncs it at runtime from
# stat -c %g /dev/kvm so the image works on hosts with a different kvm GID.
RUN groupadd -g 994 kvm \
    && groupadd -g 1000 mrgr \
    && useradd -u 1000 -g 1000 -m -s /bin/bash mrgr \
    && usermod -aG docker,kvm mrgr

# ── agent user (isolated subprocess — no docker/git access) ───────────────────
RUN groupadd -g 1001 agent \
    && useradd -u 1001 -g 1001 -m -s /bin/bash agent

# ── log directory ─────────────────────────────────────────────────────────────
RUN mkdir -p /var/log/mrgr && chown mrgr:mrgr /var/log/mrgr

# ── ssh: auto-accept unknown host keys (no interactive prompt) ────────────────
RUN printf "Host *\n  StrictHostKeyChecking no\n  UserKnownHostsFile /dev/null\n" \
    >> /etc/ssh/ssh_config

# ── chromium policy: explicitly allow CDP / DevTools ─────────────────────────
RUN mkdir -p /etc/chromium/policies/managed
COPY docker/chromium-policies.json /etc/chromium/policies/managed/policies.json

# ── supervisord ───────────────────────────────────────────────────────────────
COPY docker/supervisord.conf /etc/supervisor/supervisord.conf

# ── agent sandbox: nsjail + the root jail launcher ─
COPY --from=nsjail-build /src/nsjail/nsjail /usr/local/bin/nsjail

# ── agent sandbox: bubblewrap >= 0.12.0 ─
# Own step: the big apt step above may come from an old build cache with an older bubblewrap.
# "0.12.0~" sorts before every Debian revision of 0.12.0 (e.g. 0.12.0-1~deb12u1).
RUN apt-get update && apt-get install -y --no-install-recommends bubblewrap \
    && rm -rf /var/lib/apt/lists/* \
    && v="$(dpkg-query -W -f='${Version}' bubblewrap)" \
    && { dpkg --compare-versions "$v" ge "0.12.0~" \
         || { echo "ERROR: bubblewrap $v is too old, 0.12.0 or newer is needed" >&2; exit 1; }; }

# ── agent sandbox: Fence, pinned + checksum ─
# bwrap must not be setuid: bubblewrap >= 0.12 refuses to start then. It uses unprivileged user
# namespaces, which hosts with kernel.apparmor_restrict_unprivileged_userns=1 (Ubuntu >= 23.10) block.
ARG FENCE_VERSION=0.1.67
ARG FENCE_SHA256_X86_64=cfe2af18c6feaf0269e524c8904de2bb14a1503054e59ebf584a902096bad2c7
ARG FENCE_SHA256_ARM64=db22029e7f6b770112a95002f3ff06f5467086bc6463053f861fb97ef57b2a70
RUN set -e; arch="$(uname -m)"; \
    case "$arch" in x86_64) a=x86_64; sum="$FENCE_SHA256_X86_64";; aarch64) a=arm64; sum="$FENCE_SHA256_ARM64";; *) echo "no fence for $arch"; exit 1;; esac; \
    curl -fsSL -o /tmp/fence.tgz "https://github.com/fencesandbox/fence/releases/download/v${FENCE_VERSION}/fence_${FENCE_VERSION}_Linux_${a}.tar.gz"; \
    echo "$sum  /tmp/fence.tgz" | sha256sum -c -; \
    tar -xzf /tmp/fence.tgz -C /tmp fence; install -m 0755 /tmp/fence /usr/local/bin/fence; rm -f /tmp/fence /tmp/fence.tgz

# ACP adapters come from the ACP registry at runtime (npx / downloaded binaries).
# No Claude Code in the image (proprietary, not redistributable): the claude-acp adapter runs the
# CLI of its own @anthropic-ai/claude-agent-sdk dependency, fetched by npx into ~/.npm (home volume).

# ── pi CLI, spawned by the registry's pi-acp adapter (backend "acp-pi-acp") ───
RUN npm install -g @earendil-works/pi-coding-agent@1.7.0

ENV LC_ALL=C.UTF-8
ENV LANG=C.UTF-8
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# ── python virtualenv ─────────────────────────────────────────────────────────
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# ── d (deploy tool, public dtool repo, pinned commit) ────────────────────────
RUN pip install --no-cache-dir "git+https://github.com/fluder/dtool@9f0f5d68c3ceb2f5e403a2c740baea4813048b72"

# ── shared libraries (baked into the mrgr_lib base image — see _lib/Dockerfile) ─
COPY --from=mrgr_lib:latest /_lib/common        /opt/mrgr/_lib/common
COPY --from=mrgr_lib:latest /_lib/api_interface /opt/mrgr/_lib/api_interface
RUN pip install --no-cache-dir \
    /opt/mrgr/_lib/common \
    /opt/mrgr/_lib/api_interface

# ── agent python dependencies ─────────────────────────────────────────────────
# Installed before the agent source is copied so that agent code changes don't
# invalidate this layer (or the expensive playwright system deps below) —
# only editing requirements.txt does.
WORKDIR /opt/mrgr/agent
COPY requirements.txt /tmp/agent-requirements.txt
# The _lib entries are editable paths for local dev; they're installed above.
RUN sed -i '/^-e /d' /tmp/agent-requirements.txt \
 && pip install --no-cache-dir -r /tmp/agent-requirements.txt
# Install playwright system deps (fonts, nss, etc.) then tell playwright to use
# the system Chromium binary instead of downloading its own.
RUN playwright install-deps chromium
ENV PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH=/usr/bin/chromium

# ── mrgr home — one volume for all CLI state (~/.claude, ~/.claude.json, ~/.pi,
# ~/.mrgr/extensions, shell history, …): -v /path/on/host:/home/mrgr
# Subdirs are pre-created so a Docker named volume is seeded with them.
RUN mkdir -p /home/mrgr/.claude /home/mrgr/.pi /home/mrgr/.mrgr/extensions \
 && chown -R mrgr:mrgr /home/mrgr
VOLUME ["/home/mrgr"]

# ── runtime workspace ─────────────────────────────────────────────────────────
RUN mkdir -p /workspace

# ── managed runtime data root — a single volume holds all persisted agent state,
# so it survives container recreation and can be backed by one host mount:
#   -v /path/on/host:/mrgr
# Subdirectories are created lazily by the application on first use.
VOLUME ["/mrgr"]

# ── data of the container's own docker daemon (DinD mode) ─────────────────────
# Its overlay storage can't sit on the container's own overlay layer, so it needs a volume.
VOLUME ["/var/lib/docker"]

# ── restrict git/jj to the mrgr group (jails run as mrgr and may use them; .git/.jj stay
# read-only there) ─────────────────────────────────────────────────────────────
# Debian's git (2.39, shadowed by /usr/local/bin/git) is removed so only one git is on the image.
RUN rm -rf /usr/bin/git /usr/bin/git-* /usr/lib/git-core \
    && chown root:mrgr /usr/local/bin/git && chmod 0750 /usr/local/bin/git \
    && chown root:mrgr /usr/local/bin/jj && chmod 0750 /usr/local/bin/jj

# ── entrypoint — runtime UID/GID remapping + DinD ────────────────────────────
# Set PUID/PGID to your host user's UID/GID (default: 1000).
ENV PUID=1000
ENV PGID=1000
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
ENTRYPOINT ["/entrypoint.sh"]
CMD ["/usr/bin/supervisord", "-n", "-c", "/etc/supervisor/supervisord.conf"]

# ── agent environment variables ───────────────────────────────────────────────
ENV MRGR_ROOT_FOLDER=/workspace
ENV MRGR_API_URL=""
ENV MRGR_TOKEN=""
ENV ANTHROPIC_API_KEY=""
ENV MRGR_BROWSER_STREAM_TIMEOUT=60
ENV MRGR_AGENT_USER=agent
# Jail engine (agent/infra/engines/jail) for agents, logins and browsers alike:
# fence | nsjail | auto | none (unjailed). Settings → Sandbox can override it.
ENV MRGR_JAIL_ENGINE=fence
# Browser jails' network: open (any traffic: UDP/WebRTC, private addresses such as the stack's
# mediamtx) | strict (public HTTP(S) through the egress proxy). Agent jails are always strict.
ENV MRGR_BROWSER_NET=open
# Single data root; repositories/ and deployments/ are derived from it in settings.py.
# agent_sessions keeps an explicit path because an unset value means "fall back to
# the project-local .mrgr dir" (the dev default outside the container).
ENV MRGR_DATA_ROOT=/mrgr
ENV MRGR_AGENT_SESSIONS_PATH=/mrgr/agent_sessions
ENV MRGR_LOCAL_STORAGE_FOLDER=/mrgr/local_storage

# ── docker compose + buildx plugins (Docker Compose deployments) ──────────────
# From the docker apt repo added above. Own late step, so adding them keeps the cached layers above.
RUN apt-get update && apt-get install -y --no-install-recommends \
        docker-compose-plugin \
        docker-buildx-plugin \
    && rm -rf /var/lib/apt/lists/* \
    && docker compose version \
    && docker buildx version

# ── bytecode of the Python stdlib ─────────────────────────────────────────────
# The base image ships almost none and /usr/local is read-only in the jails, so without
# this every command there compiles the stdlib modules it imports again.
RUN python3 -m compileall -q /usr/local/lib/python3.12

# ── agent ─────────────────────────────────────────────────────────────────────
COPY . /opt/mrgr/agent
# Strip local editable paths before building the wheel (setup.py passes
# requirements.txt to install_requires and setuptools rejects -e entries).
RUN sed -i '/^-e /d' requirements.txt \
 && pip install --no-cache-dir --no-deps .

# ── supervisord agent config ──────────────────────────────────────────────────
COPY docker/mrgr-agent.conf /etc/supervisor/conf.d/mrgr-agent.conf
COPY docker/mrgr-jaild.conf /etc/supervisor/conf.d/mrgr-jaild.conf
