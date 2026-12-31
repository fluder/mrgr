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

With Podman, use the same command with `podman` in place of `docker`. The page **Setup agent** makes the command for both.

## Which machines

The image is there for amd64 and arm64 under the same name. Docker and Podman take the right one by themselves.

| Machine | State |
| --- | --- |
| Linux on amd64 with Docker | works |
| Mac with an Apple chip, with Podman | works, tried with v0.1.12 |
| Mac with Docker Desktop, Mac with an Intel chip, Linux on arm64 | not tried yet |

The Android emulator is not available on arm64, so also not on a Mac with an Apple chip: Google has no emulator for Linux on arm64.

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

On a Mac the socket often belongs to group 0, which is already taken in the container. The agent then uses the socket through a small forwarder inside the container, and you don't need to set anything up. Look at the log with `docker logs mrgr-agent`. This line means that it works:

```
docker socket of the host is in use through a forwarder
```

A line that starts like this means that the agent runs, but without Docker; the rest of the line names the reason:

```
WARNING: Docker is not available in this agent:
```

- `the Docker of the host does not answer`: start Docker on the host. The agent can use it once it answers again; if not, restart the container.
- `the host has no Docker socket at the path mounted to /var/run/docker.sock`: make the socket available on the host. In Docker Desktop, the log names the setting "Allow the default Docker socket to be used" for this. Then remove the container and create it again with the same command; a restart is not enough.
- `the container needs --privileged`: create the container again with `--privileged`.

### DinD (Docker-in-Docker)

Omit the socket mount. The entrypoint starts its own `dockerd` inside the container (source: `agent/docker/entrypoint.sh`). Requires `--privileged`.

Without the Docker socket of the host the agent uses its own Docker. **After a restart of the container this Docker does not start again.** It stays away until you make the container new:

