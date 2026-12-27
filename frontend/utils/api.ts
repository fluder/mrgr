import { runInAction } from "mobx";
import { isScrolling, onScrollIdle } from "@/utils/scroll_activity";

const DRAIN_BUDGET_MS = 4;

export class ApiError extends Error {}
export class ApiServerError extends ApiError {
    code: number;
    /** The server's "detail" as sent: a text, or a list of {loc, msg} for refused request fields. */
    detail: unknown;

    constructor(message: string, code: number, detail?: unknown) {
        super(message);
        this.code = code;
        this.detail = detail;
    }
}


export async function performApiRequest(url: string, method: string, body?: any, headers?: any, options?: RequestInit) {
    let actualHeaders = {
        ...(headers || {}),
        "Content-Type": "application/json"
    }
    let response, responseData;
    try {
        response = await fetch(url, {
            ...options,
            method: method,
            body: body !== undefined ? JSON.stringify(body) : undefined,
            headers: actualHeaders
        });
    } catch (e) {
        throw new ApiError("Connection error");
    }
    try {
        responseData = await response.json();
    } catch (e) {
        throw new ApiError("Error reading json response");
    }
    if (response.status != 200) {
        // FastAPI puts the error text into "detail" (a list of objects for a request validation error).
        const detail = responseData?.detail;
        throw new ApiServerError(typeof detail === "string" ? detail : "Server error", response.status, detail);
    }
    return responseData;
}


export interface WsHandle {
    send(data: string): void;
    close(): void;
    /** Resolves when the connection closes (for any reason). */
    consume(): Promise<void>;
    /** Immediately resolve consume() without waiting for the socket to close.
     *  Use when the caller wants to abandon a zombie connection and reconnect. */
    abort(): void;
}

export function consumeWS(
    url: string,
    onMessage: (data: any) => void,
    callbacks?: { onOpen?: () => void; onClose?: (code: number, reason: string) => void },
): WsHandle {
    const ws = new WebSocket(url);
    let resolveConsume!: () => void;
    const consumed = new Promise<void>(resolve => { resolveConsume = resolve; });

    ws.onopen = () => callbacks?.onOpen?.();

    // Frames received while the editor scrolls (or while earlier frames are still
    // queued, to keep order) wait here as raw strings and are applied in small
    // per-frame batches once scrolling has stopped.
    const queue: string[] = [];
    let rafId: number | null = null;
    const process = (raw: string) => {
        let data: any;
        try { data = JSON.parse(raw); } catch { return; }
        onMessage(data);
    };
    const drainFrame = () => {
        rafId = null;
        if (isScrolling()) return; // resumed on idle
        const start = performance.now();
        runInAction(() => {
            while (queue.length && !isScrolling()) {
                process(queue.shift()!);
                if (performance.now() - start >= DRAIN_BUDGET_MS) break;
            }
        });
        scheduleDrain();
    };
    const scheduleDrain = () => {
        if (rafId === null && queue.length && !isScrolling()) rafId = requestAnimationFrame(drainFrame);
    };
    const unsubscribeIdle = onScrollIdle(scheduleDrain);
    const dropQueue = () => {
        unsubscribeIdle();
        queue.length = 0;
        if (rafId !== null) { cancelAnimationFrame(rafId); rafId = null; }
    };

    ws.onmessage = (event: MessageEvent) => {
        const raw = event.data as string;
        if (queue.length || isScrolling()) {
            queue.push(raw);
            scheduleDrain();
            return;
        }
        process(raw);
    };

    // A closed connection's queue is dropped: the reconnect resyncs state from a snapshot.
    ws.onclose = (event: CloseEvent) => {
        dropQueue();
        callbacks?.onClose?.(event.code, event.reason);
        resolveConsume();
    };

    return {
        send: (data: string) => { if (ws.readyState === WebSocket.OPEN) ws.send(data); },
        close: () => { dropQueue(); ws.close(); },
        consume: () => consumed,
        abort: () => { dropQueue(); resolveConsume(); ws.close(); },
    };
}

export function consumeSSE(url: string, onMessage: any, abortSignal: AbortSignal): Promise<void> {
    return new Promise((resolve) => {
        let eventSource = new EventSource(url);
        eventSource.onmessage = (event) => {
            if (event.data == "") {
                eventSource.close();
            } else {
                let data = JSON.parse(event.data);
                onMessage(data);
            }
        }
        eventSource.onerror = (event: any) => {
            if (event.eventPhase == EventSource.CLOSED) {
                eventSource.close();
                resolve();
            }
        }
        abortSignal.addEventListener('abort', () => {
            eventSource.close();
            resolve();
        }, {once: true});
    });
}
