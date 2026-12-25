# Deployments

Code isn't finished until it runs where it's supposed to. mrgr keeps your environments next to your code, so trying a change, deploying it and reading its logs happen in the same place.

<!-- TODO: desktop and phone screenshots: Deploy → Services, environment dialog -->

## How it fits your day

The agent deployed its change to your dev environment, read the logs, and found a failing migration before you saw anything. Once you've reviewed the fix, you open **Deploy → Services**, choose **Deploy** on the backend service yourself, and open a shell inside the container to double-check. Secrets come from the vault, so they never end up in your repository.

## Environments

An environment says how to run your project: a name, an engine, and optionally a vault for secrets. Open **Configure deployment environments** and choose **Add environment**.

Engines:

- **Docker Compose:** set the **Compose file** (default `docker-compose.yml`), and optionally a **Profile**, an **Env file** and a **Project name**. Runs on the Docker of the machine where the mrgr agent runs.
- **DTool:** for projects with a `_stack/` folder, deployed with mrgr's deploy tool. Pick the **Instance** to deploy to. DTool can also deploy to remote servers.

## Services

**Deploy → Services** lists the services of the selected environment with their status, checked about every 30 seconds while you look at it. A state older than a minute is shown with its time. For each service:

- **Deploy** builds and starts it.
- **Logs** streams its recent output.
- **Terminal** opens a shell inside its container.

Deploy and log output opens in tabs below, and errors show a short message with the full detail one tap away.

## Agents and deployments

An agent can list environments, deploy (including its own workspace, with `--worktree`), stop and restart services, check their status and read logs through `mrgr deployment`. It can't deploy its workspace to production. See [What agents can do in mrgr](agent-access.md) for the full deploy, check and fix cycle.

## Terminals

**Deploy → Terminal → New Terminal**: pick an environment and a service to open a shell in its container, or no service for a plain shell on the agent machine. See [Editor, terminals and git](editor-terminals-git.md#terminals).

## Secrets in a vault

A vault holds the secrets your environments need.

- Create one in the branch selector: switch to **Vault**, then **Configure vault → Add vault**. The vault's files open in the Code explorer.
- Assign a vault to an environment. On deploy, mrgr passes the secrets in:
  - **Docker Compose:** every key becomes an environment variable, and the env file is read from the vault.
  - **DTool:** keys are written into the stack's vault file.

## Where deployments run

- Deployments run on the Docker of your agent machine, or on your own servers through DTool.
- **mrgr.io (planned):** automatically provisioned VPS to deploy to, as a paid add-on.

## Limitations and roadmap

- New environments always start as Docker Compose; the engine isn't detected from the project yet.
- No **Stop** or **Restart** buttons in the UI yet (agents can stop and restart through `mrgr deployment`).
- Vault secrets are stored unencrypted on the agent machine.
- There's no editor for individual vault keys yet; edit the vault's files instead.
