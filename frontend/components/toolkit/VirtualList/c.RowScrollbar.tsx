import React from "react";
import { VListHandle } from "virtua";

// Our own scrollbar of a virtualized timeline list (the native one is hidden by CSS; wheel, touch and keyboard still
// scroll natively). Thumb position and size come from the ROW position, not from pixels: row heights are estimates
// until rows are measured, so a pixel-based thumb changes size and jumps while the user scrolls through unseen rows.
//  - size: a constant number of rows out of all rows (never changes while rows get measured),
//  - position: the row at the top of the view plus the fraction inside it, out of the rows that can scroll.
// The thumb is moved by CSS variables set directly on its element from the list's scroll events: no React state, no
// store write, nothing that re-renders rows.
const NOMINAL_ROWS = 5;

type Position = { start: number; end: number };

// How many of the ascending row indexes come before `index`.
function countBelow(shown: number[], index: number): number {
    let low = 0, high = shown.length;
    while (low < high) {
        const mid = (low + high) >> 1;
        if (shown[mid] < index) low = mid + 1; else high = mid;
    }
    return low;
}

// virtua's row at `offset` of the scroller. While an iOS finger or momentum scroll lasts, virtua holds back its move for
// rows added or resized above the view: its row offsets are then short by that amount (getItemOffset(0) is minus it),
// but findItemIndex does not count it.
export const rowAt = (h: VListHandle, offset: number) => h.findItemIndex(offset - h.getItemOffset(0));

// Row position (fractional row index) of the top and the bottom edge of the view, from the list's cached row sizes.
function rowPosition(list: VListHandle, top: number, height: number, shown?: number[]): Position {
    const at = (y: number) => {
        const index = rowAt(list, y);
        const size = list.getItemSize(index) || 1;
        const inside = Math.min(1, Math.max(0, (y - list.getItemOffset(index)) / size));
        if (!shown) return index + inside;
        const before = countBelow(shown, index);
        return before + (shown[before] === index ? inside : 0);
    };
    return { start: at(top), end: at(top + height) };
}

