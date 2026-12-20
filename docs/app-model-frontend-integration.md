# App Model ↔ Frontend Integration

This document covers how agent-side app models are defined, synchronized to the frontend, and how the frontend can call back into the agent. It is aimed at developers adding new features to the agent-frontend layer.

There are two mostly-independent concerns:

1. **App models and codegen** — how to write Python models, which patterns the codegen tool recognizes, and what TypeScript gets emitted.
2. **WebSocket / RPC protocol** — the wire format that keeps the stores in sync and routes method calls back to the agent.

---

## Part 1: App Models and Codegen

### The `@observable` decorator

App models are pydantic `BaseModel` subclasses decorated with `@observable` (from `common`). The decorator mixes in `_ObservableMixin`, which adds:

- `stream_changes()` — async-yields RFC 6902 JSON Patch ops as each mutation happens, live.
- `model_json_patch()` — batch pull of all ops since the last reset (used less than streaming in practice).
- `_serialize_with_tag()` — stamps every JSON dump with `"_entity_class_name": "ClassName"` so the frontend knows which Store class to wrap the payload into.

```python
from pydantic import BaseModel
from common import observable

@observable
class AgentSession(BaseModel):
    id: str
    name: str | None
    backend: str
    container: SandboxData | ManagedRepositoryBranchData  # union — resolved at runtime
    history: list[Prompt]

    async def run_prompt(self, message: str) -> None:
        ...
```

Only `@observable` classes become entities (they get a `*Store` class, an `_entity_class_name` tag, and are RPC-addressable). Plain `BaseModel` subclasses become **value types** — codegen emits a TypeScript `interface` only, no Store, no methods, no chain path.

### What makes a good app model

**Field types the codegen understands:**

| Python type | TypeScript type emitted |
|---|---|
| `str`, `int`, `float`, `bool` | `string`, `number`, `boolean` |
| `datetime` | `string` |
| `list[X]` | `X[]` |
| `dict[str, X]` | `Record<string, X>` |
| `Optional[X]` / `X \| None` | field marked optional (`\| null`) |
| `X \| Y` (union of models) | `XData \| YData` in the interface, `XStore \| YStore` in the Store — the concrete class is resolved at runtime via `_entity_class_name` |
| Another `@observable` class | `XData` in the interface, `XStore` in the Store |
| Another plain `BaseModel` | `XData` only (no Store) |
| `enum.Enum` | TypeScript string union `"value1" \| "value2"` |
| `Any`, bare `dict`, bare `list` | `any` / opaque — the `_entity_class_name` tag is stripped from these fields so caller data cannot spoof the entity discriminator |

