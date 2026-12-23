# ObservableRPC Protocol — Payload Examples

RPC (request/response, or request/stream) over a chunked WebSocket envelope,
extended with unsolicited server-initiated pushes (`change_event`) so a
client's local state can stay a live mirror of the server's, not just answer
calls it made.

## Schema

```python
class MsgType(str, Enum):
    request = "request"
    response = "response"
    stream_response = "stream_response"
    stream_response_done = "stream_response_done"
    change_event = "change_event"
    error = "error"

class ObservableRpcEnvelopeSchema(BaseModel):
    request_id: str     = None   # omitted for server-initiated pushes
    session_id: str     = None   # stamped by the backend router; not set by browser or agent
    msg_type:   MsgType = None   # same value repeated on every frame of one logical message
    req_type:   str     = None   # mirrors payload["type"], when payload is a dict with a "type" key; same value repeated on every frame
    chunk_id:   str     = None   # uuid, same across all frames of one logical message
    chunk_end:  bool    = None   # True on the last (or only) frame; False on intermediate frames
    data:       str     = None   # JSON-serialized payload (Any), or a 512 KB slice of it
    traceparent: str    = None   # W3C trace context of the sender's span; request frames only, omitted when tracing is off
```

`None` fields are omitted from serialization (`exclude_none=True`).

There is no separate body schema: `msg_type` lives directly on the envelope (stamped identically on every frame of a chunked sequence, so a receiver knows how to route a message without waiting for reassembly), and `data` is the raw JSON-serialized payload (or a raw string slice of it for multi-frame messages) — not a wrapper object. The receiver buffers slices by `chunk_id`; when `chunk_end: true` arrives it concatenates all slices and parses the result as the payload.

`req_type` is a convenience mirror of `payload["type"]` (the application-level routing key — the RPC method name, e.g. `"ping"`, `"rpc_call"` — not to be confused with `msg_type`, the protocol framing enum). It's stamped automatically by the transport layer (`build_frames`, and the frontend's equivalent in `_sendRequest`) whenever `payload` happens to be a dict with a `"type"` key — callers never set it explicitly, and it's not authoritative (a receiver that has already reassembled the payload should trust `payload["type"]`, not the envelope mirror). Its purpose is letting a receiver see the routing key on frame 1, before the chunk sequence is complete — e.g. a router could reject an unrecognized `req_type` immediately instead of buffering a large multi-chunk request first. It's set unconditionally, regardless of `msg_type`, so a `change_event` payload shaped like `{"type": "session_change", ...}` will also get `req_type: "session_change"` mirrored — that's a different kind of `"type"` (an event discriminator, not an RPC method) and receivers should only rely on `req_type` in contexts where `msg_type` is known to be `request`.

