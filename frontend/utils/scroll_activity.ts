// Tracks whether a scroll surface (the code editor) is currently scrolling, so that
// expensive background work (applying pushed store updates) can wait until it stops.
//
// Each source reports movement with ping(source). A source counts as scrolling until
// SCROLL_IDLE_MS pass without a ping (plain scroll-end idle window; the editor emits
// no event for the end of a fling). release(source) ends it at once, so a disposed
// editor can never leave the app stuck in the scrolling state.

export const SCROLL_IDLE_MS = 120;

const timers = new Map<object, number>();
const idleListeners = new Set<() => void>();

export function isScrolling(): boolean {
    return timers.size > 0;
}

/** Called each time `source` scrolled. */
export function pingScroll(source: object): void {
    const prev = timers.get(source);
    if (prev !== undefined) clearTimeout(prev);
    timers.set(source, window.setTimeout(() => release(source), SCROLL_IDLE_MS));
}

/** Ends the scrolling state of `source` (idle reached or source disposed). */
export function release(source: object): void {
    const t = timers.get(source);
    if (t === undefined) return;
    clearTimeout(t);
    timers.delete(source);
    if (timers.size === 0) for (const cb of [...idleListeners]) cb();
}

/** cb runs whenever the last scrolling source went idle. Returns unsubscribe. */
export function onScrollIdle(cb: () => void): () => void {
    idleListeners.add(cb);
    return () => { idleListeners.delete(cb); };
}
