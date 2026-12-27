import { useEffect, useRef, useState } from "react";
import { useInputEvent, useInputManager } from "@/components/toolkit/InputProvider";
import type { Point } from "@/utils/input_manager";

/** Marks a child of a TabList as movable; tabs move only among those with the same value. */
export const TAB_REORDER_ATTR = "data-tab-reorder";
/** Marks a sticky end child, which covers the end of the row. */
export const TAB_STICKY_END_ATTR = "data-tab-sticky-end";
/** Marks a sticky start child, which covers the start of the row. */
export const TAB_STICKY_START_ATTR = "data-tab-sticky-start";
/** Set on the tab being dragged. */
export const TAB_DRAGGING_ATTR = "data-tab-dragging";

const MOVE_THRESHOLD_PX = 6;
const EDGE_PX = 40;
const SCROLL_STEP_PX = 8;

export interface TabReorderHandlers {
    /** A tab was dragged; `from` and `to` count only the tabs of its group. */
    onReorder?: (group: string, from: number, to: number) => void;
    /** A touch long press on a tab was released without moving. */
    onHoldRelease?: (group: string, index: number, x: number, y: number) => void;
}

interface Drag {
    tab: HTMLElement;
    start: Point;
    pointer: Point;
    moved: boolean;
    touch: boolean;
}