export const RowScrollbar = React.memo(function RowScrollbar(props: { getList: () => VListHandle | null; count: number; shownRows?: number[]; onEnd: () => void; onDrag?: (on: boolean) => void }) {
    const trackRef = React.useRef<HTMLDivElement>(null);
    const thumbRef = React.useRef<HTMLDivElement>(null);
    const latest = React.useRef(props);
    latest.current = props;
    const visibleRows = React.useRef(NOMINAL_ROWS);  // rows in view at the last update (the thumb range is count - visibleRows)
    const dragging = React.useRef(false);
    const shown = React.useRef<boolean | null>(null);
    const sizeVar = React.useRef("");

    const scrollerOf = () => trackRef.current?.parentElement?.querySelector<HTMLElement>(".virtual_list__scroller") ?? null;
    const place = (t: number) => thumbRef.current?.style.setProperty("--row_scrollbar_t", String(Math.min(1, Math.max(0, t))));

    const update = (target?: HTMLElement) => {
        if (dragging.current) return;
        const list = latest.current.getList(), scroller = target ?? scrollerOf(), thumb = thumbRef.current;
        const shownRows = latest.current.shownRows, count = shownRows?.length ?? latest.current.count;
        if (!list || !scroller || !thumb) return;
        // all layout reads first, then the writes: no forced style / layout in the scroll path
        const top = scroller.scrollTop, height = scroller.clientHeight, scrollable = count > 1 && scroller.scrollHeight > height + 1;
        if (shown.current !== scrollable) { shown.current = scrollable; thumb.style.display = scrollable ? "" : "none"; }
        if (!scrollable) return;
        const { start, end } = rowPosition(list, top, height, shownRows);
        visibleRows.current = Math.max(0.01, end - start);
        const size = `${Math.min(100, (NOMINAL_ROWS / count) * 100)}%`;
        if (sizeVar.current !== size) { sizeVar.current = size; thumb.style.setProperty("--row_scrollbar_size", size); }
        const range = count - visibleRows.current;
        place(range > 0 ? start / range : 0);
    };

    React.useEffect(() => {
        const host = trackRef.current?.parentElement;
        if (!host) return;
        // scroll events do not bubble: listen in the capture phase on the list's container (survives replaced elements)
        const onScroll = (e: Event) => {
            const t = e.target as HTMLElement;
            if (t.classList?.contains("virtual_list__scroller")) update(t);
        };
        host.addEventListener("scroll", onScroll, { capture: true, passive: true });
        return () => host.removeEventListener("scroll", onScroll, { capture: true });
    }, []);
    React.useEffect(() => update(), [props.count, props.shownRows?.length]);
    React.useEffect(() => () => { if (dragging.current) latest.current.onDrag?.(false); }, []);  // unmounted mid-drag: the owner's guard goes too

    // Drag: the pointer's place on the track is a row position; scroll there.
    const scrollToTrackFraction = (t: number) => {
        const list = latest.current.getList(), scroller = scrollerOf(), rows = latest.current.shownRows, count = rows?.length ?? latest.current.count;
        if (!list || !scroller) return;
        place(t);
        if (t >= 1) { latest.current.onEnd(); return; }  // the owner's jump to the bottom: sticks and follows the rows measured on arrival
        const position = t * Math.max(0, count - visibleRows.current);
        const at = Math.min(count - 1, Math.floor(position)), index = rows ? rows[at] : at;
        list.scrollToIndex(index, { align: "start", offset: (position - at) * (list.getItemSize(index) || 0) });
    };
    const onThumbDown = (e: React.PointerEvent<HTMLDivElement>) => {
        const thumb = thumbRef.current, track = trackRef.current;
        if (!thumb || !track) return;
        e.preventDefault();  // no stopPropagation: the list container's pointerdown handler must see the drag (the user acted: no re-pin)
        try { thumb.setPointerCapture(e.pointerId); } catch { /* no active pointer (synthetic events): the thumb still gets the moves */ }
        dragging.current = true;
        latest.current.onDrag?.(true);
        const grab = e.clientY - thumb.getBoundingClientRect().top;
        let atEnd = false;
        const move = (ev: PointerEvent) => {
            const box = track.getBoundingClientRect(), free = box.height - thumb.offsetHeight;
            if (free > 0) {
                const t = (ev.clientY - box.top - grab) / free;
                atEnd = t >= 1 - 2 / free;
                scrollToTrackFraction(atEnd ? 1 : t);  // the last 2 px of the track are the end: exact jump to the bottom
            }
        };
        const up = () => {
            thumb.removeEventListener("pointermove", move);
            thumb.removeEventListener("pointerup", up);
            thumb.removeEventListener("pointercancel", up);
            dragging.current = false;
            latest.current.onDrag?.(false);
            if (atEnd) latest.current.onEnd();  // released at the end of the track: finish the jump now that the drag guard is off
            update();
        };
        thumb.addEventListener("pointermove", move);
        thumb.addEventListener("pointerup", up);
        thumb.addEventListener("pointercancel", up);
    };
    // A click on the track outside the thumb pages towards it.
    const onTrackDown = (e: React.PointerEvent<HTMLDivElement>) => {
        const thumb = thumbRef.current, scroller = scrollerOf();
        if (e.target !== trackRef.current || !thumb || !scroller) return;
        const dir = e.clientY < thumb.getBoundingClientRect().top ? -1 : 1;
        scroller.scrollTop += dir * scroller.clientHeight * 0.9;
    };

    return (
        <div className="row_scrollbar" ref={trackRef} onPointerDown={onTrackDown} data-testid="row-scrollbar">
            <div className="row_scrollbar__thumb" ref={thumbRef} onPointerDown={onThumbDown} />
        </div>
    );
}, (a, b) => a.count === b.count && a.shownRows?.join() === b.shownRows?.join());
