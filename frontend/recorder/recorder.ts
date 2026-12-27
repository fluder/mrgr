import type { eventWithTime } from "rrweb";
import { readRecorderConfig } from "./config";
import { setCustomEventSink, setEditorPauser } from "./events";
import { PAUSED_ATTRIBUTE, pauseEditorParts } from "./pauseEditor";
import { recorderStore } from "./store";

const FLUSH_INTERVAL_MS = 5000;
const FLUSH_SIZE_BYTES = 1_000_000;
const KEEPALIVE_MAX_BYTES = 64 * 1024;
const RETRY_DELAY_MS = 5000;
const MAX_PENDING_BATCHES = 100;
const MAX_EVENTS_PER_BATCH = 500;
const PROJECT_ID = "mrgr";

// A full snapshot at most every 2 min of activity, so a replay of any moment starts from a recent one.
const CHECKOUT_EVERY_MS = 120_000;

const MAX_URL_LENGTH = 2000;
const MAX_USER_AGENT_LENGTH = 1000;

interface Viewport { w: number; h: number; deviceType: "desktop" | "mobile" | "tablet"; userAgent: string }

// Every batch carries what the server needs from the seq 0 batch of its recording instance
// (startedAt, url, viewport), fixed when the batch is made so a retry sends the same body.
interface Batch {
    batchId: string;
    sessionId: string;
    recordingInstanceId: string;
    startedAt: number;
    seq: number;
    url: string;
    viewport: Viewport;
    events: eventWithTime[];
    mark?: { title: string; taskId?: string };
}

// Elements whose subtree is replaced by an empty placeholder (never recorded): terminals
// and the vault (its tree, its editor panes, its modal). Components add the
// `rr-block` class for the editor panes that may show vault content (on a new node only,
// never toggled: rrweb keeps recording changes of nodes it already has); the selectors
// cover the rest.
const BLOCK_SELECTOR = ".xterm, .terminal_modal, .vault_browser, [class*=\"configure_vault_modal\"], [" + PAUSED_ATTRIBUTE + "]";
// Text of these is recorded as asterisks.
const MASK_TEXT_SELECTOR = ".rr-mask";

let started = false;
// A session belongs to one account on the server: it is replaced when the token changes
// (login, logout, account switch).
let sessionId = "";
let sessionToken: string | null = null;
let recordingInstanceId = "";
let startedAt = 0;
let seq = 0;
// Token the server answered 401 or 403 to: nothing is recorded or sent until the token changes.
let rejectedToken: string | null = null;
let buffer: eventWithTime[] = [];
let bufferBytes = 0;
let pendingMark: Batch["mark"];
// Batches not yet accepted by the server, oldest first. A batch keeps its batchId
// across retries so the server can drop duplicates.
const queue: Batch[] = [];
let sending = false;
// Set when the server reports its store full (507): nothing more is recorded or sent from this tab.
let stopped = false;
let retryTimer: ReturnType<typeof setTimeout> | undefined;
let stopRecording: (() => void) | undefined;
let takeFullSnapshot: (() => void) | undefined;
let addCustomEvent: ((tag: string, payload: unknown) => void) | undefined;

function currentViewport(): Viewport {
    const w = Math.round(window.innerWidth);
    return {
        w, h: Math.round(window.innerHeight),
        deviceType: w < 768 ? "mobile" : w < 1024 ? "tablet" : "desktop",
        userAgent: navigator.userAgent.slice(0, MAX_USER_AGENT_LENGTH),
    };
}

function newSession(token: string | null): void {
    sessionId = crypto.randomUUID();
    recordingInstanceId = crypto.randomUUID();
    startedAt = Date.now();
    seq = 0;
    sessionToken = token;
    // Lets tools find the recording of this tab (`document.documentElement.dataset.replaySession`).
    document.documentElement.dataset.replaySession = sessionId;
}

function buildBody(batch: Batch): string {
    return JSON.stringify({
        sessionId: batch.sessionId,
        batchId: batch.batchId,
        recordingInstanceId: batch.recordingInstanceId,
        recordingOrder: 0,
        seq: batch.seq,
        projectId: PROJECT_ID,
        startedAt: batch.startedAt,
        url: batch.url,
        viewport: batch.viewport,
        events: batch.events,
        ...(batch.mark ? { mark: batch.mark } : {}),
    });
}

/** Sends queued batches one by one, in order. Retryable failures (network, 429, 502-504,
 * no token yet) keep the batch and try again after RETRY_DELAY_MS: this timer is part of
 * the flush design, not an ordering workaround. Other failures drop the batch. */
