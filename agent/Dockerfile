# TODO: Think about better base image and structure

# syntax=docker/dockerfile:1
#
# Build context: agent/ (docker build -f agent/Dockerfile agent)
# The base image is pinned by digest (the same in every FROM): a moved tag would void all cached layers.
# Requires the mrgr_lib base image to be built first: docker build -t mrgr_lib _lib
#
# ── renewal date ──────────────────────────────────────────────────────────────
# Release builds reuse cached layers, so system packages stay as old as this date. Raising it
# builds every step below new, with current packages. Raise the digest of the base image with it.
# ffmpeg is built from source, so it gets no fixes from the system packages: raise its version (newest
# release on https://ffmpeg.org/download.html) with the date. Check the signature of the new archive
# (ffmpeg-devel.asc, key FCF986EA15E6E293A5644F10B4322F04D67658D8), then write its sha256 here and the
# new version into docs/agent-container.md (third-party software).
ARG PACKAGES_DATE=2026-12-27
ARG FFMPEG_VERSION=8.1.4
ARG FFMPEG_SHA256=8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac

# ── nsjail (agent sandbox; not packaged in bookworm) ─────────────────────────
FROM python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS nsjail-build
ARG NSJAIL_VERSION=3.4
RUN apt-get update && apt-get install -y --no-install-recommends \
        git ca-certificates make g++ pkg-config bison flex protobuf-compiler libprotobuf-dev libnl-route-3-dev \
    && git clone --depth 1 --branch ${NSJAIL_VERSION} https://github.com/google/nsjail.git /src/nsjail \
    && make -C /src/nsjail -j2 \
    && strip /src/nsjail/nsjail

# ── git from source ─────────────────────────────────────────────────────────
#    jj's git backend needs git >= 2.42; bookworm (and its backports) ship 2.39.
#    Primary source: the GitHub tag archive (fast from CI runners); fallback: the
#    kernel.org release tarball. They are different files, each pinned by sha256.
#    The GitHub archive has no generated version file, so it is written below.
#    Built without debug symbols. /out/git is the one real program that is restricted to the
#    mrgr group in the final image; the builtin commands are links to it.
FROM python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS git-build
ARG GIT_VERSION=2.47.3
ARG GIT_SHA256_GITHUB=f61ffa245b9a353a8d32b1c6c22d92ccf9a888419edb850260ceb4ce1b2b3cae
ARG GIT_SHA256_KERNEL=c073471530e92b716641ea2b381fcd0ece53eea9a76a9c5415f93f89e870dd5f
RUN set -e; apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl gcc make libc6-dev \
        libcurl4-gnutls-dev libexpat1-dev zlib1g-dev libssl-dev \
    && fetch() { curl -fsSL --retry 5 --retry-delay 3 --retry-all-errors --connect-timeout 20 -o /tmp/git.tar.gz "$1" \
                 && echo "$2  /tmp/git.tar.gz" | sha256sum -c -; } \
    && { fetch "https://github.com/git/git/archive/refs/tags/v${GIT_VERSION}.tar.gz" "${GIT_SHA256_GITHUB}" \
         || fetch "https://mirrors.edge.kernel.org/pub/software/scm/git/git-${GIT_VERSION}.tar.gz" "${GIT_SHA256_KERNEL}" \
         || fetch "https://www.kernel.org/pub/software/scm/git/git-${GIT_VERSION}.tar.gz" "${GIT_SHA256_KERNEL}"; } \
    && tar -xzf /tmp/git.tar.gz -C /tmp \
    && echo "${GIT_VERSION}" > /tmp/git-${GIT_VERSION}/version \
    && build() { make -C /tmp/git-${GIT_VERSION} -j"$(nproc)" prefix=/usr/local CFLAGS="-O2 -Wall" LDFLAGS=-s \
                 NO_GETTEXT=1 NO_TCLTK=1 NO_PERL=1 NO_PYTHON=1 INSTALL_SYMLINKS=1 "$@"; } \
    && build all && build DESTDIR=/out/root install \
    && mv /out/root/usr/local/bin/git /out/git && chmod 0750 /out/git

