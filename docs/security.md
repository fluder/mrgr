# Security model

mrgr runs coding agents on your machine and gives them real tools: a shell, a browser, your deployments. This page describes what that means for your machine, your code and your secrets, so you can decide where and how to run it. mrgr is **alpha** software: treat it as you would any early tool that executes code on your behalf.

To report a vulnerability, see [SECURITY.md](../SECURITY.md) (GitHub private advisories, not public issues).

## Agents act without asking

- An agent's tool calls are **approved automatically**: it edits files, runs commands, and uses the live browser, terminals and deployments without asking you first. There are no per-action approvals yet.
- **Read-only mode** in the Agent pane refuses the agent's edit, delete and move actions, but its shell commands still run.
- The `mrgr` command that agents use to reach mrgr's features enforces its own rules; for example, an agent can deploy its own workspace to a test environment, but never to production.
- **Your branch is protected by review, not by the sandbox.** Agents work in their own workspaces; nothing lands in your branch until you approve it in Review. But anything an agent can reach while it works (the network, a dev deployment, a terminal you opened) it can change.

Assume that anything an agent reads, including web pages and files from the internet, can try to steer it (prompt injection).

## Sandboxes (jails)

Each agent session, agent login and live browser runs in its own jail. **Settings → Sandbox** shows the engine in effect:

- **fence** (the container default): [Fence](https://github.com/fencesandbox/fence), i.e. bubblewrap namespaces, seccomp and Landlock, with network access through host-side proxies.
- **nsjail**: namespaces, seccomp and a separate network namespace per jail, filtered by the kernel.
- **none**: no jail. Don't use it on a machine you care about.

What jails do:

- Limit which folders an agent can write to: its workspace and its own home, not other projects or mrgr's data. A project's `.git`/`.jj` folders are read-only inside the jail, and system folders are read-only or hidden.
- Keep the Docker command and socket out of reach of the agent.
- Limit the network for agent sessions: traffic to private addresses, loopback and cloud metadata endpoints is blocked.
- Keep mrgr's own credentials (such as the agent's `MRGR_TOKEN`) out of the jail's environment.

What they don't do:

- **Provider API keys are visible to the agent.** The keys you give an agent (Anthropic, OpenAI, …) are in its environment so it can work; an agent that is steered by a malicious prompt can read and send them out. Use keys with spending limits.
- **Live browsers have open network access by default** (setting `MRGR_BROWSER_NET`), so they can reach your dev servers.
- A jail is a defence layer, not a guarantee. Kernel or sandbox bugs, and mistakes in mrgr's own policy, can break it.

## The agent container is root on its host

The agent container needs `--privileged` (to run the jails) and, unless it runs its own Docker daemon, the host's Docker socket (to run your deployments with the host's Docker). Both mean that **a process that escapes into the agent container can control the host**: the Docker socket is root on the host in practice.

So:

- Run mrgr on a **machine or VM dedicated to it**, not on your workstation or a server with other important data.
- Don't put credentials on that machine that you wouldn't give to the agents.

## What mrgr.io sees

Your code, terminals and agents run and are stored on your machine, and the backend and web app are hosted on mrgr.io. Traffic between your browser and your agent is **relayed through mrgr.io and is not end-to-end encrypted**. mrgr.io can see the session traffic that passes through it: file contents you open, diffs, terminal output, agent chats, and the live browser stream when it uses mrgr.io's streaming server.

## Deployment secrets

Secrets for your deployments live in mrgr's vaults on the agent machine, unencrypted on disk. When you open a vault file in the web app, its contents pass through the mrgr.io relay like any other file. Protect the machine accordingly.

## Accounts and tokens

- The agent connects to the backend with a token from **Account → Setup agent**. Anyone with that token can act as your agent, so keep it secret, like a password.
- Sign-in uses email and password.
