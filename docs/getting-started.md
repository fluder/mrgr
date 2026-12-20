# Getting started (hybrid)

This guide walks you through the hybrid setup: you run the agent container, mrgr.io provides the backend and web app. Your code stays on your machine; session traffic passes through mrgr.io (see [mrgr.io](mrgr-io.md) for what that means).

## 1. Create an account

Go to [mrgr.io](https://mrgr.io), open **Sign up**, enter your name, email and password, and click **Create account**.

## 2. Get your auth token

Open the account menu (your avatar in the activity bar) and choose **Setup agent**. Copy the token under **Your auth token**.

The dialog also suggests `pip install mrgr-agent`; that package isn't published. Use the container below.

## 3. Start the agent container

You need a Linux machine (or VPS) with Docker.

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

Replace `<your-token>` with the token from step 2.

`--privileged` is recommended (enables per-jail cgroup memory limits) and required if you omit the Docker socket mount (DinD mode). The socket mount gives the container control of the host's Docker, so use a machine or VM dedicated to mrgr; see the [security model](security.md). [Running the agent container](agent-container.md) has the details on modes, volumes and resource sizing.

## 4. Wait for the agent to connect

Reload mrgr.io. You land on the **Projects** screen; once your agent is connected, **Clone** becomes available and **Browse** shows the agent's folders. If that hasn't happened after a minute, check the container logs:

```bash
docker logs mrgr-agent
```

## 5. Create a project

There are two ways to open a project:

**Clone a repository:**
1. On the **Projects** screen, switch to the **New** tab.
2. Under **Clone repository**, paste a URL such as `https://github.com/owner/repo.git` or `git@host:owner/repo.git` (pick an **SSH key** for private repositories, see below).
3. Click **Clone**.

The hint says: "Managed with jj: every agent session gets its own workspace and hands in changes for review. The remote stays plain git."

**Open a local folder:**
On the **Projects** screen, switch to the **Browse** tab, pick a folder inside `MRGR_ROOT_FOLDER` (`/workspace` by default) and choose **Open as managed** (workspaces and change-by-change review, like a clone) or **Open as new project** (plain git).

### Private repositories (SSH key)

For SSH-authenticated remotes, add your SSH key before cloning:

1. Open **Account menu → Settings**.
2. Go to the **Keys** tab (`settings_tab_ssh_keys`).
3. Click **Add new key** → **New SSH key**.
4. Paste your private key into the **Private key** field (or **Upload file**).
5. Give it a name (e.g. `deploy key`) and click **Add key**.

Then when cloning, pick your key from the **SSH key** dropdown in the Clone repository dialog.

## 6. Connect a coding agent

Coding agents (Claude, Codex, Gemini CLI, and others) are installed separately from the ACP registry (source: `agent/agent/infra/engines/agent/acp/registry.py`, registry URL `https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json`).

1. Open **Account menu → Settings**.
2. Go to the **Agents** tab.
3. If no agents are installed you'll see "No agents installed yet." Click **Install agent**.
4. Pick an agent from the **Select agent** dropdown and click **Install**. The agent is downloaded into the agent container's volumes (`/home/mrgr/.npm` for Node-based adapters, `/mrgr/acp` for binaries) and survives restarts.
5. If it shows **Not authenticated**, click **Authenticate** and follow the **Log in to …** flow, or use **Other login methods** (e.g. an API key as an environment variable). Some logins open a page in a live browser next to the agent.
6. Once the status shows **Ready** (or **Ready · N models**), the agent is available in your projects.

## 7. Start a session

Open a project and the Agent pane. Pick the agent under **Backend** (and a **Model** if it offers several), then type a task.

The agent edits files and runs commands in its own workspace, inside a sandbox. When it hands its work in, the changes appear in **Review → Agent changes** as named changes. Everything you've seen is approved by default; reject a file or change with a reason to send it back to the agent, or drop it. Nothing lands in your branch until you **Submit**. See [Projects and review](features/projects-and-review.md).
