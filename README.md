# mrgr

**Run a team of AI coding agents from a chat.**

Make a team of agents that build and maintain your codebase. Message them in the app or from Telegram, the way you would message colleagues. They plan the work, write the code, test it and report back. Nothing reaches your branch until you have reviewed it.

<p>
  <img src="docs/assets/game-desktop.gif" width="76.18%" align="top" alt="mrgr on desktop: one wish to the Lead, the team fixes a bug in a small game, adds a blue second player, you review, send one change back, land, and Devops deploys">
  <img src="docs/assets/game-phone.gif" width="22%" align="top" alt="the same story on a phone: board, bug, wish, review with a send-back, deploy, QA, two players">
</p>

**How it runs.** The app at [mrgr.io](https://mrgr.io) (or self hosted) is where you talk to the team and review their work. It is a web app (PWA) that installs from the browser on iPhone, Android and desktop, with push notifications. The work itself happens on your own machine, in a runner container that you start with Docker.

**Set it up by talking.** Tell the team your rules and preferences. Give each member a role and agree how work moves between them: who plans, who builds, who tests, what needs your approval and how they report to you. They will hand tasks to each other on a shared task board, where you see who is doing what, and sort out questions among themselves, like a real team. Give them routines as well, and work arrives without you: tests every night, a look at the servers every week, a check for new CVEs.

**What the team works with**

- **Memory** for your rules, your preferences and what they learned, per member and project
- **Task board** that shows who is doing what
- **Managed repository** built on [jj](docs/projects-and-review.md), so parallel agents do not step on each other’s changes
- **Code review** where you approve, reject or comment before anything lands
- **Deploys** to your environments, with status and logs to check their own work
- **Live terminals and browsers** you can watch and take over

**Fits your setup**

- **Bring your own agent:** Claude, Codex, Gemini CLI, OpenCode or any other that speaks [ACP](docs/agents.md)
- **Deploy your way:** Docker Compose and other engines, with secrets in a vault
- **Sandboxed by default:** every agent session runs in its own [jail](docs/security.md#sandboxes-jails)

**Tune your team**

- **Every member is different:** its own role, instructions, agent, model and reasoning effort, even one model for talking to you and another for the work
- **Open memory:** read, search and edit what a member has learned, export it and import it into another member or project
- **Your limits:** daily token budgets, how much context a session keeps, how many messages members exchange before they wait for you

## Quickstart

You need a Linux machine (or a VPS) with Docker, or a Mac with an Apple chip and Podman. What is tried and what is not: [Which machines](docs/agent-container.md#which-machines).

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

**Security note:** `--privileged` and the Docker socket are for mrgr itself: it needs them to start the sandboxes and to run your deployments. The coding agents do not get them. Each one runs in its own jail, without root, without the Docker socket and without access to your other projects.

This holds with the default settings and as long as you do not open a terminal in the container, which agents can type into. Still, run mrgr on a dedicated machine or VM. Details and limits: [Security model](docs/security.md).

A Docker Compose version is in [docker-compose.hybrid.yml](docker-compose.hybrid.yml).

More details, including volumes, resource sizing and upgrading: [Running the agent container](docs/agent-container.md).

### Build the image yourself

You can build the agent image from the source instead of using the one from the GitHub registry:

```bash
git clone https://github.com/fluder/mrgr.git
cd mrgr
docker build -t mrgr_lib:latest _lib
docker build -t mrgr-agent -f agent/Dockerfile agent
```

Then use the start command from step 2 with `mrgr-agent` as the last line, instead of `ghcr.io/fluder/mrgr-agent:latest`. The full command, what the build needs and how to update: [Build the image yourself](docs/agent-container.md#build-the-image-yourself).

## Documentation

- [Getting started](docs/getting-started.md)
- [Running the agent container](docs/agent-container.md)
- [Security model](docs/security.md)

## Contributing

[Issues](https://github.com/fluder/mrgr/issues) and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setting up a development environment.

## License

Copyright (C) 2026 Andrii Bohomolov

[AGPL-3.0-or-later](LICENSE)
