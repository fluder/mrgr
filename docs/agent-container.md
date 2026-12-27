# Running the agent container

The mrgr agent runs as a single Docker container. This page covers environment variables, volumes, Docker access modes, and resource sizing.

## Quickstart

```bash
docker run -d --name mrgr-agent --restart unless-stopped \
  --privileged \
  -e MRGR_API_URL=https://mrgr.io \
  -e MRGR_TOKEN=<your-token> \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v mrgr_home:/home/mrgr \
  -v mrgr_workspace:/workspace \
  -v mrgr_data:/mrgr \
  ghcr.io/fluder/mrgr-agent:latest
```

Get your token at **Account → Setup agent** on mrgr.io.

This runs the agent with both the host Docker socket and `--privileged`; see [Docker access modes](#docker-access-modes) for the alternatives and [the security model](security.md) for what that means for the host.

## Environment variables

Source: `agent/Dockerfile`.

| Variable | Default | Description |
|---|---|---|
| `MRGR_API_URL` | _(empty — required)_ | URL of the mrgr backend: `https://mrgr.io`. |
| `MRGR_TOKEN` | _(empty — required)_ | Agent auth token from the backend. |
| `MRGR_ROOT_FOLDER` | `/workspace` | Path inside the container where project code lives. |
| `PUID` | `1000` | Host user UID to map the in-container `mrgr` user to. Set to your host user's UID to avoid permission issues on bind mounts. |
| `PGID` | `1000` | Host user GID (same note as PUID). |
| `MRGR_JAIL_ENGINE` | `fence` | Sandbox engine for coding agents, logins and browsers: `fence`, `nsjail`, `auto`, or `none` (unjailed). **Settings → Sandbox** can override it for the whole agent (all sessions). |
| `MRGR_BROWSER_NET` | `open` | Browser [jail](security.md#sandboxes-jails) network policy: `open` (any traffic, including UDP/WebRTC and private addresses) or `strict` (public HTTP/HTTPS only via egress proxy). Agent, login and terminal jails are always strict. |
| `MRGR_DATA_ROOT` | `/mrgr` | Root directory for all runtime data (repositories, deployments, sessions). |
| `MRGR_AGENT_SESSIONS_PATH` | `/mrgr/agent_sessions` | Path for agent session files. |
| `MRGR_LOCAL_STORAGE_FOLDER` | `/mrgr/local_storage` | Local storage for mrgr internals. |
| `MRGR_BROWSER_STREAM_TIMEOUT` | `60` | Seconds before an idle live-browser stream disconnects. |
| `MRGR_AGENT_USER` | `agent` | Legacy; today it only makes agent processes and their logins use `HOME=/home/mrgr`. Leave as is. |
| `MRGR_CORE_MEMORY_MIN` | `300M` | cgroup `memory.min` reservation for mrgr core processes (entrypoint sets this when cgroupfs is writable). |
| `MRGR_EXTRA_CA` | _(unset)_ | Path inside the container to a PEM file with extra CA certificates to trust at runtime, e.g. the CA of a TLS-intercepting proxy. The entrypoint adds it to the system bundle (curl, git, apt) and exports `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `PIP_CERT` and `NODE_EXTRA_CA_CERTS` (Python, pip, Node), which also reach agent sandboxes and terminal shells. The in-app browser (Chromium ignores the system bundle) gets the certificates in its NSS database (`~/.pki/nssdb`, via `certutil`) when it starts. If the file is missing or unreadable, a log line says so and the agent starts without it. Unset: no change. |

To trust an extra CA, mount the PEM file read-only and point `MRGR_EXTRA_CA` at it:

```bash
podman run ... -v ./ca.pem:/etc/mrgr/extra-ca.pem:ro -e MRGR_EXTRA_CA=/etc/mrgr/extra-ca.pem <image>
```

This is separate from the optional build-time `ca` secret of a private image variant, which is trusted only while the image is built.

## Volumes

| Mount point | Named volume (example) | What it holds |
|---|---|---|
| `/home/mrgr` | `mrgr_home` | User home: `.claude` config, `.mrgr/extensions`, [ACP](agents.md) adapter cache (`~/.npm` — coding agents and their CLIs, e.g. the Claude adapter with its Claude Code binary, are downloaded here on first use, not baked into the image). |
| `/workspace` | `mrgr_workspace` | Project code that agents work on. This is `MRGR_ROOT_FOLDER`. |
| `/mrgr` | `mrgr_data` | All runtime data: repositories, deployments, agent sessions, local storage. A single volume covers everything under `MRGR_DATA_ROOT`. |

You can use named volumes (as above) or host-path bind mounts. On startup the entrypoint (`agent/docker/entrypoint.sh`) gives `/mrgr` with everything in it to `PUID:PGID`. For `/home/mrgr` and `/workspace` it changes only the folder itself, and only when it belongs to root (`/home/mrgr` also when `PUID` changes the user's UID). It does not touch what is inside these two, and leaves a `/workspace` of any other user as it is: set the owner of those files yourself, also after you change `PUID`.

## Docker access modes

The agent needs Docker to run your deployments (jails don't use Docker). Two modes:

### Socket pass-through (default)

Mount the host's Docker socket:

```
-v /var/run/docker.sock:/var/run/docker.sock
```

The agent uses the host's Docker daemon. The entrypoint syncs the in-container `docker` group GID to match the socket's GID (source: `agent/docker/entrypoint.sh`), so the `mrgr` user can reach the socket.

### DinD (Docker-in-Docker)

Omit the socket mount. The entrypoint starts its own `dockerd` inside the container (source: `agent/docker/entrypoint.sh`). Requires `--privileged`.

## `--privileged`

**Required** in both modes: without it the sandbox of the coding agents can't start, so no agent can be set up. In DinD mode `dockerd` needs it too.

It also makes cgroupfs writable: the entrypoint creates per-jail cgroups under `mrgr/jails/` so each coding agent session has its own memory limits and OOM isolation.

**Security note:** with the Docker socket mounted, the container controls the host's Docker daemon, which is root on the host in practice; `--privileged` alone also gives the container broad access to the host. Run mrgr on a dedicated machine or VM. Omitting the socket mount (DinD) keeps your deployments off the host's Docker, but still needs `--privileged`. See [Security model](security.md).

## Resource sizing

The agent container runs Chromium for the live browser, plus one or more jailed coding-agent processes. There is no container-level memory limit by default; size for at least 3 GB free on the host.

The live browser (Chromium) adds significant memory. If you cap the container with `docker run --memory`, give it 6 GB or more when you open many browser sessions or run large builds.

CPU: no hard limit. Browser rendering and compilation benefit from multiple cores; 4+ cores recommended for a smooth experience.

## Upgrading

mrgr's data is in named volumes and survives container recreation. In DinD mode, the data of the inner Docker does not, see below.

```bash
docker pull ghcr.io/fluder/mrgr-agent:latest
docker rm -f mrgr-agent
docker run -d --name mrgr-agent ...  # same command as before
```

In DinD mode, the inner Docker's data (images, containers and the volumes of your deployments, such as databases) is not in the named volumes: the new container starts without it, so back up what you need first. `docker rm` without `-v` leaves it behind in an unnamed volume; `docker rm -f -v mrgr-agent` **deletes it for good** and keeps the named volumes.

To keep it across upgrades, add a named volume to the `docker run` command from the start: `-v mrgr_docker:/var/lib/docker`.

ACP adapters in `/home/mrgr/.npm` are re-used from the volume; they do not need to be re-downloaded.
