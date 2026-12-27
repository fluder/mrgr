// Hook for app code: the record* helpers are no-ops unless the recorder is running, and
// this file never imports rrweb, so call sites cost nothing when recording is off.
type Sink = (tag: string, payload: Record<string, unknown>) => void;

let sink: Sink | null = null;
const rpcStarted = new Map<string, number>();

export function setCustomEventSink(next: Sink | null): void {
    sink = next;
}

type EditorPauser = (root: Element) => () => void;

let editorPauser: EditorPauser | null = null;

export function setEditorPauser(next: EditorPauser | null): void {
    editorPauser = next;
}

/** Leaves the text changes of the editors under `root` out of the recording until the returned
 * function is called, which records their present state. */
export function pauseEditorRecording(root: Element): () => void {
    return editorPauser?.(root) ?? (() => {});
}

/** Adds a custom event (tag + small JSON payload) to the running recording. */
export function recordCustom(tag: string, payload: Record<string, unknown>): void {
    sink?.(tag, payload);
}

/** Outgoing RPC. Method names only, never arguments (they may hold secrets).
 * The request id is the only correlation id the frontend has; it doubles as traceId. */
export function recordRpcOut(id: string, method: string): void {
    if (!sink) return;
    rpcStarted.set(id, performance.now());
    sink("mrgr/rpc", { dir: "out", method, id, traceId: id });
    sink("mrgr/trace", { traceId: id, name: method });
}

/** Incoming RPC response / error / end of stream. */
export function recordRpcIn(id: string, ok: boolean, method?: string): void {
    if (!sink) return;
    const t0 = rpcStarted.get(id);
    rpcStarted.delete(id);
    sink("mrgr/rpc", {
        dir: "in", method: method ?? "", id, traceId: id, ok,
        ms: t0 === undefined ? undefined : Math.round(performance.now() - t0),
    });
}

/** One observable patch op: path and op only, values may hold vault data. */
export function recordPatch(store: string, op: string, path: string): void {
    sink?.("mrgr/patch", { store, op, path });
}
