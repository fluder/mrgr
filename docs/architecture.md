# Architecture

A short map for contributors: which services exist, how the browser talks to the agent, and how the agent's code is layered. For the folder-by-folder tour see [structure.md](structure.md); for the wire format see [observable-rpc-protocol.md](observable-rpc-protocol.md).

## Services

```mermaid
flowchart LR
  browser["Browser (PWA)"]
  subgraph stack["Server stack (hosted on mrgr.io)"]
    proxy["proxy (nginx, TLS)"]
    frontend["frontend (static web app)"]
    backend["backend-api (FastAPI)"]
    serializer["backend stream serializer"]
    notif["notifications-api + serializer"]
    cdc["CDC consumers"]
    mongo[("MongoDB (replica set)")]
    nats[("NATS")]
    mediamtx["MediaMTX (WebRTC / RTSP)"]
  end
  subgraph agentbox["Agent machine (yours)"]
    agent["agent container (mrgr-agent)"]
    jails["jails: agent CLIs, live browsers, terminals"]
    docker["Docker (deployments)"]
  end

  browser -- "HTTPS / WebSocket" --> proxy
  proxy --> frontend
  proxy -- "/api, /ws/agent/client" --> backend
  proxy -- "/api/notifications" --> notif
  proxy -- "/stream (WHEP)" --> mediamtx
  agent -- "outbound WebSocket /ws/agent" --> proxy
  backend --> mongo
  mongo -- "change streams" --> cdc --> nats
  nats <--> serializer
  nats -- "per-account stream" --> backend
  nats --> notif
  agent --> jails
  agent --> docker
  agent -- "browser video (RTSP publish)" --> mediamtx
```

- **proxy**: nginx in front of everything; routes by path (`/api`, `/ws/agent`, `/api/notifications`, `/stream`, `/`) and serves TLS.
- **frontend**: the React/MobX web app, served as static files.
- **backend-api**: accounts, projects and settings in MongoDB; the **relay** between browsers and agents (`/ws/agent/` for the agent, `/ws/agent/client/` for browser tabs); the SSE stream (`GET /api/stream/`) that keeps the web app's entities live.
- **CDC pipeline**: MongoDB change streams are read by the CDC consumer and published to NATS; the stream serializer turns them into per-account stream topics, which backend-api serves as SSE. This is how a change saved by one tab shows up in the others.
- **notifications**: its own service and database. Agents send `notify` events through the backend; it stores notification settings and sends Web Push.
- **MediaMTX**: streams the live browsers (and later the Android emulator): the agent publishes, the browser plays over WebRTC (WHEP). A browser session has a second, small video (432 px, 5 fps) for previews; each of the two runs only while it is watched.
- **agent**: one per user machine. It connects **out** to the backend (no inbound port needed), holds the projects, repositories, terminals, live browsers, agent sessions and deployments, and runs agent CLIs inside jails.

The server stack runs on mrgr.io; only the agent runs on your machine.

## Browser ↔ agent: observable RPC

The browser and the agent speak one protocol over the WebSocket relay, the **observable RPC** ([details](observable-rpc-protocol.md)):

- **Envelope**: `request_id`, `session_id` (stamped by the backend router), `msg_type` (`request`, `response`, `stream_response`, `stream_response_done`, `change_event`, `error`), chunked into 512 KB frames.
- **Calls are method chains on an object tree.** The root is the agent's `Session` (`agent/agent/app/session.py`); a call like `{type: "rpc_call", chain: [{method: "project"}, {method: "get_name"}]}` walks the tree and calls the last method (`agent/agent/api/handlers/rpc.py`).
- **State is pushed, not polled.** Classes marked `@observable` send `change_event`s when their fields change, so the browser's MobX stores mirror the agent's state.
- **Codegen** turns those Python classes into TypeScript stores (`frontend/app_store/agent/*.generated.ts`) with one async method per public method; see [app-model-frontend-integration.md](app-model-frontend-integration.md) and CONTRIBUTING.

Agents inside jails use the same tree through the `mrgr` CLI, over a per-session Unix socket (`agent/agent/api/handlers/cli.py`), rooted at the project that owns the session.

## Inside the agent: layers

`agent/agent/` is split into layers that depend in one direction only:

| Layer | Folder | What's in it |
|---|---|---|
| API | `api/` | RPC and CLI handlers, producers of change events: translate wire calls into app calls |
| App | `app/` | The domain: `Session`, projects, managed repositories, agent sessions, teams, deployments, vaults, notifications. `@observable` classes live here |
| Interfaces | `shared/interfaces/` | Engine interfaces (`agent_engine`, `repository_engine`, `deployment_engine`, `jail_engine`, …) and shared types |
| Infra | `infra/` | Engines that implement them and talk to the OS: `engines/agent/acp` (ACP harnesses), `engines/repository/jj` (jj-managed repos), `engines/deployment` (Docker Compose, dtool), `engines/jail` (fence, nsjail, none), `engines/vault`, `engines/tech_debt`, plus terminals, browsers, transport and the `mrgr` CLI |

Rule: **`infra/` must not import from `app/`.** The app layer picks engines through the interfaces; engines get what they need as arguments. This keeps engines swappable (another jail, VCS or deployment engine) and testable on their own.

Shared Python code used by several services (backend, notifications, agent) lives in `_lib/`: `common` (base types, router), `api_interface` (RPC schemas, errors) and `entity_stream` (the CDC/stream library).

## Where to look next

- [structure.md](structure.md): folders, the deploy tool and the CDC pipeline in more detail.
- [observable-rpc-protocol.md](observable-rpc-protocol.md): message examples and chunking.
