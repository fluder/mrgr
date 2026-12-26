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

An agent can list environments, deploy (including its own workspace, with `--worktree`), stop and restart services, check their status and read logs through `mrgr deployment`. It can deploy, stop and restart only where you turn on **Allow agents to manage** in the environment's settings; leave it off for production. The switch is off for a new environment, and an older one where it was never set follows **Allow agent worktree deploys**, the switch for deploying an agent's own workspace. See [What agents can do in mrgr](agent-access.md) for the full deploy, check and fix cycle.

A restart starts a service again as it was last built. Changed code, vault secrets or deployment settings arrive only with a deploy.

With DTool, a deploy or restart waits up to 120 seconds for the service to become ready; one that needs longer ends as failed, although it goes on starting on the server.

`mrgr deployment <env> bootstrap` sets up the server of an environment from the project's branch, when its deployment engine can do that. Use it only for a fresh server: on one in use it can reboot it and restart its services, and with DTool it closes the Kubernetes ports to the outside. You can start it for every environment, an agent only where you allow agents to manage the environment, and never for production. **Stop** ends the run in mrgr, but not a command that is already running on the server.

With `mrgr deployment <env> ssh` an agent opens a terminal on a server of a DTool environment, which you can see too, and runs its commands in it. This works only where you switched on **Allow agents to manage** in the environment's settings. The terminal stays open with its text after the agent has finished, until you or an agent closes it. Its connection ends when you switch that off, change the environment's engine, server or vault, remove the environment, or remove the team member who opened it; the text stays readable. The agent is root on that server and can read everything on it.

## Terminals

**Deploy → Terminal → New Terminal**: pick an environment and a service to open a shell in its container, or no service for a plain shell on the agent machine. See [Editor, terminals and git](editor-terminals-git.md#terminals).

## Secrets in a vault

A vault holds the secrets your environments need.

- Create one in the branch selector: switch to **Vault**, then **Configure vault → Add vault**. The vault's files open in the Code explorer.
- Assign a vault to an environment. On deploy, mrgr passes the secrets in:
  - **Docker Compose:** every key becomes an environment variable, and the env file is read from the vault.
  - **DTool:** keys are written into the stack's vault file.

### Vaults for agents

Tick **Agents may use and manage** in a vault's settings to let the agents of the project use it. Only you can set it. In such a vault agents read, write and delete everything, and its values can appear in chats and logs, so keep only secrets of test environments in it. A private key is not shown to them, but they can use and delete it. Of other vaults agents see only the name.

- An environment that agents may manage takes only a marked vault, or none.
- A vault keeps its mark while agents manage an environment with it.
- One vault can serve several environments. With DTool these then share the server key (`root.pem`), so its public line has to be on each server, and every value that your stack does not look up per environment, such as app secrets. A mistake in `vault.yml` reaches all of them.
- `mrgr vault set` changes one value in `vault.yml` and keeps the others; `mrgr vault write` replaces the whole file. Both refuse a `vault.yml` that is not valid YAML.

Environments from before this rule go on working until you change their settings. With a marked vault, agents can add a DTool environment themselves (`mrgr deployment add`), never one called prod, and remove only those that agents added and still manage.

## Where deployments run

- Deployments run on the Docker of your agent machine, or on your own servers through DTool.
- **mrgr.io (planned):** automatically provisioned VPS to deploy to, as a paid add-on.

## Limitations and roadmap

- New environments always start as Docker Compose; the engine isn't detected from the project yet.
- No **Stop** or **Restart** buttons in the UI yet (agents can stop and restart through `mrgr deployment`).
- Vault secrets are stored unencrypted on the agent machine.
- There's no editor for individual vault keys yet; edit the vault's files instead.