# ── ffmpeg from source ───────────────────────────────────────────────────────
#    ffmpeg and ffprobe with every format of their own. Debian's package brings about 80 more
#    libraries. Other libraries are used only where the image has them anyway, plus x264 (H.264),
#    webp, vpx (webm) and ass (subtitles). Every runtime package is named in the list of system
#    deps below. The result is under the GPL, version 2 or later: do not add --enable-version3 or
#    --enable-nonfree. Its licence texts go into the image.
FROM python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS ffmpeg-build
ARG PACKAGES_DATE
ARG FFMPEG_VERSION
ARG FFMPEG_SHA256
RUN set -e; echo "system packages of ${PACKAGES_DATE}"; \
    apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl gcc make libc6-dev nasm pkg-config xz-utils \
        libx264-dev libwebp-dev libdav1d-dev libgnutls28-dev zlib1g-dev libbz2-dev liblzma-dev \
        libvpx-dev libopus-dev libvorbis-dev libmp3lame-dev \
        libass-dev libfreetype-dev libharfbuzz-dev libfontconfig-dev libfribidi-dev \
        libxcb1-dev libxcb-shm0-dev libxcb-xfixes0-dev; \
    curl -fsSL --retry 5 --retry-delay 3 --retry-all-errors --connect-timeout 20 -o /tmp/ffmpeg.tar.xz \
        "https://ffmpeg.org/releases/ffmpeg-${FFMPEG_VERSION}.tar.xz"; \
    echo "${FFMPEG_SHA256}  /tmp/ffmpeg.tar.xz" | sha256sum -c -; \
    mkdir /tmp/ffmpeg; tar -xJf /tmp/ffmpeg.tar.xz -C /tmp/ffmpeg --strip-components=1; cd /tmp/ffmpeg; \
    ./configure --prefix=/usr/local --disable-autodetect --disable-doc --disable-debug --disable-ffplay \
        --enable-gpl --enable-libx264 --enable-libwebp --enable-libdav1d --enable-gnutls \
        --enable-libvpx --enable-libopus --enable-libvorbis --enable-libmp3lame \
        --enable-libass --enable-libfreetype --enable-libharfbuzz --enable-libfontconfig --enable-libfribidi \
        --enable-zlib --enable-bzlib --enable-lzma --enable-iconv \
        --enable-libxcb --enable-libxcb-shm --enable-libxcb-xfixes; \
    make -j"$(nproc)" ffmpeg ffprobe; \
    install -D -s -m 0755 -t /out/usr/local/bin ffmpeg ffprobe; \
    install -D -m 0644 -t /out/usr/share/doc/ffmpeg LICENSE.md COPYING.GPLv2 COPYING.LGPLv2.1

FROM python:3.12.16-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ARG PACKAGES_DATE

# ── system deps ──────────────────────────────────────────────────────────────
# Chromium brings its own software graphics. Debian's Mesa drivers would add LLVM and z3 (160 MB) that
# nothing here uses: this empty package stands in for them. Its version is higher than any real one,
# so an apt upgrade keeps it. To get the real drivers: apt-get install --allow-downgrades libgl1-mesa-dri/bookworm
RUN mkdir -p /tmp/standin/DEBIAN \
    && printf '%s\n' 'Package: libgl1-mesa-dri' 'Version: 99:0+standin1' 'Architecture: all' 'Multi-Arch: foreign' \
        'Maintainer: mrgr' 'Description: empty stand-in for the Mesa drivers' \
        ' Holds no files. Keeps the Mesa drivers, LLVM and z3 out of this image.' > /tmp/standin/DEBIAN/control \
    && dpkg-deb --root-owner-group -b /tmp/standin /tmp/standin.deb && dpkg -i /tmp/standin.deb \
    && rm -rf /tmp/standin /tmp/standin.deb