/** Drag to reorder the tabs of a scrolling row: mouse drag, or long press and move. */
export function useTabReorder(listRef: { current: HTMLDivElement | null }, handlers: TabReorderHandlers) {
    const enabled = !!(handlers.onReorder || handlers.onHoldRelease);
    const manager = useInputManager();
    const handlersRef = useRef(handlers);
    handlersRef.current = handlers;
    const drag = useRef<Drag | null>(null);
    const frame = useRef<number | null>(null);
    const swallowClick = useRef(false);
    const lastPointerType = useRef("");
    const [touchHeld, setTouchHeld] = useState(false);

    const tabAt = (target: Element | null): HTMLElement | null => {
        const tab = target?.closest<HTMLElement>(`[${TAB_REORDER_ATTR}]`);
        return tab && tab.parentElement === listRef.current ? tab : null;
    };

    const groupOf = (tab: HTMLElement) => {
        const group = tab.getAttribute(TAB_REORDER_ATTR)!;
        const tabs = Array.from(listRef.current?.children ?? [])
            .filter((el): el is HTMLElement => el.getAttribute(TAB_REORDER_ATTR) === group);
        return { group, tabs, from: tabs.indexOf(tab) };
    };

    const targetIndex = (tabs: HTMLElement[], tab: HTMLElement, x: number) =>
        tabs.filter(el => {
            if (el === tab) return false;
            const rect = el.getBoundingClientRect();
            return rect.left + rect.width / 2 < x;
        }).length;

    const clearMarker = () => {
        listRef.current?.querySelectorAll("[data-tab-drop]").forEach(el => el.removeAttribute("data-tab-drop"));
    };

    const mark = () => {
        const d = drag.current;
        clearMarker();
        if (!d?.moved || !handlersRef.current.onReorder) return;
        const { tabs, from } = groupOf(d.tab);
        const to = targetIndex(tabs, d.tab, d.pointer.x);
        if (from < 0 || to === from) return;
        const others = tabs.filter(el => el !== d.tab);
        if (to < others.length) others[to].setAttribute("data-tab-drop", "before");
        else others[others.length - 1]?.setAttribute("data-tab-drop", "after");
    };

    const edgeDirection = () => {
        const list = listRef.current;
        const d = drag.current;
        if (!list || !d?.moved) return 0;
        const rect = list.getBoundingClientRect();
        const sticky = list.querySelector<HTMLElement>(`[${TAB_STICKY_END_ATTR}]`)?.offsetWidth ?? 0;
        const stickyStart = list.querySelector<HTMLElement>(`[${TAB_STICKY_START_ATTR}]`)?.offsetWidth ?? 0;
        if (d.pointer.x < rect.left + stickyStart + EDGE_PX) return -1;
        return d.pointer.x > rect.right - sticky - EDGE_PX ? 1 : 0;
    };

    // Scrolls frame by frame while the pointer rests at an edge of the row.
    const scrollAtEdge = () => {
        frame.current = null;
        const list = listRef.current;
        const direction = edgeDirection();
        if (!list || !direction) return;
        list.scrollLeft += direction * SCROLL_STEP_PX;
        mark();
        frame.current = requestAnimationFrame(scrollAtEdge);
    };

    const stop = () => {
        if (frame.current !== null) cancelAnimationFrame(frame.current);
        frame.current = null;
        clearMarker();
        drag.current?.tab.removeAttribute(TAB_DRAGGING_ATTR);
        drag.current = null;
        setTouchHeld(false);
    };

    const begin = (tab: HTMLElement, point: Point, touch: boolean) => {
        stop();
        drag.current = { tab, start: point, pointer: point, moved: false, touch };
    };

    const move = (point: Point) => {
        const d = drag.current;
        if (!d) return;
        d.pointer = point;
        if (!d.moved) {
            if (!handlersRef.current.onReorder) return;
            if (Math.hypot(point.x - d.start.x, point.y - d.start.y) < MOVE_THRESHOLD_PX) return;
            d.moved = true;
            d.tab.setAttribute(TAB_DRAGGING_ATTR, "");
        }
        mark();
        if (frame.current === null) scrollAtEdge();
    };

    const drop = () => {
        const d = drag.current;
        if (!d) return;
        const { group, tabs, from } = groupOf(d.tab);
        const to = d.moved ? targetIndex(tabs, d.tab, d.pointer.x) : from;
        stop();
        if (from < 0) return;
        if (d.moved) {
            if (to !== from) handlersRef.current.onReorder?.(group, from, to);
        } else if (d.touch) {
            handlersRef.current.onHoldRelease?.(group, from, d.start.x, d.start.y);
        }
    };

    useInputEvent("drag", e => {
        if (e.phase === "start") {
            swallowClick.current = false;
            const tab = e.button === 0 && handlersRef.current.onReorder ? tabAt(e.startTarget) : null;
            if (tab) begin(tab, e.position, false);
        } else if (drag.current && !drag.current.touch) {
            if (e.phase === "change") move(e.position);
            else {
                // The click that follows the release must not select or close a tab.
                swallowClick.current = drag.current.moved;
                if (e.phase === "end") drop();
                else stop();
            }
        }
    });

    useInputEvent("long_press", e => {
        if (e.phase === "start") {
            const h = handlersRef.current;
            const tab = h.onReorder || h.onHoldRelease ? tabAt(e.startTarget) : null;
            if (!tab) return false;
            begin(tab, e.position, true);
            if (h.onReorder) tab.setAttribute(TAB_DRAGGING_ATTR, "");
            setTouchHeld(true);
            return true;
        }
        if (!drag.current?.touch) return false;
        if (e.phase === "change") move(e.position);
        else if (e.phase === "end") drop();
        else stop();
        return true;
    });

    useEffect(() => {
        const list = listRef.current;
        if (!manager || !list || !enabled) return;
        return manager.blockPanDuringLongPress(list);
    }, [manager, enabled]);

    useEffect(() => stop, []);

    return {
        /** A finger holds a tab: the row is not to be taken for a swipe. */
        touchHeld,
        /** The row's own scrolling moved the tabs under a resting pointer. */
        onScroll: mark,
        listProps: {
            onPointerDownCapture: (e: React.PointerEvent) => { lastPointerType.current = e.pointerType; },
            // Android opens a context menu on long press by itself; here the long press picks the tab up.
            onContextMenuCapture: (e: React.MouseEvent) => {
                if (!enabled || lastPointerType.current !== "touch") return;
                e.preventDefault();
                e.stopPropagation();
            },
            onClickCapture: (e: React.MouseEvent) => {
                if (!swallowClick.current) return;
                swallowClick.current = false;
                e.preventDefault();
                e.stopPropagation();
            },
        },
    };
}