**Methods become RPC stubs.** Any public, non-dunder, non-property method declared directly on an `@observable` class (i.e. `__module__` matches the class's own module — inherited methods are excluded) is picked up by the codegen and emitted as an `async` method on the generated Store. Parameters are split into:

- **Positional** (regular params): sent as `args: [...]` in the RPC message.
- **Keyword-only** (declared after `*`): sent as `kwargs: {...}`.

`model_post_init`, classmethods, staticmethods, and private/dunder names are all excluded even if they appear in the class body.

**Nesting.** You can freely nest `@observable` classes inside each other (as direct fields or inside lists/dicts). The codegen discovers every reachable class transitively, starting from the root classes passed to the CLI. The generated Store's constructor calls `wrapEntity()` on each field value, which uses `_entity_class_name` to instantiate the right Store at runtime.

### The session root

The single root of the observable tree is `Session` (`agent/agent/app/session.py`). Every entity's chain path is built relative to it. There is exactly one Session per agent connection, created fresh in `ServerConnection.__init__`.

The tree currently looks like:

```
Session
├── project: ProjectContext | null
│   ├── agent_sessions: AgentSession[]
│   │   └── history: Prompt[]
│   └── deployment_context: DeploymentContext
│       └── ...
└── container: Sandbox | ManagedRepositoryBranch | ...
```

### Codegen workflow

Run from the frontend directory:

```
npm run codegen:stores
```

This invokes the Python CLI at `agent/agent/codegen/cli.py`:

```
python -m agent.codegen.cli \
  --class agent.app.session:Session \
  --template frontend/codegen/templates/mobx_store.ts.jinja2 \
  --index-template frontend/codegen/templates/index.ts.jinja2 \
  --out frontend/app_store/agent/
```

The CLI:
1. Loads each `--class` (format: `module.path:ClassName`).
2. Calls `collect_specs()` which walks pydantic fields and public methods recursively, building one `ModelSpec` per discovered type.
3. Renders `mobx_store.ts.jinja2` once per spec → `{Name}.generated.ts`.
4. Renders `index.ts.jinja2` once for the barrel export.
5. Deletes any stale `*.generated.ts` files from the output directory first.

To add a new observable class to the graph: either make it reachable through an existing root class's fields, or add it as a second `--class` argument in `package.json`.

### What the generated Store looks like

`frontend/app_store/agent/AgentSession.generated.ts` (hand-illustrated):

```ts
// GENERATED FILE -- do not edit by hand.
import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface AgentSessionData {
    _entity_class_name: "AgentSession";  // injected at dump time, not a real field
    id: string;
    name: string | null;
    backend: string;
    container: SandboxData | ManagedRepositoryBranchData | ...;
    history: PromptData[];
}

export class AgentSessionStore {
    readonly _entity_class_name = "AgentSession" as const;
    id: string;
    name: string | null;
    // ... (all fields, observable)
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: AgentSessionData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.history = wrapEntity(data.history, transport, [...chainPath, "history"]);
        // ...
        makeObservable(this, { id: observable, history: observable, ... });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async run_prompt(message: string): Promise<any> {
        return callRpc(this._transport, this._chainPath, "run_prompt", [message], {});
    }
}

registerEntity("AgentSession", AgentSessionStore);
```

Key points:

- **`_chainPath`** is the path from the session root to this instance (e.g. `["project", "agent_sessions", "0"]`). It is set at construction time and updated by `applyJsonPatch` when items are removed from a list (shifting indices).
- **`wrapEntity()`** checks `_entity_class_name` on each value and creates the right Store using the registry populated by `registerEntity()` calls. Scalars and plain objects without the tag pass through unchanged.
- **`applyPatch()`** delegates to `applyJsonPatch()`, which implements RFC 6902 directly against the Store's observable fields, calling `wrapEntity()` on any new values it writes.
- **`registerEntity()`** is a side-effect-at-import; importing the barrel `index.ts` is enough to populate the whole registry.

### Using generated stores in components

```ts
import { SessionStore } from "@/app_store/agent";
import { AgentStore } from "@/app_store/agent_store";

// In a MobX observer component:
const store: AgentStore = ...;

// The session tree is reactive — any change streamed from the agent
// triggers a re-render of components that read from it.
const sessions = store.session.project?.agent_sessions ?? [];

// Calling an RPC method:
await store.session.project?.create_agent_session();
```

---

## Part 2: WebSocket / RPC Protocol

### Connection

The frontend connects to:
```
wss://<host>/ws/agent/client/?token=<auth_token>
```

managed by `AgentStore._connectLoop()` (`frontend/app_store/agent_store.ts`). It reconnects with a 1-second delay after any disconnect. On each new connection the frontend session Store is rebuilt from scratch (`_freshSession()`), because the agent-side Session is also created fresh on each agent-process connection.

The backend endpoint (`/ws/agent/client/`) at `backend/api/endpoints/ws.py`:
- Accepts the WebSocket.
- Registers the client connection.
- Opens a session on the agent via a separate WebSocket (`/ws/agent/`) that the agent process maintains.
- On disconnect: closes the agent-side session.

### Envelope format (both directions)

**Frontend → backend/agent:**

```json
{
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "msg_type": "request",
  "payload": { "type": "rpc_call", "chain": [...] }
}
```

`msg_type` is either `"request"` (single response expected) or `"stream_request"` (chunked response stream).

**Backend/agent → frontend:**

For a regular response:
```json
{ "request_id": "...", "msg_type": "response", "payload": { ... } }
```

For an error:
```json
{ "request_id": "...", "msg_type": "response", "error": "message" }
```

For a streaming chunk:
```json
{ "request_id": "...", "msg_type": "stream_chunk", "payload": { ... } }
```

For streaming done:
```json
{ "request_id": "...", "msg_type": "stream_done" }
```

**Push messages (no request_id)** — sent by the agent spontaneously, dispatched by the frontend router:
```json
{ "payload": { "type": "session_change", "op": "replace", "path": "/project/agent_sessions/0/name", "value": "my session" } }
```

### Session state synchronization (push)

When the agent-side `ServerConnection` starts, it launches `session_producer` (`agent/agent/api/producers/session.py`), which:

1. **Subscribes** to `session.stream_changes()` before taking a snapshot, so no mutation can fall in the gap.
2. **Replays the current snapshot** as synthetic `"add"` ops, one per top-level field of `Session`. This is how the frontend receives the initial state on each (re)connect.
3. **Forwards every subsequent mutation** as it fires — the `_ObservableMixin.__setattr__` / `_TrackedList` / `_TrackedDict` machinery publishes each mutation to all active `stream_changes()` subscribers synchronously via `queue.put_nowait()`.

Each op is sent as a `session_change` message (handled by `frontend/api/handlers/session.ts`):
```ts
router.on("session_change", (data, ctx) => {
    ctx.agent.session.applyPatch(data);
});
```

`applyPatch` delegates to `applyJsonPatch` which applies the RFC 6902 op directly to the MobX Store tree.

**What ops look like and how they map to mutations:**

| Agent-side mutation | Op sent |
|---|---|
| `session.project = ProjectContext(...)` | `replace /project <full dump>` |
| `project.agent_sessions.append(s)` | `add /project/agent_sessions/- <session dump>` |
| `project.agent_sessions.pop(0)` | `remove /project/agent_sessions/0` |
| `project.agent_sessions[0].name = "x"` | `replace /project/agent_sessions/0/name "x"` |
| `session.container = ManagedRepositoryBranch(...)` | `replace /container <dump>` (full replace, not diff, when the class changes) |

Lists of `@observable` items use structural (identity-based) diffing for whole-field reassignment — items that exist in both old and new list don't produce ops; only genuinely added/removed items do. This prevents double-reporting when an item that's already been independently mutated is included in a container reassignment.

### RPC calls (frontend → agent)

When the frontend calls a method on a generated Store, `callRpc` is invoked:

```ts
// frontend/app_store/rpc/rpc.ts
export function callRpc(
    transport: AgentTransport,
    chainPath: string[],    // e.g. ["project", "agent_sessions", "0"]
    method: string,         // e.g. "run_prompt"
    args: any[] = [],
    kwargs: Record<string, any> = {},
): Promise<any> {
    const chain = [
        ...chainPath.map(step => ({ method: step, args: [], kwargs: {} })),
        { method, args, kwargs },
    ];
    return transport.request({ type: "rpc_call", chain });
}
```

The wire message is:
```json
{
  "request_id": "...",
  "msg_type": "request",
  "payload": {
    "type": "rpc_call",
    "chain": [
      { "method": "project",        "args": [], "kwargs": {} },
      { "method": "agent_sessions", "args": [], "kwargs": {} },
      { "method": "0",              "args": [], "kwargs": {} },
      { "method": "run_prompt",     "args": ["hello"], "kwargs": {} }
    ]
  }
}
```

On the agent side, `handle_rpc_call` (`agent/agent/api/handlers/rpc.py`) resolves the chain starting from `agent_connection.session`:

```python
async def _resolve_chain(root, chain):
    result = root
    for step in chain:
        if step.method.startswith("_"):
            raise ValueError(...)   # private member blocked
        if isinstance(result, list):
            result = result[int(step.method)]  # list index navigation
            continue
        attr = getattr(result, step.method)
        if not callable(attr):
            result = attr           # field navigation (e.g. "project")
            continue
        result = attr(*step.args, **step.kwargs)  # method call
        if inspect.isawaitable(result):
            result = await result
    return result
```

Resolution rules in order:
1. Private member (starts with `_`) → raises immediately.
2. Current result is a list and step.method is a digit → list index.
3. Attribute is not callable → plain field navigation.
4. Attribute is callable → called with `args`/`kwargs`.

The return value of the final step is serialized back as the response payload.

**Flushing pending changes before the response — ordering guarantee.** The agent guarantees that every state patch caused by an RPC call arrives at the frontend *before* the RPC response does. Here is exactly how:

1. Every mutation to an `@observable` model calls `queue.put_nowait()` **synchronously** — the op is in the subscriber's queue before any `await` can yield control.
2. After `router.dispatch()` returns, `_handle_request` calls `agent_connection.flush_pending_changes()` before the response is sent (`server_connection.py` lines 128–133).
3. `flush_pending_changes()` calls `session.drain_stream_ops()`, which drains **all live subscriber queues** non-blockingly (via `get_nowait()`). Because mutations are synchronous and no `await` has occurred since the RPC method returned, the drain is guaranteed to capture every op the method produced.
4. Each drained op is sent immediately as a `change_event` message. The response is sent only after all ops are flushed.
5. Because `drain_stream_ops()` pulls from the same queues that `session_producer` reads, those ops are consumed exactly once — the producer will not re-send them.

The net result: `await store.session.project?.create_session()` (or any RPC call) resolves only after the frontend has already received and applied all state changes the call caused. Callers can read reactive state immediately after the `await` and see the up-to-date values with no additional delay or re-sync needed.

### Pending request lifecycle (frontend)

`AgentStore` maintains four maps keyed by `request_id`:

- `_pendingRequests` — resolve callbacks for single responses.
- `_pendingRequestRejects` — reject callbacks.
- `_pendingStreams` — per-chunk callbacks for stream requests.
- `_pendingStreamDones` — end-of-stream callbacks.
- `_pendingStreamErrors` — error callbacks for streams.

On disconnect, all pending requests resolve with `null` and all pending streams error with `"disconnected"`.

### `streamRequest` (streaming RPC)

For long-running operations that produce a sequence of values, the frontend can use `AgentStore.streamRequest()`:

```ts
for await (const chunk of store.streamRequest({ type: "my_op", ... })) {
    // process chunk
}
```

This sends `msg_type: "stream_request"` and accumulates chunks in a local queue until a `stream_done` or error arrives.

### Push message routing (frontend)

Unsolicited push messages (those without a recognized `request_id`) are dispatched through the handlers router (`frontend/api/handlers/index.ts`):

```ts
router.on("session_change", handler);
router.on("some_other_event", handler);
```

Adding a new push message type means registering a handler here and, on the agent side, either:
- Adding a new producer that calls `await agent_connection.send(payload)`, or
- Having an existing handler push messages as a side effect.

### Producer pattern (agent side)

Producers are background async functions registered via `@router.producer`. They are launched fresh on every client connection and cancelled on disconnect. The session producer is the canonical example — any ongoing work that needs to stream state updates follows the same pattern:

```python
@router.producer
async def session_producer(browser_connection: BrowserConnection):
    async for op in browser_connection.session.stream_changes():
        await browser_connection.send_change_event(to_change_event(op))
```

Parameters are resolved by type annotation from the connection's context (see `common.router.resolve_deps`).

---

## Key file index

| File | Purpose |
|---|---|
| `_lib/common/common/__init__.py` | `@observable` decorator, `_ObservableMixin`, `stream_changes()`, `_TrackedList/Dict` |
| `agent/agent/codegen/introspect.py` | `collect_specs()` — walks pydantic fields/methods and builds `ModelSpec` objects |
| `agent/agent/codegen/cli.py` | CLI entrypoint; renders Jinja2 templates |
| `frontend/codegen/templates/mobx_store.ts.jinja2` | Store class template |
| `frontend/codegen/templates/index.ts.jinja2` | Barrel export template |
| `frontend/app_store/agent/*.generated.ts` | Generated store files (do not edit by hand) |
| `frontend/app_store/rpc/entity.ts` | `wrapEntity()`, `registerEntity()`, entity registry |
| `frontend/app_store/rpc/rpc.ts` | `callRpc()` — builds and sends the `rpc_call` message |
| `frontend/app_store/rpc/json_patch.ts` | `applyJsonPatch()` — applies RFC 6902 ops to a Store |
| `frontend/app_store/agent_store.ts` | `AgentStore` — WebSocket connection, pending request maps, message dispatch |
| `frontend/api/router.ts` | Frontend `Router` — `on()` / `dispatch()` for push messages |
| `frontend/api/handlers/session.ts` | `session_change` push handler |
| `agent/agent/api/handlers/rpc.py` | `handle_rpc_call` — `_resolve_chain` |
| `agent/agent/api/producers/session.py` | `session_producer` — snapshot + live change streaming |
| `agent/agent/infra/transport/server_connection.py` | `ServerConnection` — holds the Session, launches producers, flushes pending changes |
| `_lib/api_interface/api_interface/schemas/rpc.py` | `RpcCallSchema` / `RpcCallStep` wire schemas |
| `_lib/api_interface/api_interface/schemas/session.py` | `SessionChangeEventSchema` wire schema |
| `_lib/common/common/router.py` | Python `Router` — `@router.register`, `@router.producer`, `resolve_deps` |