- **With the volume `mrgr_docker`** (see [Without the Docker socket](#without-the-docker-socket-dind)): remove the container and run the same command again, with the volume line. The images, containers and data of the inner Docker come back.
- **Without this volume:** remove the container and run the same command again. All images, containers and databases of the inner Docker are lost. The other named volumes of the agent stay.

The volume keeps the data, but it does not repair the restart itself. To avoid this, pass the Docker socket of the host.

## `--privileged`

**Required** in both modes: without it the sandbox of the coding agents can't start, so no agent can be set up. In DinD mode `dockerd` needs it too.

It also makes cgroupfs writable: the entrypoint creates per-jail cgroups under `mrgr/jails/` so each coding agent session has its own memory limits and OOM isolation.

**Security note:** with the Docker socket mounted, the container controls the host's Docker daemon, which is root on the host in practice; `--privileged` alone also gives the container broad access to the host. Run mrgr on a dedicated machine or VM. Omitting the socket mount (DinD) keeps your deployments off the host's Docker, but still needs `--privileged`. See [Security model](security.md).

## Resource sizing

The agent container runs Chromium for the live browser, plus one or more jailed coding-agent processes. There is no container-level memory limit by default; size for at least 3 GB free on the host.

The live browser (Chromium) adds significant memory. If you cap the container with `docker run --memory`, give it 6 GB or more when you open many browser sessions or run large builds.

CPU: no hard limit. Browser rendering and compilation benefit from multiple cores; 4+ cores recommended for a smooth experience.

## Upgrading

Get the new image, stop and remove the old container, then run the same command again. mrgr's data is in named volumes and survives container recreation. In DinD mode, the data of the inner Docker survives only with a volume of its own, see below.

```bash
docker pull ghcr.io/fluder/mrgr-agent:latest
docker stop mrgr-agent
docker rm mrgr-agent  # without -v
docker run -d --name mrgr-agent ...  # same command as before, with the mrgr_docker line if you use it
```

ACP adapters in `/home/mrgr/.npm` are re-used from the volume; they do not need to be re-downloaded.

### Without the Docker socket (DinD)

This part is only for an agent that runs without the Docker socket of the host. With the socket you don't need it.

The inner Docker's data (images, containers and the volumes of your deployments, such as databases) is not in the volumes `mrgr_home`, `mrgr_workspace` and `mrgr_data`. To keep it across upgrades, add a named volume to the `docker run` command from the start: `-v mrgr_docker:/var/lib/docker`. The command is then:

```bash
docker run -d --name mrgr-agent --restart unless-stopped \
  --privileged \
  -e MRGR_API_URL=https://mrgr.io \
  -e MRGR_TOKEN=<your-token> \
  -v mrgr_docker:/var/lib/docker \
  -v mrgr_home:/home/mrgr \
  -v mrgr_workspace:/workspace \
  -v mrgr_data:/mrgr \
  ghcr.io/fluder/mrgr-agent:latest
```

- **Before every upgrade,** with or without this volume: save your databases and whatever else you need before you remove the old container.
- **If you use the volume,** run the command with the volume line again. Without that line the new container starts with an empty Docker.
- **If you add the volume only now,** the inner Docker begins empty once, so save your data first.

`docker rm` without `-v` deletes no volume. `docker rm -v mrgr-agent` deletes the unnamed volumes of the container: without `mrgr_docker`, the data of the inner Docker is in one of them and is **deleted for good**. Named volumes stay in both cases, `mrgr_docker` too.

The inner Docker also does not start again after a restart of the container, see [DinD](#dind-docker-in-docker).

## Build the image yourself

You can build the agent image from the source and run it without the image from the GitHub registry. The build still downloads its parts from the internet: the Python base image, system packages, npm and Python packages, and a few tools from GitHub.

### What you need

- **Docker** with BuildKit, which is the default since Docker 23.0, and **git**.
- **Disk:** about 10 GB free (an estimate). The finished image takes about 2.3 GB. In our test on amd64, the two images and the build cache took about 3.6 GB together.
- **Time and memory:** about 5 minutes on a machine with 4 CPUs, 16 GB of memory and a fast connection. With 1.5 CPUs and 4 GB of memory it took about 11 minutes. We have not tested less memory than that.

### Build

```bash
git clone https://github.com/fluder/mrgr.git
cd mrgr
docker build -t mrgr_lib:latest _lib
docker build -t mrgr-agent -f agent/Dockerfile agent
```

Run the two builds in this order. The first one makes a small helper image, and the second one copies files from it. Keep the name `mrgr_lib:latest`: the second build looks for exactly this name.

This builds the newest state, the `main` branch. To build a fixed version, check out its tag before the two builds. `git tag` lists all versions.

```bash
git checkout v0.1.12
```

### Start

This is the usual start command, only the image in the last line is different:

```bash
docker run -d --name mrgr-agent --restart unless-stopped \
  --privileged \
  -e MRGR_API_URL=https://mrgr.io \
  -e MRGR_TOKEN=<your-token> \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v mrgr_home:/home/mrgr \
  -v mrgr_workspace:/workspace \
  -v mrgr_data:/mrgr \
  mrgr-agent
```

Docker finds `mrgr-agent` on your machine and does not download it. If a container with the name `mrgr-agent` already runs, remove it first, as described under [Update](#update). With Docker Compose, set `image: mrgr-agent` in `docker-compose.hybrid.yml`.

### Update

In the `mrgr` folder, get the newest state and build both images again:

```bash
git checkout main
git pull
docker build -t mrgr_lib:latest _lib
docker build -t mrgr-agent -f agent/Dockerfile agent
```

Then remove the old container and run the [start command](#start) again:

```bash
docker rm -f mrgr-agent
```

Everything in the volumes `mrgr_home`, `mrgr_workspace` and `mrgr_data` stays: your settings and logins, the project code, the repositories and the sessions. If you run without the Docker socket (DinD), first read [Without the Docker socket](#without-the-docker-socket-dind): the data of the inner Docker stays only with the volume `mrgr_docker`.

Docker reuses the steps that did not change, so system packages such as Chromium can stay old. To load them again, add `--no-cache` to the second build. Do not add `--pull` there: Docker would look for `mrgr_lib` in a registry, where it does not exist.

### Processor: amd64 and arm64

Docker builds for the processor of the machine it runs on, so build on the machine where the agent will run. What is tried on which processor: [Which machines](#which-machines).

### If `mrgr_lib` is not found

The second build needs the builder that comes with Docker, because it sees the images on your machine. A builder with the driver `docker-container` does not see them, and the build stops with an error about `mrgr_lib:latest`. List your builders; the selected one has a `*`:

```bash
docker buildx ls
```

If the driver of the selected one is not `docker`, go back to the default builder and run both builds again:

```bash
unset BUILDX_BUILDER
docker buildx use default
```

## Third-party software built from source

These programs in the image are built from their unchanged source. The build steps are in [`agent/Dockerfile`](../agent/Dockerfile).

- **ffmpeg 8.1.4** (`ffmpeg`, `ffprobe`), licensed under the GPL, version 2 or later. Source: [ffmpeg-8.1.4.tar.xz](https://ffmpeg.org/releases/ffmpeg-8.1.4.tar.xz). The licence texts are in the image in `/usr/share/doc/ffmpeg`. It uses x264 (GPL, version 2 or later) from the unchanged Debian package `libx264-164`; its source is at [Debian](https://packages.debian.org/source/bookworm/x264).
- **git 2.47.3**. Source: [v2.47.3.tar.gz](https://github.com/git/git/archive/refs/tags/v2.47.3.tar.gz).
- **nsjail 3.4**. Source: [google/nsjail, tag 3.4](https://github.com/google/nsjail/tree/3.4).