`traceparent` (optional) carries OpenTelemetry trace context ([W3C Trace Context](https://www.w3.org/TR/trace-context/), e.g. `"00-<32 hex trace id>-<16 hex span id>-01"`) so the spans of the receiver join the sender's trace. A sender with tracing on stamps it on every frame of a `request` it sends (`call()` / `request()`), with the id of its current span; responses, stream frames, errors and pushes never carry it. The receiver reads it from the `chunk_end` frame (the one a request is dispatched on) and runs the handler under that span as its remote parent; the handler's first span counts as the receiver's own root (it keeps its `trace.kind`). The backend relay always replaces it with its own relay span (or removes it when its tracing is off), so a value the browser sends never reaches the agent. The field is optional both ways: a receiver that doesn't know it ignores it, and a request without it starts a new trace on the receiver, as before. Nothing in `data` is read for it.

An `error` message's `data` is the JSON-serialized error string itself (e.g. `data: "\"Agent not connected\""`), not an object — there's no dedicated error field anywhere in the envelope.

Browser → agent (no `session_id`):
```json
{
  "request_id": "<uuid>",
  "msg_type":   "request",
  "chunk_id":   "<uuid>",
  "chunk_end":  true,
  "data":       "{...payload...}"
}
```

Agent → browser (`session_id` present):
```json
{
  "request_id": "<uuid>",
  "session_id": "<uuid>",
  "msg_type":   "response",
  "chunk_id":   "<uuid>",
  "chunk_end":  true,
  "data":       "{...payload...}"
}
```

Sender: serialize the payload to a JSON string; split into 512 KB slices; emit one frame per slice with the same `chunk_id` and the same `msg_type`; set `chunk_end: true` on the last (or only) frame.

Receiver: buffer `data` by `chunk_id`; on `chunk_end: true` concatenate and parse as the payload, using the (already-known, per-frame) `msg_type` to route it.

**Request/response model:** the caller always sends `msg_type: "request"` on the wire regardless of calling mode. The handler on the receiving side chooses how to reply (`response` or `stream_response` + `stream_response_done`, or `error` on failure). The caller's chosen mode (`request` vs `stream_request`) only affects how it processes the reply — see **Internal state** for the four combinations.

Chunk size: **512 KB** per frame.

---

## Client API

Two methods on the client — both send `msg_type: "request"` on the wire:

```ts
// Returns the full response. If the server streams, collects all items into an array.
async function request(payload: object): Promise<any>

// Yields items as they arrive. If the server returns a single value, yields it once.
async function* stream_request(payload: object): AsyncIterable<any>
```

Usage for each of the four combinations:

```ts
// 1. request() + server sends response  →  single value returned
const name = await client.request({
  type: "rpc_call",
  chain: [{ method: "project" }, { method: "get_name" }],
})
// name === "my-project"

// 2. stream_request() + server sends response  →  one item yielded, then done
for await (const item of client.stream_request({
  type: "rpc_call",
  chain: [{ method: "project" }, { method: "get_name" }],
})) {
  console.log(item) // "my-project"  (loop runs once)
}

// 3. request() + server streams  →  all items collected, array returned
const items = await client.request({
  type: "run_prompt",
  prompt: "List all open files",
})
// items === [{ type: "progress", ... }, { type: "text", ... }, ...]

// 4. stream_request() + server streams  →  items yielded as they arrive
for await (const item of client.stream_request({
  type: "run_prompt",
  prompt: "List all open files",
})) {
  console.log(item) // { type: "progress", ... }  then  { type: "text", ... }  etc.
}
```

---

## Internal state

### Chunk reassembly buffer (both sides)

Every receiver maintains one buffer regardless of direction:

```
chunkBuffer: Map<chunk_id, string>
```

On every incoming frame:
1. Append `frame.data` to `chunkBuffer[frame.chunk_id]`.
2. If `frame.chunk_end == true`: take the accumulated string, delete the entry, parse it as the payload → dispatch by `frame.msg_type` (same value on every frame of the sequence).

A `chunk_id` is only present in the buffer while its sequence is in flight. A completed or never-started `chunk_id` has no entry.

### Pending-request table (browser / caller side)

The client exposes two calling modes. Both send `msg_type: "request"` on the wire — the difference is only in how the caller handles the response.

```
pendingRequests: Map<request_id, PendingRequest>

PendingRequest:
  mode       : "request" | "stream_request"
  resolve    : (payload | payload[]) → void  # request: single item or collected list
  reject     : (error) → void
  onItem     : (payload) → void              # stream_request: called per item
  onDone     : () → void                     # stream_request: called when stream ends
  itemBuffer : payload[]                     # request + stream_response: accumulates items
```

Dispatch logic on each reassembled `(msg_type, payload)` pair:

| received \ mode     | `request`                                      | `stream_request`              |
|---------------------|------------------------------------------------|-------------------------------|
| `response`          | `resolve(payload)`; delete entry               | `onItem(payload)`; `onDone()` |
| `stream_response`   | push to `itemBuffer`; keep entry               | `onItem(payload)`; keep entry |
| `stream_response_done` | `resolve(itemBuffer)`; delete entry         | `onDone()`; delete entry      |
| `error`             | `reject(payload)`; delete entry                | `reject(payload)`; delete entry |

The four cases in full:

1. **`request` + `response`** — server returns one value → caller receives it directly.
2. **`stream_request` + `response`** — server returns one value → caller receives it as a single-item stream and finishes.
3. **`request` + `stream_response`** — server streams N items → caller waits for `stream_response_done` and receives the collected list.
4. **`stream_request` + `stream_response`** — server streams N items → caller receives each item as it arrives; stream closes on `stream_response_done`.

General lifecycle:
- **Send**: generate `request_id`; insert entry with chosen `mode`; emit request frame(s).
- **Disconnect**: call `reject` on all remaining entries; clear table.

### Request-dispatch table (agent / handler side)

The agent does not keep a pending-request table — it responds inline. When it reassembles an incoming `request` message it reads the envelope's `request_id` and uses it verbatim on every outgoing response frame for that request. No state needs to be stored between receiving the request and finishing the response.

### Change-event listeners (browser side)

`change_event` messages carry no `request_id` — they are server-initiated. The browser dispatches them through a separate listener registry keyed by event type or path, independent of `pendingRequests`.

### Backend pass-through (backend leg only)

The backend sits between agent and browser and, for most traffic, has no reason to look inside a message at all. On the agent → backend hop, any incoming frame with no `request_id` (i.e. any server-initiated push — `change_event` today, but this is `msg_type`-agnostic: an unrecognized future push type is forwarded exactly the same way) is relayed to that `session_id`'s browser connection **frame-by-frame, without ever being reassembled or re-serialized** — each chunk is written straight to the browser's socket as it arrives, so large pushes cross the backend hop with no extra buffering or latency. Only frames the backend must itself act on are reassembled: replies to a `call()` it initiated (matched by `request_id`), and `request`-typed messages the agent initiates (dispatched to a local handler, e.g. `ping`).

On the browser → backend hop, both legs' reassembly is capped (`ChunkReassembler(max_size=...)`, 16 MB by default): a chunked sequence whose accumulated size exceeds the cap aborts immediately — the partial buffer for that `chunk_id` is discarded and the backend replies with `msg_type: "error"` — instead of buffering an unbounded amount of client-controlled data. This only applies to the two backend connection classes; the agent's own `ChunkReassembler` (used for backend → agent traffic) is unbounded, since that side only ever reassembles its own trusted backend's messages and may legitimately need to handle very large payloads.

Routing itself (local handler vs. relay) is also decided from the envelope alone, using `req_type` rather than the reassembled `payload["type"]` — both legs' `_on_body` read `envelope.req_type`, not `payload.get("type")`.

---

## Case 1 — Agent pushes small change to browser

Single frame. The full payload JSON fits in one chunk so `chunk_end: true`. No `request_id` (server-initiated push).

```jsonc
// Frame 1 of 1 — agent → browser
{
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "change_event",
  "req_type":   "session_change",
  "chunk_id":   "f47ac10b-0001-0001-0001-000000000001",
  "chunk_end":  true,
  "data":       "{\"type\":\"session_change\",\"op\":\"replace\",\"path\":\"/sandboxes/0/status\",\"value\":\"running\"}"
}
```

(`req_type` here mirrors the `change_event` payload's own `"type"` field, an *event* discriminator — a different concept from the RPC `req_type` seen on `request` frames below, even though the mechanism that stamps it is identical.)

---

## Case 2 — Agent pushes large change to browser (multi-chunk)

The serialized payload JSON exceeds 512 KB. The sender splits it into slices, all sharing one `chunk_id` and the same `msg_type`. The last frame has `chunk_end: true` — no separate terminator frame needed.

```jsonc
// Frame 1 of 3 — agent → browser  (first 512 KB slice of the payload JSON)
{
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "change_event",
  "chunk_id":   "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "chunk_end":  false,
  "data":       "{\"type\":\"session_change\",\"op\":\"replace\",\"path\":\"/files\",\"value\":[{\"path\":\"src/main.ts\" ..."
}

// Frame 2 of 3 — agent → browser  (second 512 KB slice)
{
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "change_event",
  "chunk_id":   "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "chunk_end":  false,
  "data":       "...continuation..."
}

// Frame 3 of 3 — agent → browser  (last slice, sequence complete)
{
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "change_event",
  "chunk_id":   "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "chunk_end":  true,
  "data":       "...final slice...]}"
}
```

---

## Case 3 — Client makes a request; agent returns a single small result

The agent handler returns one value. It replies with `msg_type: "response"` — self-terminating, no `stream_response_done` needed.

```jsonc
// Frame 1 — browser → agent  (request)
{
  "request_id": "c0ffee01-0000-0000-0000-000000000001",
  "msg_type":   "request",
  "req_type":   "rpc_call",
  "chunk_id":   "req-0001-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "{\"type\":\"rpc_call\",\"chain\":[{\"method\":\"project\",\"args\":[],\"kwargs\":{}},{\"method\":\"get_name\",\"args\":[],\"kwargs\":{}}]}"
}

// Frame 2 — agent → browser  (complete result, self-terminating)
{
  "request_id": "c0ffee01-0000-0000-0000-000000000001",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "response",
  "chunk_id":   "res-0001-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "\"my-project\""
}
```

---

## Case 4 — Client makes a request; agent yields multiple small items

The agent handler is an async generator. Each yielded item becomes its own `stream_response` frame. The caller sees the same `request` on its side regardless — only the number of `stream_response` frames differs.

```jsonc
// Frame 1 — browser → agent  (request)
{
  "request_id": "c0ffee02-0000-0000-0000-000000000002",
  "msg_type":   "request",
  "req_type":   "run_prompt",
  "chunk_id":   "req-0002-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "{\"type\":\"run_prompt\",\"prompt\":\"List all open files\",\"claude_session_id\":\"claude-sess-0001\",\"project_id\":\"proj-0001\"}"
}

// Frame 2 — agent → browser  (first yielded item)
{
  "request_id": "c0ffee02-0000-0000-0000-000000000002",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response",
  "chunk_id":   "res-0002-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "{\"type\":\"progress\",\"message\":\"Scanning workspace…\"}"
}

// Frame 3 — agent → browser  (second yielded item)
{
  "request_id": "c0ffee02-0000-0000-0000-000000000002",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response",
  "chunk_id":   "res-0002-0000-0000-0000-000000000002",
  "chunk_end":  true,
  "data":       "{\"type\":\"text\",\"delta\":\"Found src/main.ts, src/utils.ts, tests/app.test.ts\"}"
}

// Frame 4 — agent → browser  (third yielded item)
{
  "request_id": "c0ffee02-0000-0000-0000-000000000002",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response",
  "chunk_id":   "res-0002-0000-0000-0000-000000000003",
  "chunk_end":  true,
  "data":       "{\"type\":\"done\"}"
}

// Frame 5 — agent → browser  (stream terminator)
{
  "request_id": "c0ffee02-0000-0000-0000-000000000002",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response_done",
  "chunk_id":   "res-0002-0000-0000-0000-000000000004",
  "chunk_end":  true,
  "data":       "null"
}
```

---

## Case 5 — Client makes a request; agent returns a single large result (> 512 KB)

The `response` payload JSON exceeds 512 KB so it is split into slices across multiple frames sharing one `chunk_id`. After reassembly the caller sees `msg_type: "response"` and knows the result is complete — no `stream_response_done` needed.

```jsonc
// Frame 1 — browser → agent  (request)
{
  "request_id": "c0ffee03-0000-0000-0000-000000000003",
  "msg_type":   "request",
  "req_type":   "rpc_call",
  "chunk_id":   "req-0003-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "{\"type\":\"rpc_call\",\"chain\":[{\"method\":\"project\",\"args\":[],\"kwargs\":{}},{\"method\":\"read_all_files\",\"args\":[],\"kwargs\":{}}]}"
}

// Frame 2 — agent → browser  (first 512 KB slice of the response payload)
{
  "request_id": "c0ffee03-0000-0000-0000-000000000003",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "response",
  "chunk_id":   "a3f8e21b-1111-2222-3333-444444444444",
  "chunk_end":  false,
  "data":       "[{\"path\":\"src/main.ts\",\"content\":\"import …"
}

// Frame 3 — agent → browser  (second 512 KB slice)
{
  "request_id": "c0ffee03-0000-0000-0000-000000000003",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "response",
  "chunk_id":   "a3f8e21b-1111-2222-3333-444444444444",
  "chunk_end":  false,
  "data":       "...continuation..."
}

// Frame 4 — agent → browser  (last slice; chunk_end: true triggers reassembly)
{
  "request_id": "c0ffee03-0000-0000-0000-000000000003",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "response",
  "chunk_id":   "a3f8e21b-1111-2222-3333-444444444444",
  "chunk_end":  true,
  "data":       "...final slice...}]"
}
```

Receiver logic:
1. On any frame: append `data` to `buffer[chunk_id]`.
2. When `chunk_end: true`: concatenate buffer, parse as the payload, emit to application layer keyed by `msg_type`, delete buffer entry.

---

## Case 6 — Client makes a request; agent yields multiple large items (each > 512 KB)

Each item's payload JSON is split into slices with its own `chunk_id`. `stream_response_done` is a separate single-frame message.

```jsonc
// Frame 1 — browser → agent  (request)
{
  "request_id": "c0ffee04-0000-0000-0000-000000000004",
  "msg_type":   "request",
  "req_type":   "rpc_call",
  "chunk_id":   "req-0004-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "{\"type\":\"rpc_call\",\"chain\":[{\"method\":\"project\",\"args\":[],\"kwargs\":{}},{\"method\":\"export_chunks\",\"args\":[],\"kwargs\":{}}]}"
}

// ── Item 1 ────────────────────────────────────────────────────────────────

// Frame 2 — agent → browser  (first 512 KB slice of item 1 payload)
{
  "request_id": "c0ffee04-0000-0000-0000-000000000004",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response",
  "chunk_id":   "bbbb0001-0000-0000-0000-000000000001",
  "chunk_end":  false,
  "data":       "{\"index\":0,\"files\":[{\"path\":\"dist/bundle.js\",\"content\":\"…"
}

// Frame 3 — agent → browser  (last slice of item 1, item complete)
{
  "request_id": "c0ffee04-0000-0000-0000-000000000004",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response",
  "chunk_id":   "bbbb0001-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "...continuation of item 1...]}"
}

// ── Item 2 ────────────────────────────────────────────────────────────────

// Frame 4 — agent → browser  (first 512 KB slice of item 2 payload, new chunk_id)
{
  "request_id": "c0ffee04-0000-0000-0000-000000000004",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response",
  "chunk_id":   "bbbb0002-0000-0000-0000-000000000002",
  "chunk_end":  false,
  "data":       "{\"index\":1,\"files\":[…"
}

// Frame 5 — agent → browser  (last slice of item 2, item complete)
{
  "request_id": "c0ffee04-0000-0000-0000-000000000004",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response",
  "chunk_id":   "bbbb0002-0000-0000-0000-000000000002",
  "chunk_end":  true,
  "data":       "...continuation of item 2...]}"
}

// ── End of stream ─────────────────────────────────────────────────────────

// Frame 6 — agent → browser  (stream terminator)
{
  "request_id": "c0ffee04-0000-0000-0000-000000000004",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "stream_response_done",
  "chunk_id":   "bbbb0003-0000-0000-0000-000000000003",
  "chunk_end":  true,
  "data":       "null"
}
```

Receiver logic:
- Maintain a `Map<chunk_id, string>` buffer.
- Every frame: append `data` to `buffer[chunk_id]`.
- `chunk_end: true`: concatenate buffer, parse as the payload — route by the frame's `msg_type` (`stream_response` → emit item, `stream_response_done` → close stream); delete buffer entry.

---

## Case 7 — Client makes a request; agent handler raises

The handler raises an exception (or the request can't be dispatched, e.g. unknown `type`). The agent replies with `msg_type: "error"`, `data` being the JSON-serialized error string. This is self-terminating — no `stream_response_done` needed, even if the request was a streaming one that had already emitted `stream_response` items.

```jsonc
// Frame 1 — browser → agent  (request)
{
  "request_id": "c0ffee05-0000-0000-0000-000000000005",
  "msg_type":   "request",
  "req_type":   "rpc_call",
  "chunk_id":   "req-0005-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "{\"type\":\"rpc_call\",\"chain\":[{\"method\":\"project\",\"args\":[],\"kwargs\":{}},{\"method\":\"nonexistent_method\",\"args\":[],\"kwargs\":{}}]}"
}

// Frame 2 — agent → browser  (error, self-terminating)
{
  "request_id": "c0ffee05-0000-0000-0000-000000000005",
  "session_id": "a1b2c3d4-0001-0001-0001-000000000001",
  "msg_type":   "error",
  "chunk_id":   "res-0005-0000-0000-0000-000000000001",
  "chunk_end":  true,
  "data":       "\"'Session' has no attribute 'nonexistent_method'\""
}
```