async function pump(url: string): Promise<void> {
    if (sending) return;
    sending = true;
    try {
        while (queue.length) {
            const token = localStorage.getItem("token");
            if (!token) { scheduleRetry(url); return; }
            if (token === rejectedToken) { queue.length = 0; return; }
            let status = 0;
            let errorCode = "";
            try {
                const res = await fetch(url, {
                    method: "POST",
                    headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
                    body: buildBody(queue[0]),
                });
                status = res.status;
                // Error bodies are JSON from the replay app, HTML from nginx (e.g. 413 over 10 MiB), or text.
                if (status >= 400) errorCode = (await res.json().catch(() => null))?.error ?? "";
            } catch {
                status = 0;
            }
            if (status === 507 || (status === 413 && errorCode === "session_too_large")) { stopSending(); return; }
            if (status === 401 || status === 403) {
                // The token is not accepted (401) or its account doesn't record (403): drop everything, no retries
                // until it changes.
                rejectedToken = token;
                queue.length = 0;
                buffer = [];
                bufferBytes = 0;
                pendingMark = undefined;
                recorderStore.setSendFailed(status === 401);
                return;
            }
            const retry = status === 0 || status === 500 || status === 429 || status === 502 || status === 503 || status === 504;
            if (retry) {
                recorderStore.setSendFailed(true);
                scheduleRetry(url);
                return;
            }
            recorderStore.setSendFailed(status !== 200);
            queue.shift();
        }
    } finally {
        sending = false;
    }
}

function stopSending(): void {
    stopped = true;
    queue.length = 0;
    buffer = [];
    bufferBytes = 0;
    pendingMark = undefined;
    if (retryTimer) { clearTimeout(retryTimer); retryTimer = undefined; }
    stopRecording?.();
    setCustomEventSink(null);
    setEditorPauser(null);
    recorderStore.setRecording(false);
}

function scheduleRetry(url: string): void {
    if (retryTimer) return;
    retryTimer = setTimeout(() => { retryTimer = undefined; void pump(url); }, RETRY_DELAY_MS);
}

function flush(url: string, final = false): void {
    if (stopped) return;
    const token = localStorage.getItem("token");
    if (token !== null && token === rejectedToken) {
        buffer = [];
        bufferBytes = 0;
        pendingMark = undefined;
        return;
    }
    // The server rejects empty batches: with no events, a pending mark waits for the next batch.
    if (buffer.length) {
        // At most MAX_EVENTS_PER_BATCH events per batch; each part has its own batchId and seq.
        // The mark goes with the first part.
        const all = buffer;
        const viewport = currentViewport();
        const pageUrl = location.pathname.slice(0, MAX_URL_LENGTH);
        for (let i = 0; i < all.length; i += MAX_EVENTS_PER_BATCH) {
            queue.push({
                batchId: crypto.randomUUID(), sessionId, recordingInstanceId, startedAt, seq: seq++,
                url: pageUrl, viewport,
                events: all.slice(i, i + MAX_EVENTS_PER_BATCH), mark: i === 0 ? pendingMark : undefined,
            });
        }
        buffer = [];
        bufferBytes = 0;
        pendingMark = undefined;
        while (queue.length > MAX_PENDING_BATCHES) queue.shift();
        // Account changed since the session began: later events go to a new session, which
        // needs its own full snapshot to be playable.
        if (token !== sessionToken) {
            newSession(token);
            takeFullSnapshot?.();
        }
    }
    if (!final) { void pump(url); return; }
    // Page is closing: fire what is left with keepalive (needs a body <= 64 KiB; the
    // header rules out sendBeacon). Best effort; not retried.
    if (!token) return;
    for (const batch of queue.splice(0)) {
        const body = buildBody(batch);
        fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
            body,
            keepalive: body.length <= KEEPALIVE_MAX_BYTES,
        }).catch(() => {});
    }
}

// Chrome serializes a shorthand with var() that a later longhand overrides (e.g.
// `border: 2px solid var(--c); border-top-color: transparent`) as longhands with empty
// values (`border-top-width: ;`), and rrweb records stylesheets from that cssText, so such
// rules render without the shorthand in the replay. For a <style> element the source text
// has the original declarations: it replaces the recorded text when that has empty values.
const EMPTY_CSS_VALUE = ": ;";

interface RecordedNode { id: number; attributes?: Record<string, unknown>; childNodes?: RecordedNode[] }

function restoreStyleSource(node: RecordedNode, getNode: (id: number) => Node | null): void {
    const cssText = node.attributes?._cssText;
    if (typeof cssText === "string" && cssText.includes(EMPTY_CSS_VALUE)) {
        const el = getNode(node.id);
        // Several child text nodes would need rrweb's split markers: those keep the recorded text.
        if (el instanceof HTMLStyleElement && el.childNodes.length === 1 && el.textContent) {
            node.attributes!._cssText = el.textContent;
        }
    }
    node.childNodes?.forEach(child => restoreStyleSource(child, getNode));
}

