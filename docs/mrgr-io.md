# mrgr.io — the hosted service

mrgr.io provides the backend and web app for the hybrid run mode. This page explains what the hosted service does, what traffic passes through it, and what is free versus paid.

## What mrgr.io provides

In hybrid mode:

- **Backend** — the API server, database and push notification service run on mrgr.io's infrastructure. They store your account, your list of projects and your settings.
- **Web app** — the mrgr PWA (web app) is served from mrgr.io. You install it to your home screen from the browser.
- **Session relay** — traffic between your browser and your agent container is relayed through mrgr.io.

Your code, your terminals, your agent sessions and their chat history run and are stored on your own machine. mrgr.io doesn't store your code or terminal output; it relays them (see below).

## What passes through mrgr.io

The relay carries all real-time session traffic:

- Messages you type to the agent and its replies, including its tool calls
- Terminal output and what you type into terminals
- File contents, diffs and review decisions
- The live browser stream, when it uses mrgr.io's streaming server

**This traffic is not end-to-end encrypted.** mrgr.io can read it in transit.

## Free and paid

The core product is free. Paid add-ons cover infrastructure that has a real cost to run:

- **Live browser streaming** — streaming video from the agent's Chromium to your screen goes through mrgr.io's media infrastructure. High-bandwidth and billed by traffic.
- **Automatically provisioned VPS for deployments** — mrgr.io can provision a server for a deployment environment on your behalf.

Neither add-on is available yet; pricing will be announced when they are. This documentation intentionally has no prices. Without the VPS add-on you deploy to the agent machine's Docker or to your own servers (see [Deployments](features/deployments.md)).

