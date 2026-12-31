/** What a component tells FollowScroller so that the browser can scroll for it. All positions are px. */
export interface FollowAdapter {
    /** How far the component can scroll on each axis. */
    scrollRange(): { x: number; y: number };
    position(): { x: number; y: number };
    /** Move there at once (synchronously). */
    moveTo(x: number, y: number): void;
    /** The position changed, by this adapter or by the component itself. */
    onMoved(listener: () => void): () => void;
    onResized(listener: () => void): () => void;
    /** The target sits in a part that scrolls on its own (a popup): the wheel is the component's. */
    scrollsItself(target: Element): boolean;
}

// Browsers limit the height of an element (Chromium about 33.5M px, Firefox about 17.8M px). Content beyond
// this cap is mapped linearly, so there one scrolled px moves the component by more than one.
const MAX_SPACER_PX = 15_000_000;

/** Keeps a native scroller and a component in step, both ways. Returns the cleanup.
 *  `holdOnPinch`: two fingers belong to the component (zoom), the browser must not scroll with them. */
export function follow(viewport: HTMLElement, spacer: HTMLElement, sticky: HTMLElement, adapter: FollowAdapter, holdOnPinch = false): () => void {
    // Component px per scroller px (1 unless the content is over the cap).
    let ratioX = 1, ratioY = 1;
    // The scroller position both sides agree on: its scroll event carries nothing new.
    let lastX = -1, lastY = -1;
    let moving = false;
    // The browser has scrolled since the last jump, so a run-out may still be going.
    let mayRunOut = false;
    // Two fingers came down: the browser may not scroll until all are up.
    let held = false;

    const resize = (): boolean => {
        const width = viewport.clientWidth, height = viewport.clientHeight;
        if (!width || !height) return false;  // not displayed
        const range = adapter.scrollRange();
        const x = Math.min(range.x, MAX_SPACER_PX - width);
        const y = Math.min(range.y, MAX_SPACER_PX - height);
        ratioX = x > 0 ? range.x / x : 1;
        ratioY = y > 0 ? range.y / y : 1;
        sticky.style.width = `${width}px`;
        sticky.style.height = `${height}px`;
        spacer.style.width = `${width + x}px`;
        spacer.style.height = `${height + y}px`;
        return true;
    };

    // The component is the truth: bring the scroller to it.
    const sync = () => {
        if (moving || !resize()) return;
        const position = adapter.position();
        const x = position.x / ratioX, y = position.y / ratioY;
        // Writing a position the scroller already has would end a run-out for nothing.
        if (Math.abs(viewport.scrollLeft - x) < 1 && Math.abs(viewport.scrollTop - y) < 1) return;
        // Taking the overflow away for a moment ends the browser's run-out, which would otherwise land past the target.
        // Only when there can be one: it costs a layout, too much for every step of a drag.
        const halt = mayRunOut && !held;  // a held scroller has no run-out and must stay without overflow
        if (halt) viewport.style.overflow = 'hidden';
        viewport.scrollLeft = x;
        viewport.scrollTop = y;
        if (halt) {
            void viewport.offsetHeight;
            viewport.style.overflow = '';
            mayRunOut = false;
        }
        lastX = viewport.scrollLeft;
        lastY = viewport.scrollTop;
    };

    const onScroll = () => {
        const x = viewport.scrollLeft, y = viewport.scrollTop;
        if (held || (x === lastX && y === lastY)) return;
        lastX = x;
        lastY = y;
        mayRunOut = true;
        moving = true;
        try {
            adapter.moveTo(x * ratioX, y * ratioY);
        } finally {
            moving = false;
        }
    };

    const fingers = (e: TouchEvent) => Array.from(e.touches).filter(t => viewport.contains(t.target as Node)).length;
    // A scroll that a first finger has already started cannot be cancelled by a second one (touchmove is no
    // longer cancelable, touch-action counts only at the start): taking the overflow away ends it at once.
    const onTouchStart = (e: TouchEvent) => {
        if (held || fingers(e) < 2) return;
        held = true;
        mayRunOut = false;
        viewport.style.overflow = 'hidden';
    };
    const onTouchEnd = (e: TouchEvent) => {
        if (!held || fingers(e) > 0) return;
        held = false;
        viewport.style.overflow = '';
        sync();
    };
    if (holdOnPinch) {
        viewport.addEventListener('touchstart', onTouchStart, { passive: true });
        viewport.addEventListener('touchend', onTouchEnd, { passive: true });
        viewport.addEventListener('touchcancel', onTouchEnd, { passive: true });
    }

    viewport.addEventListener('scroll', onScroll, { passive: true });
    const unsubscribeMoved = adapter.onMoved(sync);
    const unsubscribeResized = adapter.onResized(resize);
    // Also restores the position after the box was not displayed (a browser may drop it then).
    const observer = new ResizeObserver(sync);
    observer.observe(viewport);
    sync();

    return () => {
        observer.disconnect();
        unsubscribeMoved();
        unsubscribeResized();
        viewport.removeEventListener('scroll', onScroll);
        viewport.removeEventListener('touchstart', onTouchStart);
        viewport.removeEventListener('touchend', onTouchEnd);
        viewport.removeEventListener('touchcancel', onTouchEnd);
        if (held) viewport.style.overflow = '';
    };
}
