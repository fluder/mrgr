import { makeAutoObservable, reaction, runInAction } from "mobx";
import sleep from "sleep-promise";
import { createDebugLogger, createLogger } from "@/utils/log";
import { ApiServerError, consumeWS, performApiRequest, WsHandle } from "@/utils/api";
import { ignoreCancel } from "@/utils/flow";
import { Router } from "@/api/router";
import { SessionStore, ProjectStore, ProjectTeamStore } from "@/app_store/agent";
import type { SessionData } from "@/app_store/agent";
import { recordRpcIn, recordRpcOut } from "@/recorder/events";
import { RpcError, isUnknownAgentCall } from "@/app_store/rpc_error";
import "@/app_store/errors"; // side-effect: registers generated typed RPC errors

// What the agent's reconcile reads from the snapshot sent on (re)connect: Session.reconcile
// the lazy task history and task texts opt-ins and the selected project's path / managed_repo_url, Sandbox.reconcile the watched directory and
// file paths of each sandbox session (keys only). Everything else (file contents, listings,
// change lists, ...) is rebuilt by the agent and streamed back, so it is not uploaded.
const RECONCILE_FIELDS: Record<string, string[]> = { Session: ["task_history_lazy", "task_texts_lazy"], Project: ["path", "managed_repo_url"] };

function _keysOnly(value: any): Record<string, null> {
    return Object.fromEntries(Object.keys(value ?? {}).map(k => [k, null]));
}

/** The slice of a MobX store tree the agent's reconcile needs: the fields above, each kept
 * under its path with the entity tags of its ancestors (the agent matches nodes by tag).
 * Returns undefined for a subtree with nothing to keep. */
function reconcileSlice(value: any, seen = new Set<any>()): any {
    if (value === null || typeof value !== "object" || seen.has(value)) return undefined;
    seen.add(value);  // cycle guard only: a node shared by two parents is kept under both
    try {
        return _reconcileSliceOf(value, seen);
    } finally {
        seen.delete(value);
    }
}

function _reconcileSliceOf(value: any, seen: Set<any>): any {
    const tag: string | undefined = value._entity_class_name;
    if (tag === "Sandbox") {
        const sessions: Record<string, any> = {};
        for (const [id, s] of Object.entries<any>(value.sessions ?? {})) {
            sessions[id] = { directories: _keysOnly(s?.directories), files: _keysOnly(s?.files) };
        }
        return { _entity_class_name: tag, sessions };
    }
    if (Array.isArray(value)) {
        // Keep positions: the agent reconciles list items by index ({} = nothing for this item).
        const items = Array.from(value).map((item: any) => reconcileSlice(item, seen));
        return items.some(i => i !== undefined) ? items.map(i => i ?? {}) : undefined;
    }
    const out: Record<string, any> = {};
    for (const key of Object.keys(value)) {
        if (key === "_transport" || key === "_chainPath" || key === "_entity_class_name") continue;
        if (tag && RECONCILE_FIELDS[tag]?.includes(key)) {
            out[key] = value[key];
            continue;
        }
        let child: any;
        try { child = reconcileSlice(value[key], seen); } catch { continue; }
        if (child !== undefined) out[key] = child;
    }
    if (!Object.keys(out).length) return undefined;
    if (tag) out._entity_class_name = tag;
    return out;
}

export interface ListDirEntry {
    path: string;
    is_dir: boolean;
    is_empty: boolean;
    modified_at: number;
}

export interface GitWatchPath {
    repo_path: string;
    workspace: string;
    worktree?: string | null;
}

const LOG = createLogger("agent");
// Server pushes can arrive many times a second; logged only with localStorage "debug:agent" = "1".
const PUSH_LOG = createDebugLogger("agent");

const CHUNK_SIZE = 512 * 1024;
const VISIBLE_PONG_TIMEOUT_MS = 5_000;
// If a connection's initial state never brings /container, stop holding RPCs after this long
// (they then go out as before and are retried by their callers' error handling).
const INITIAL_STATE_TIMEOUT_MS = 15_000;
const _utf8 = new TextEncoder();
// The backend closes the socket with this code and one of these reasons when there is no agent.
// Any other close (network, backend restart) says nothing about the agent, and a browser may
// report this one as such (no code or reason), so then the backend is asked over HTTP.
const NO_AGENT_CLOSE_CODE = 1013;
const NO_AGENT_REASONS: Record<string, AgentState> = {
    "Agent never connected": "never",
    "Agent not connected": "offline",
};