function errorInfo(value: unknown): { message: string; stack?: string } {
    if (value instanceof Error) return { message: value.message, stack: value.stack };
    return { message: String(value) };
}

/** Whether the server records this account (it may record only some accounts); false when it can't be asked. */
async function accountRecords(url: string): Promise<boolean> {
    const token = localStorage.getItem("token");
    try {
        const res = await fetch(url, { headers: token ? { Authorization: "Bearer " + token } : {} });
        return res.ok && (await res.json())?.record === true;
    } catch {
        return false;
    }
}

/** Starts recording when the deployment config enables it and the server records this account; otherwise does
 * nothing. */
export async function startRecorder(): Promise<void> {
    const config = readRecorderConfig();
    if (!config || started) return;
    started = true;
    if (!(await accountRecords(config.url))) return;
    const { record, EventType, IncrementalSource } = await import("rrweb");
    const getNode = (id: number) => record.mirror.getNode(id);
    newSession(localStorage.getItem("token"));

    stopRecording = record({
        emit: event => {
            if (event.type === EventType.FullSnapshot) restoreStyleSource(event.data.node, getNode);
            if (event.type === EventType.IncrementalSnapshot && event.data.source === IncrementalSource.Mutation) {
                event.data.adds.forEach(add => restoreStyleSource(add.node, getNode));
            }
            buffer.push(event);
            bufferBytes += JSON.stringify(event).length;
            if (bufferBytes >= FLUSH_SIZE_BYTES || buffer.length >= MAX_EVENTS_PER_BATCH) flush(config.url);
        },
        blockSelector: BLOCK_SELECTOR,
        maskTextSelector: MASK_TEXT_SELECTOR,
        maskAllInputs: true,
        inlineStylesheet: true,
        checkoutEveryNms: CHECKOUT_EVERY_MS,
        sampling: { scroll: config.scrollMs },
    });
    addCustomEvent = record.addCustomEvent;
    takeFullSnapshot = () => record.takeFullSnapshot(true);

    setCustomEventSink((tag, payload) => addCustomEvent?.(tag, payload));
    setEditorPauser(root => pauseEditorParts(root, record.mirror));

    window.addEventListener("error", e => addCustomEvent?.("tinyreplay/error", { ...errorInfo(e.error ?? e.message), source: e.filename ? `${e.filename}:${e.lineno}` : undefined }));
    window.addEventListener("unhandledrejection", e => addCustomEvent?.("tinyreplay/error", { ...errorInfo(e.reason), source: "unhandledrejection" }));
    // Test tools name a moment (`window.__replayMark("before save")`); replay cuts can be anchored on it.
    (window as Window & { __replayMark?: (name: string) => void }).__replayMark = replayMark;
    window.addEventListener("pagehide", () => flush(config.url, true));
    setInterval(() => flush(config.url), FLUSH_INTERVAL_MS);
    recorderStore.setRecording(true);
}

/** Names this moment of the recording (`mark=<name>` anchors a share cut on it). */
export function replayMark(name: string): void {
    addCustomEvent?.("mrgr/qa-mark", { name: String(name).slice(0, 200) });
}

/** A share link (`/replay/k/s/<key>/`, no login) of this tab's whole recording, sent up to now; null on failure.
 * With `around` the link is a cut anchored on the named mark (`from` / `to` are offsets from it, e.g. "-5s", "+5s"). */
export async function createShare(title: string, around?: { mark: string; nth?: number; from?: string; to?: string }): Promise<string | null> {
    const config = readRecorderConfig();
    const token = localStorage.getItem("token");
    if (!config || !token || !sessionId) return null;
    flush(config.url);
    await pump(config.url);
    try {
        const res = await fetch(config.url + "share/", {
            method: "POST",
            headers: { "Content-Type": "application/json", Authorization: "Bearer " + token },
            body: JSON.stringify({ title: title.slice(0, 200), cuts: [around ? { recordingId: sessionId, ...around, mark: around.mark.slice(0, 200) } : { recordingId: sessionId }] }),
        });
        return res.ok ? String((await res.json()).url) : null;
    } catch {
        return null;
    }
}

/** Adds a user mark (title + optional task id): sent with the next batch, which goes out now. */
export function addMark(title: string, taskId: string): void {
    title = title.trim().slice(0, 200);
    if (!title) return; // the server rejects an empty title
    pendingMark = { title, ...(taskId ? { taskId: taskId.slice(0, 100) } : {}) };
    // A minimal event so the batch carrying the mark is never empty, even on an idle page.
    addCustomEvent?.("mrgr/mark", { title });
    const config = readRecorderConfig();
    if (config) flush(config.url);
    recorderStore.markSaved();
}
