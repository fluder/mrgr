# mrgr documentation

Guides for running mrgr, the features in detail, and reference pages for contributors.

## Running mrgr

- [Getting started (hybrid)](getting-started.md): run the agent container; mrgr.io provides the backend and web app.
- [Running the agent container](agent-container.md): environment variables, volumes, Docker access modes and resource sizing.
- [mrgr.io — the hosted service](mrgr-io.md): what the hosted service does, what traffic passes through it, what is free versus paid.
- [Configuration reference](configuration.md): environment variables of the agent container.
- [Security model](security.md): what running coding agents with real tools means for your machine, your code and your secrets.

## Features

- [Features](features/index.md): overview of moving between projects and staying on top of each one.
- [Coding agents](features/agents.md): the ACP agents you already use, and what they do.
- [What agents can do in mrgr](features/agent-access.md): the live browser, terminals, deployments and logs, so an agent can check its own change.
- [Projects and review](features/projects-and-review.md): each session hands its work in as a short list of named changes to review.
- [Teams](features/teams.md): a small, fixed group of agents, each with a job and its own chat with you.
- [Live browser](features/live-browser.md): a real Chromium next to your code, streamed to your screen.
- [Deployments](features/deployments.md): your environments next to your code: try a change, deploy it, read its logs.
- [Editor, terminals and git](features/editor-terminals-git.md): the everyday tools, as easy on a phone.
- [On your phone](features/mobile.md): the phone layout as a first-class way of working.
- [Tech debt you can see](features/tech-debt.md): `TODO` / `FIXME` comments collected into one list.

## For contributors

- [Architecture](architecture.md): which services exist, how the browser talks to the agent, how the agent's code is layered.
- [Project structure & developer guide](structure.md): the folder-by-folder tour.
- [App model ↔ frontend integration](app-model-frontend-integration.md): how agent-side app models are defined, synchronized to the frontend and called back into.
- [ObservableRPC protocol](observable-rpc-protocol.md): RPC over a chunked WebSocket envelope, with payload examples.
- [ACP agents: authentication env vars](acp-env-vars.md): per-agent authentication environment variables, generated from the ACP registry.