RUN echo "system packages of ${PACKAGES_DATE}" \
    && apt-get update && apt-get install -y --no-install-recommends \
    # X11 virtual display (Xvfb + xrandr for per-session displays)
    xvfb \
    x11-utils \
    x11-xserver-utils \
    xdotool \
    # Chromium browser
    chromium \
    # Runtime libs of ffmpeg (video capture + RTSP streaming; built from source, see above). All of
    # them are named, also those that other packages bring today
    libx264-164 \
    libwebp7 \
    libwebpmux3 \
    libdav1d6 \
    libvpx7 \
    libopus0 \
    libvorbis0a \
    libvorbisenc2 \
    libmp3lame0 \
    libass9 \
    libfreetype6 \
    libharfbuzz0b \
    libfontconfig1 \
    libfribidi0 \
    libgnutls30 \
    libbz2-1.0 \
    liblzma5 \
    libxcb1 \
    libxcb-shm0 \
    libxcb-xfixes0 \
    libvulkan1 \
    # Process manager
    supervisor \
    build-essential \
    libgit2-dev \
    # headers for Python / npm packages that compile against curl or expat
    libcurl4-gnutls-dev \
    libexpat1-dev \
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
    # SSH / Git (git itself is built from source; these are its runtime libs)
    openssh-client \
    libcurl3-gnutls \
    libexpat1 \
    libssl3 \
    zlib1g \
    rsync \
    # Code search
    ripgrep \
    # Debugging / network utils
    net-tools \
    iproute2 \
    iputils-ping \
    dnsutils \
    telnet \
    netcat-openbsd \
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
    # Android emulator runtime libs
    libgl1 \
    libpulse0 \
    libnss3 \
    libxrandr2 \
    libxdamage1 \
    libxcomposite1 \
    libdbus-1-3 \
    && rm -rf /var/lib/apt/lists/* \
    # 30 MB debugging tool of gcc, not needed to compile
    && rm -f /usr/bin/*lto-dump*

# ── agent sandbox: bubblewrap >= 0.12.0 ─
# Renewed with PACKAGES_DATE. The version is checked in the agent step at the end, which
# does not come from the cache when the agent changed.
RUN echo "bubblewrap of ${PACKAGES_DATE}" \
    && apt-get update && apt-get install -y --no-install-recommends bubblewrap \
    && rm -rf /var/lib/apt/lists/*

# ── node.js 22.x (LTS) — ACP adapters / npx at runtime; pi needs >=22.19 ─────
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    # headers: node-gyp downloads its own copy
    && rm -rf /var/lib/apt/lists/* /usr/include/node /root/.npm \
    && node --version | grep '^v22\.'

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
        docker-compose-plugin \
        docker-buildx-plugin \
    && rm -rf /var/lib/apt/lists/* /usr/bin/ctr \
    && docker compose version \
    && docker buildx version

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

# ── ffmpeg, ffprobe ──────────────────────────────────────────────────────────
COPY --from=ffmpeg-build /out/ /
RUN set -e; ldd /usr/local/bin/ffmpeg /usr/local/bin/ffprobe > /tmp/ldd; \
    if grep "not found" /tmp/ldd; then exit 1; fi; rm /tmp/ldd; ffmpeg -version | head -1

# ── git + jj (Jujutsu, drives managed repositories) ───────────────────────────
# Restricted to the mrgr group (jails run as mrgr and may use them; .git/.jj stay read-only
# there). The rights are set where the files are made: a later chown would store them twice.
COPY --from=git-build /out/root/usr/local/ /usr/local/
COPY --from=git-build --chown=root:mrgr /out/git /usr/local/bin/git
RUN set -e; [ "$(stat -c '%U:%G %a' /usr/local/bin/git)" = "root:mrgr 750" ]; \
    git --version; ldd /usr/local/libexec/git-core/git-remote-https > /tmp/ldd; \
    if grep "not found" /tmp/ldd; then exit 1; fi; rm /tmp/ldd
ARG JJ_VERSION=0.47.1
RUN set -e; curl -fsSL -o /tmp/jj.tgz "https://github.com/jj-vcs/jj/releases/download/v${JJ_VERSION}/jj-v${JJ_VERSION}-$(uname -m)-unknown-linux-musl.tar.gz"; \
    tar -xzf /tmp/jj.tgz -C /tmp ./jj; install -o root -g mrgr -m 0750 /tmp/jj /usr/local/bin/jj; \
    rm -f /tmp/jj.tgz /tmp/jj; jj --version

# ── log directory ─────────────────────────────────────────────────────────────
RUN mkdir -p /var/log/mrgr && chown mrgr:mrgr /var/log/mrgr

# ── ssh: auto-accept unknown host keys (no interactive prompt) ────────────────
RUN printf "Host *\n  StrictHostKeyChecking no\n  UserKnownHostsFile /dev/null\n" \
    >> /etc/ssh/ssh_config

# ── agent sandbox: nsjail + the root jail launcher ─
COPY --from=nsjail-build /src/nsjail/nsjail /usr/local/bin/nsjail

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
RUN npm install -g @earendil-works/pi-coding-agent@1.7.0 && rm -rf /root/.npm /tmp/node-compile-cache

ENV LC_ALL=C.UTF-8
ENV LANG=C.UTF-8
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# ── fonts ─────────────────────────────────────────────────────────────────────
# The ones playwright's install-deps wants; here they do not depend on requirements.txt.
RUN apt-get update && apt-get install -y --no-install-recommends \
        fonts-freefont-ttf fonts-ipafont-gothic fonts-liberation fonts-noto-color-emoji \
        fonts-tlwg-loma-otf fonts-unifont fonts-wqy-zenhei xfonts-scalable \
    && rm -rf /var/lib/apt/lists/*

# ── bytecode of the Python stdlib ─────────────────────────────────────────────
# The base image ships almost none and /usr/local is read-only in the jails, so without
# this every command there compiles the stdlib modules it imports again.
RUN python3 -m compileall -q /usr/local/lib/python3.12

# ── python virtualenv ─────────────────────────────────────────────────────────
RUN python3 -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# ── agent python dependencies ─────────────────────────────────────────────────
# Installed before the agent source is copied so that agent code changes don't
# invalidate this layer (or the expensive playwright system deps below) —
# only editing requirements.txt does.
WORKDIR /opt/mrgr/agent
COPY requirements.txt /tmp/agent-requirements.txt
# The _lib entries are editable paths for local dev; they're installed above.
RUN sed -i '/^-e /d' /tmp/agent-requirements.txt \
 && pip install --no-cache-dir -r /tmp/agent-requirements.txt \
 # Playwright bundles a second Node.js: link the image's one in its place (a link, because
 # jailed sessions do not get PLAYWRIGHT_NODEJS_PATH).
 && node_bin="$(python -c 'import pathlib, playwright; print(pathlib.Path(playwright.__file__).parent / "driver" / "node")')" \
 && test -f "$node_bin" && ln -sf /usr/bin/node "$node_bin" && playwright --version \
 && rm -rf /root/.cache /tmp/node-compile-cache
# Install what is still missing of playwright's system deps, then tell playwright to use
# the system Chromium binary instead of downloading its own.
RUN playwright install-deps chromium && rm -rf /var/lib/apt/lists/* /tmp/node-compile-cache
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

# ── d (deploy tool, public dtool repo, pinned commit) ────────────────────────
RUN pip install --no-cache-dir "git+https://github.com/fluder/dtool@49dffc70363d7ffd80e60aaa59804d22668b39ce" && rm -rf /root/.cache

# ── shared libraries (baked into the mrgr_lib base image — see _lib/Dockerfile) ─
COPY --from=mrgr_lib:latest /_lib/common        /opt/mrgr/_lib/common
COPY --from=mrgr_lib:latest /_lib/api_interface /opt/mrgr/_lib/api_interface
RUN pip install --no-cache-dir \
    /opt/mrgr/_lib/common \
    /opt/mrgr/_lib/api_interface \
 && rm -rf /root/.cache

# ── chromium policy: explicitly allow CDP / DevTools ─────────────────────────
RUN mkdir -p /etc/chromium/policies/managed
COPY docker/chromium-policies.json /etc/chromium/policies/managed/policies.json

# ── supervisord ───────────────────────────────────────────────────────────────
COPY docker/supervisord.conf /etc/supervisor/supervisord.conf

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

# ── agent ─────────────────────────────────────────────────────────────────────
COPY . /opt/mrgr/agent
# Strip local editable paths before building the wheel (setup.py passes
# requirements.txt to install_requires and setuptools rejects -e entries).
# The bubblewrap check is here because this step is new with every agent change, while the
# bubblewrap step may come from an old cache. "0.12.0~" sorts before every Debian revision of 0.12.0.
RUN v="$(dpkg-query -W -f='${Version}' bubblewrap)" \
 && { dpkg --compare-versions "$v" ge "0.12.0~" \
      || { echo "ERROR: bubblewrap $v is too old, 0.12.0 or newer is needed: raise PACKAGES_DATE" >&2; exit 1; }; } \
 && sed -i '/^-e /d' requirements.txt \
 && pip install --no-cache-dir --no-deps . && rm -rf /root/.cache

# ── supervisord agent config ──────────────────────────────────────────────────
COPY docker/mrgr-agent.conf /etc/supervisor/conf.d/mrgr-agent.conf
COPY docker/mrgr-jaild.conf /etc/supervisor/conf.d/mrgr-jaild.conf
