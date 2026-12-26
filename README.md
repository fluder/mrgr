# mrgr

**Fewer agents, better code.**

Ten agents write ten times the code, and there's still only one of you to understand it. mrgr is built for moving between your projects and staying on top of each one: step in, see what the agent did, read the diff, click through the running app in a real browser, deploy, move on to the next.

No app store and no desktop to pair with. Open mrgr in your phone's browser, add it to your home screen, and you have a full-screen app with your whole dev environment in it.

![Pizza demo film](docs/assets/pizza-film.gif)

*Recorded demo with cut waiting times: one wish on the phone, a small team builds, tests and fixes a pizza order page, then review and land.*

<!-- TODO: screenshot or GIF from a phone: agent chat → review → streamed browser -->

> **Status: alpha.** mrgr is built by a single maintainer and has no automated test suite yet. Expect rough edges and breaking changes.

## Features

- **[Built for phones, not just viewable on them.](docs/features/mobile.md)** Installs from the browser as an app (PWA) on phones, tablets and desktops. The full UI works on a touchscreen: chat, review, editor, terminals, live browser and deploys. In the editor and terminals, mrgr's own on-screen keyboard replaces the phone's native one.
- **[Review change by change.](docs/features/projects-and-review.md)** Agents never write into your branch. Each session hands in its work as a list of named changes: you land what you approve, send the rest back to the agent with a reason, or drop it. Changes that don't apply are marked, not blocking, and your last action can be undone.
- **[Agents check their own work.](docs/features/agent-access.md)** Through the `mrgr` command an agent deploys its workspace to a dev environment, drives the live browser, reads terminals and logs, and fixes what breaks before it hands the work in. You can watch every step live.
- **[A small team, not a swarm.](docs/features/teams.md)** A fixed team you define once, each member with its own job, agent and model and its own chat with you. Members pass work to each other as tasks on a task board, within the rounds and token limits you set. Agents never add other agents.
- **[Push notifications.](docs/features/mobile.md#notifications)** Your phone tells you when an agent finishes, fails or has changes ready for review, and when a team member writes to you.
- **[Live browser.](docs/features/live-browser.md)** A real Chromium runs next to your code and streams to your screen, so you can try the app you're building from wherever you are.
- **[Deploys.](docs/features/deployments.md)** Deployment environments (Docker Compose and others), with secrets kept in a vault, in the same UI.
- **[Any ACP coding agent.](docs/features/agents.md)** Claude, Codex, Gemini CLI, OpenCode and others from the [Agent Client Protocol](https://agentclientprotocol.com) registry, installed and logged in from the UI.
- **[The usual tools.](docs/features/editor-terminals-git.md)** Monaco editor, terminals that keep running when you disconnect, and git (branches, commits, push and pull).

More in [Features in detail](docs/features/index.md).

## How it runs

You run one container, the mrgr agent, on your own machine or VPS. mrgr.io hosts the backend and the web app; your agent connects out to it, so it needs no open inbound port.

- **On your machine:** your code, terminals, agent sessions and their chat history, the live browser's Chromium and your deployments.
- **On mrgr.io:** your account, your list of projects and settings, and the relay between your browser and your agent. Session traffic passes through it (see [Security](#security)).
- **Cost:** free. Paid add-ons are planned for things that cost real money to run: traffic for live browser streaming and automatically provisioned VPS for deployments. See [mrgr.io](docs/mrgr-io.md) for details.

<!-- TODO: link pricing once decided -->

## Quickstart

You need a Linux machine (or a VPS) with Docker.

1. Sign up at [mrgr.io](https://mrgr.io) and open **Account → Setup agent** to get your token.
2. Start the agent container:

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

   **Ubuntu 23.10 and newer:** AppArmor blocks the sandbox of the coding agents there, so no agent can be set up until you change this setting on the host (not in the container):

   ```bash
   echo 'kernel.apparmor_restrict_unprivileged_userns = 0' | sudo tee /etc/sysctl.d/60-mrgr.conf
   sudo sysctl -p /etc/sysctl.d/60-mrgr.conf
   ```

   This loosens a protection for the whole host, not only for mrgr. How to check the setting and undo it: [Ubuntu 23.10 and newer](docs/getting-started.md#ubuntu-2310-and-newer-allow-the-sandbox).

3. Open [mrgr.io](https://mrgr.io). Your agent shows up as connected; create a project and pick a coding agent to start.

`--privileged` is required: without it the sandbox of the coding agents can't start, so no agent can be set up. It also enables each sandbox's memory limits.

**Security note:** running with `--privileged` and the Docker socket mounted gives the container root access to the host's Docker daemon — treat the host machine as fully trusted by the agent. Run mrgr on a dedicated machine or VM, or omit the socket mount to keep deployments off the host's Docker (DinD mode, still `--privileged`). See [Security model](docs/security.md).

The Docker socket mount lets mrgr run deployments using the host's Docker daemon. Leave it out and the container starts its own Docker daemon in DinD mode instead (requires `--privileged`).

A Docker Compose version is in [docker-compose.hybrid.yml](docker-compose.hybrid.yml).

More details, including volumes, resource sizing and upgrading: [Running the agent container](docs/agent-container.md).

## Security

mrgr gives coding agents a lot of power. Read this before you run it:

- **Agents act without asking.** Their tool calls are approved automatically: they edit files and run commands in their own workspace, and use the live browser, terminals and dev deployments through the `mrgr` command, which enforces its own rules (for example, no deploying a workspace to production). Each session runs in a sandbox, and nothing reaches your branch until you review it.
- **The Docker socket is root access.** With the host Docker socket mounted, anything running in the agent container can control the host's Docker, which in practice means root on the host. Run mrgr on a machine or VM dedicated to it, or leave out the socket mount (`--privileged` is still required).
- **Hybrid mode relays your session through mrgr.io.** Code, terminals and agents run and are stored on your machine, but traffic between your browser and your agent (including code, terminal output and agent chats) passes through mrgr.io. It is not end-to-end encrypted today.

Details: [Security model](docs/security.md).

## Documentation

- [Getting started](docs/getting-started.md)
- [Running the agent container](docs/agent-container.md)
- [Features in detail](docs/features/index.md)
- [Security model](docs/security.md)
- [Architecture](docs/architecture.md)

## Contributing

[Issues](https://github.com/fluder/mrgr/issues) and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setting up a development environment.

## License

Copyright (C) 2026 Andrii Bohomolov

[AGPL-3.0-or-later](LICENSE)