/** What is known about the account's agent: "never" had one, or has one that is "offline". */
export type AgentState = "unknown" | "connected" | "offline" | "never";

/** Split `payload` into envelope frames sharing one chunk_id, each at most
 * CHUNK_SIZE UTF-8 bytes on the wire (the agent closes the socket on larger
 * messages; the backend forwards frames verbatim). Mirrors build_frames in
 * _lib/api_interface/api_interface/ws_chunking.py: non-ASCII is \u-escaped so
 * `data` is pure ASCII (as Python's json.dumps does), which also keeps slices
 * from splitting surrogate pairs; each frame is shrunk until its re-escaped,
 * serialized size fits. */
function buildFrames(payload: unknown, envelope: Record<string, unknown>): string[] {
    const data = (JSON.stringify(payload) ?? "null").replace(
        /[\u0080-\uffff]/g,
        (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"),
    );
    const chunk_id = crypto.randomUUID();
    const frames: string[] = [];
    let i = 0;
    while (i < data.length || i === 0) {
        let end = Math.min(i + CHUNK_SIZE, data.length);
        let frame: string;
        while (true) {
            frame = JSON.stringify({ ...envelope, chunk_id, chunk_end: end >= data.length, data: data.slice(i, end) });
            const wireLen = _utf8.encode(frame).length;
            if (wireLen <= CHUNK_SIZE || end <= i + 1) break;
            end = i + Math.max(1, Math.floor((end - i) * (CHUNK_SIZE / wireLen) * 0.9));
        }
        frames.push(frame);
        if (end >= data.length) break;
        i = end;
    }
    return frames;
}

interface PendingRequest {
    mode: "request" | "stream_request";
    resolve: (value: any) => void;
    reject: (err: Error) => void;
    onItem?: (item: any) => void;
    onDone?: () => void;
    itemBuffer: any[];
}

export class AgentStore {
    // True once the agent has sent something on the current socket; an open socket alone says
    // nothing, the backend also accepts it when there is no agent.
    isConnected: boolean = false;
    // Kept across reconnects, until the next thing learned about the agent. After "never" or
    // "offline" it turns "connected" only when the initial state is here (isConnected comes first).
    agentState: AgentState = "unknown";
    isOperationPending: boolean = false;
    // True from a connection drop (and before the first connect) until the new connection's
    // initial state has brought /container: session.container is the OLD connection's until
    // then, so repo-dependent UI shows its loading state instead (see GitStore.changesKnown,
    // ReviewStore.loadState), and RPCs are held in _rpcQueue (_flushRpcQueue), since the
    // agent's new Session has no container until its reconcile has run.
    awaitingInitialState: boolean = true;
    // The canonical Session (see @/app_store/agent/Session.generated) -- kept live by
    // applying every `session_change` push (@/api/handlers/session.ts) streamed from
    // agent.app.session.Session.stream_changes() via agent/agent/api/producers/session.py.
    // Rebuilt fresh on each (re)connect since a new connection means a new server-side
    // Session, whose mutations only start streaming from that point on.
    session: SessionStore;

    private _pendingRpcCount: number = 0;
    private _handlersRouter: Router<AgentStore>;
    private _producersRouter: Router<any>;
    private _root: any;
    private _wsConn: WsHandle | null = null;
    private _connectGen: any = null;
    private _producerGens: any[] = [];
    private _token: string | null = null;
    // Set by a 404 from /account/agent/: this backend cannot be asked.
    private _noAgentStateEndpoint: boolean = false;
    private _apiUrl: string = "";
    private _visibilityListenerAttached: boolean = false;
    private _lastSessionSnapshot: object | null = null;
    private _initialStateTimer: ReturnType<typeof setTimeout> | null = null;
    private _watchPayload: object | null = null;
    private _gitWatchPayload: object | null = null;
    // Keyed by request_id. Both request() and streamRequest() send msg_type
    // "request" on the wire -- mode only affects how a reply is consumed here.
    private _pendingRequests: Map<string, PendingRequest> = new Map();
    // Chunk reassembly buffer for incoming frames, keyed by chunk_id.
    private _chunkBuffer: Map<string, string> = new Map();
    // RPC calls that have not yet been acknowledged by the server. Each entry
    // survives disconnects and is re-sent on the next successful reconnect so
    // callers never need to handle transport failures themselves.
    private _rpcQueue: Array<{
        request_id: string;
        data: object;
        resolve: (value: any) => void;
        reject: (err: Error) => void;
    }> = [];

    constructor(
        handlers_router: Router<AgentStore>,
        producers_router: Router<any>,
        root: any,
    ) {
        this._handlersRouter = handlers_router;
        this._producersRouter = producers_router;
        this._root = root;
        this.session = this._freshSession();
        makeAutoObservable(this, {
            _pendingRpcCount: false,
            _handlersRouter: false,
            _producersRouter: false,
            _root: false,
            _wsConn: false,
            _connectGen: false,
            _producerGens: false,
            _token: false,
            _noAgentStateEndpoint: false,
            _apiUrl: false,
            _watchPayload: false,
            _gitWatchPayload: false,
            _lastSessionSnapshot: false,
            _initialStateTimer: false,
            _pendingRequests: false,
            _chunkBuffer: false,
            _rpcQueue: false,
            _visibilityListenerAttached: false,
        } as any);
    }

    connect(token: string, apiUrl: string) {
        LOG("connect", apiUrl);
        this._connectGen?.cancel();
        this._token = token;
        this._apiUrl = apiUrl;
        this._noAgentStateEndpoint = false;
        this.agentState = "unknown";
        this._connectGen = ignoreCancel(this._connectLoop());
        if (!this._visibilityListenerAttached) {
            this._visibilityListenerAttached = true;
            // Probe instead of reconnecting blindly: the socket often survives backgrounding.
            const check = () => { if (this._token) void this.checkAlive(VISIBLE_PONG_TIMEOUT_MS); };
            document.addEventListener("visibilitychange", () => {
                if (document.visibilityState === "visible") check();
            });
            window.addEventListener("online", check);
            // Without a network the socket may stay open and silent: only an unanswered ping says that it is gone.
            window.addEventListener("offline", check);
        }
    }

    disconnect() {
        LOG("disconnect");
        this._token = null;
        this._connectGen?.cancel();
        this._connectGen = null;
        this.agentState = "unknown";
    }

    get isAgentAway(): boolean {
        return this.agentState === "never" || this.agentState === "offline";
    }

    async request<T = any>(data: object): Promise<T> {
        LOG("->", (data as any).type ?? data);
        const isRpc = (data as any).type === "rpc_call";
        if (isRpc) {
            runInAction(() => {
                this._pendingRpcCount++;
                this.isOperationPending = true;
            });
            try {
                return await new Promise<T>((resolve, reject) => {
                    const request_id = crypto.randomUUID();
                    this._rpcQueue.push({ request_id, data, resolve, reject });
                    this._flushRpcQueue();
                });
            } finally {
                runInAction(() => {
                    this._pendingRpcCount--;
                    this.isOperationPending = this._pendingRpcCount > 0;
                });
            }
        }
        return await new Promise<T>((resolve, reject) => {
            const request_id = crypto.randomUUID();
            this._pendingRequests.set(request_id, { mode: "request", resolve, reject, itemBuffer: [] });
            this._sendRequest(request_id, data);
        });
    }

    async *streamRequest<T = any>(data: object): AsyncGenerator<T, void, unknown> {
        LOG("->stream", (data as any).type ?? data);
        const request_id = crypto.randomUUID();
        const queue: Array<T | null> = [];
        let error: Error | null = null;
        let waiter: (() => void) | null = null;

        const push = (item: T | null) => {
            queue.push(item);
            waiter?.();
            waiter = null;
        };

        this._pendingRequests.set(request_id, {
            mode: "stream_request",
            resolve: () => {},
            reject: (err: Error) => { error = err; push(null); },
            onItem: (item: any) => push(item),
            onDone: () => push(null),
            itemBuffer: [],
        });

        this._sendRequest(request_id, data);

        try {
            while (true) {
                while (queue.length > 0) {
                    const item = queue.shift()!;
                    if (item === null) {
                        if (error) throw error;
                        return;
                    }
                    yield item;
                }
                await new Promise<void>(r => { waiter = r; });
            }
        } finally {
            this._pendingRequests.delete(request_id);
        }
    }

    /** Ping the backend; abort the socket if no pong arrives within `timeoutMs`.
     * abort() (not close()) so a half-open socket doesn't stall on the close handshake. */
    async checkAlive(timeoutMs: number): Promise<boolean> {
        const conn = this._wsConn;
        if (!conn || !this.isConnected) return false;
        const result = await Promise.race([
            this.request({ type: "ping" }).then(p => (p ? "pong" : "closed")),
            sleep(timeoutMs).then(() => "timeout" as const),
        ]);
        // Identity check: a late timeout must not kill a newer connection.
        if (result === "timeout" && this._wsConn === conn) {
            LOG("pong timeout — aborting");
            conn.abort();
        }
        return result === "pong";
    }

    // Ask before a project is opened: its tasks then come without their histories (read per opened
    // task), and then without their long texts too (task_texts_store). An older agent has no such call
    // and sends them as before.
    async useLazyTaskHistory() {
        try {
            await this.session.set_task_history_lazy(true);
        } catch (e) {
            if (!isUnknownAgentCall(e, "set_task_history_lazy")) throw e;
        }
        try {
            await this.session.set_task_texts_lazy(true);
        } catch (e) {
            if (!isUnknownAgentCall(e, "set_task_texts_lazy")) throw e;
        }
    }

    getProjectRoot(): string | undefined {
        return this._root.project.selectedProject?.relative_path;
    }

    getProject(): ProjectStore | null {
        return this.session.project;
    }

    watch(paths: string[]) {
        // TODO(app-model): "update_watch" no longer has a backend handler (old
        // agent.api.handlers.watch was removed); no equivalent exists yet in the app model.
    }

    gitWatch(gitPaths: GitWatchPath[]) {
        // TODO(app-model): "git_update_watch" no longer has a backend handler (old
        // agent.api.handlers.watch was removed); no equivalent exists yet in the app model.
    }

    // The project's team; null when the project has none set up.
    get team(): ProjectTeamStore | null {
        const team = this.session.project?.team;
        return team?.team_id ? team : null;
    }

    /** The session_change handler calls this when an op replaces /container: the first one on
     * a connection is the initial-state dump, sent only after the agent applied our snapshot. */
    containerReplaced() {
        if (!this.awaitingInitialState) return;
        this._initialStateArrived();
    }

    private _initialStateArrived() {
        if (this._initialStateTimer !== null) clearTimeout(this._initialStateTimer);
        this._initialStateTimer = null;
        this.awaitingInitialState = false;
        if (this.isConnected) this.agentState = "connected";
        this._flushRpcQueue();
    }

    private _agentAnswered() {
        if (this.isConnected) return;
        this.isConnected = true;
        if (this.agentState === "unknown" || !this.awaitingInitialState) this.agentState = "connected";
    }

    private _socketClosed(code: number, reason: string) {
        const state = code === NO_AGENT_CLOSE_CODE ? NO_AGENT_REASONS[reason] : undefined;
        if (state) this.agentState = state;
        else if (!this.isConnected) void this._askAgentState();
    }

    private async _askAgentState() {
        if (this._noAgentStateEndpoint) return;
        const token = this._token;
        let state: AgentState;
        try {
            ({ state } = await performApiRequest(`${this._apiUrl}/api/account/agent/`, "GET", undefined,
                { Authorization: `Bearer ${token}` }));
        } catch (err) {
            LOG("agent state request failed:", err);
            if (err instanceof ApiServerError && err.code === 404) this._noAgentStateEndpoint = true;
            return;
        }
        // "connected" is left to the socket: it turns so when the agent answers there.
        if (this._token !== token || this.isConnected || state === "connected") return;
        runInAction(() => { this.agentState = state; });
    }

    private _flushRpcQueue() {
        if (!this._wsConn || this.awaitingInitialState) return;
        for (const entry of this._rpcQueue) {
            if (!this._pendingRequests.has(entry.request_id)) {
                this._pendingRequests.set(entry.request_id, {
                    mode: "request", resolve: entry.resolve, reject: entry.reject, itemBuffer: [],
                });
                this._sendRequest(entry.request_id, entry.data);
            }
        }
    }

    /** Emit `payload` as chunked envelope frames (see buildFrames) with
     * msg_type "request" and req_type (mirroring payload.type, if present). */
    private _sendRequest(request_id: string, payload: object) {
        if (!this._wsConn) return;
        const req_type = (payload as any)?.type;
        // Method names only, no arguments (they may hold secrets).
        const chain: string[] | undefined = (payload as any)?.chain?.map((step: any) => step.method);
        recordRpcOut(request_id, chain?.length ? chain.join(".") : String(req_type ?? ""));
        for (const frame of buildFrames(payload, { request_id, msg_type: "request", req_type })) {
            this._wsConn.send(frame);
        }
    }

    private _freshSession(): SessionStore {
        // A placeholder until the server's snapshot arrives: only what the UI reads before then.
        return new SessionStore(
            { _entity_class_name: "Session", project: null, container: null } as unknown as SessionData,
            this,
        );
    }

    private _serializeSessionSnapshot(): object | null {
        if (!this.session.project) return null;
        try {
            return reconcileSlice(this.session) ?? {};
        } catch (err) {
            LOG("_serializeSessionSnapshot failed:", err);
            return null;
        }
    }

    private _launchProducers() {
        this._producerGens = this._producersRouter.producers.map((fn: any) => ignoreCancel(fn(this)));
    }

    private _cancelProducers() {
        for (const gen of this._producerGens) gen?.cancel();
        this._producerGens = [];
    }

    private async _connectLoop() {
        while (true) {
            // Snapshot current session state before this attempt so the agent can
            // reconcile on reconnect (the snapshot from the previous connection).
            this._lastSessionSnapshot = this._serializeSessionSnapshot();

            const wsBase = this._apiUrl
                .replace(/^https:/, "wss:")
                .replace(/^http:/, "ws:");
            const url = `${wsBase}/ws/agent/client/?token=${encodeURIComponent(this._token!)}`;
            LOG("connecting", wsBase);

            const socket: WsHandle = consumeWS(url, (envelope: any) => {
                if (this._wsConn === socket) runInAction(() => this._agentAnswered());
                this._handleMessage(envelope);
            }, {
                onClose: (code, reason) => {
                    if (this._wsConn === socket) runInAction(() => this._socketClosed(code, reason));
                },
                onOpen: () => {
                    LOG("connected");
                    // The snapshot must be the first message: the backend reads it as the snapshot,
                    // and an RPC arriving first causes it to start fresh (state=None).
                    // isConnected turns true only on the agent's answer (_agentAnswered).
                    LOG("sending snapshot", this._lastSessionSnapshot);
                    // RPCs stay held (awaitingInitialState, set on the drop) until /container arrives.
                    const conn = this._wsConn!;
                    this._initialStateTimer = setTimeout(() => {
                        if (this._wsConn !== conn || !this.awaitingInitialState) return;
                        LOG("no initial state after", INITIAL_STATE_TIMEOUT_MS, "ms: releasing held RPCs");
                        runInAction(() => this._initialStateArrived());
                    }, INITIAL_STATE_TIMEOUT_MS);
                    // Tracked under a request_id like any request: the agent acknowledges it
                    // with an empty response, which would otherwise arrive id-less and be
                    // dispatched as a server push with a null body.
                    const snapshotRequestId = crypto.randomUUID();
                    this._pendingRequests.set(snapshotRequestId, {
                        mode: "request",
                        resolve: () => {},
                        reject: (err: Error) => LOG("session_snapshot failed:", err),
                        itemBuffer: [],
                    });
                    for (const frame of buildFrames(this._lastSessionSnapshot, {
                        request_id: snapshotRequestId,
                        msg_type: "request",
                        req_type: "session_snapshot",
                    })) {
                        this._wsConn!.send(frame);
                    }
                    // Do NOT reset this.session here: keep existing observable state so
                    // components see no empty-state flash. The agent will reconcile to
                    // match our snapshot and then stream the initial state via
                    // session_producer, whose `add` ops will overwrite each field in place.
                    if (this._watchPayload) this.request(this._watchPayload);
                    if (this._gitWatchPayload) this.request(this._gitWatchPayload);
                    this._launchProducers();
                    this._flushRpcQueue();
                },
            });
            this._wsConn = socket;
            try {
                await socket.consume();
            } finally {
                this._cancelProducers();
                this._wsConn?.close();
                this._wsConn = null;
                this._chunkBuffer.clear();
                // Resolve only non-rpc pending request()s with null (existing behaviour);
                // reject streamRequest()s. RPC entries stay in _rpcQueue and will be
                // re-sent on reconnect so their callers transparently wait without ever
                // seeing a transport error.
                const rpcIds = new Set(this._rpcQueue.map(e => e.request_id));
                this._pendingRequests.forEach((entry, id) => {
                    if (rpcIds.has(id)) return;
                    if (entry.mode === "request") {
                        entry.resolve(null);
                    } else {
                        entry.reject(new RpcError("Disconnected", "disconnected"));
                    }
                });
                // Clear ALL entries from _pendingRequests — RPC entries are re-added and
                // re-sent by _flushRpcQueue() on reconnect. Leaving them here causes
                // _flushRpcQueue to skip them (the has() check), so they're never re-sent
                // and _pendingRpcCount stays permanently elevated, blocking _initSession.
                this._pendingRequests.clear();
                if (this._initialStateTimer !== null) clearTimeout(this._initialStateTimer);
                this._initialStateTimer = null;
                runInAction(() => {
                    this.isConnected = false;
                    this.awaitingInitialState = true;
                });
            }
            await sleep(1_000);
        }
    }

    /** Reassemble chunked envelope frames and dispatch the completed payload. */
    private _handleMessage(envelope: any) {
        const chunkId: string = envelope.chunk_id;
        const buffered = (this._chunkBuffer.get(chunkId) ?? "") + (envelope.data ?? "");
        if (!envelope.chunk_end) {
            this._chunkBuffer.set(chunkId, buffered);
            return;
        }
        this._chunkBuffer.delete(chunkId);
        let payload: any;
        try {
            payload = JSON.parse(buffered);
        } catch {
            return;
        }
        this._dispatchBody(envelope.request_id, envelope.msg_type, payload);
    }

    private _dispatchBody(requestId: string | undefined, msgType: string, payload: any) {
        const entry = requestId ? this._pendingRequests.get(requestId) : undefined;
        if (!entry) {
            // Server-initiated push (change_event) -- no request_id we're tracking.
            if (payload == null) {
                console.debug("[agent] ignoring untracked message without a body", msgType, requestId);
                return;
            }
            PUSH_LOG("<-", payload?.type ?? payload);
            runInAction(() => this._handlersRouter.dispatch(payload, this._root));
            return;
        }
        const forget = () => {
            this._pendingRequests.delete(requestId!);
            this._rpcQueue = this._rpcQueue.filter(e => e.request_id !== requestId);
        };
        switch (msgType) {
            case "error":
                recordRpcIn(requestId!, false);
                forget();
                entry.reject(RpcError.fromPayload(payload));
                return;
            case "response":
                recordRpcIn(requestId!, true);
                forget();
                if (entry.mode === "request") {
                    entry.resolve(payload);
                } else {
                    entry.onItem?.(payload);
                    entry.onDone?.();
                }
                return;
            case "stream_response":
                if (entry.mode === "request") {
                    entry.itemBuffer.push(payload);
                } else {
                    entry.onItem?.(payload);
                }
                return;
            case "stream_response_done":
                recordRpcIn(requestId!, true);
                forget();
                if (entry.mode === "request") {
                    entry.resolve(entry.itemBuffer);
                } else {
                    entry.onDone?.();
                }
                return;
        }
    }
}
