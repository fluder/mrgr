import React, { forwardRef, useEffect, useRef, useState } from "react";
import { TAB_DRAGGING_ATTR, TAB_STICKY_END_ATTR, TAB_STICKY_START_ATTR, useTabReorder, type TabReorderHandlers } from "./useTabReorder";
import { SWIPE_GUARD_CLASS } from "@/utils/swipe";
import "./s.tabs.css";
import { scrollSideways } from "./scrollSideways";

export { TAB_REORDER_ATTR, TAB_STICKY_END_ATTR, TAB_STICKY_START_ATTR } from "./useTabReorder";

/** Marks the active tab inside a TabList; the list scrolls it into view. */
export const TAB_ACTIVE_ATTR = "data-tab-active";

/**
 * Horizontally scrolling row of tabs: vertical wheel scrolls it sideways,
 * touch / touchpad scroll natively, tabs never shrink, the scrollbar is hidden,
 * and the active tab (child with data-tab-active) is kept in view. With `onReorder`,
 * children marked data-tab-reorder can be dragged to a new place.
 */
export const TabList = forwardRef<HTMLDivElement, TabReorderHandlers & {
    className?: string;
    activeKey?: string | null;
    /** Fade the side that has more tabs (colour: --tab-fade-bg, the row's flex gap: --tab-gap). */
    fades?: boolean;
    children?: React.ReactNode;
}>((props, fwdRef) => {
    const innerRef = useRef<HTMLDivElement | null>(null);

    const setRef = (el: HTMLDivElement | null) => {
        innerRef.current = el;
        if (typeof fwdRef === "function") fwdRef(el);
        else if (fwdRef) fwdRef.current = el;
    };

    const reorder = useTabReorder(innerRef, props);

    const [fade, setFade] = useState({ start: false, end: false });

    // Overflow state from the geometry: re-read on every render, scroll and resize
    // (a hidden pane reports 0 width and gets its real size back through the observer).
    const measure = () => {
        const list = innerRef.current;
        if (!list) return;
        const start = list.scrollLeft > 1;
        // the sticky end child is always visible, so it does not count as "more to scroll"
        const reserved = list.querySelector<HTMLElement>(`[${TAB_STICKY_END_ATTR}]`)?.offsetWidth ?? 0;
        const end = list.scrollLeft + list.clientWidth < list.scrollWidth - reserved - 1;
        setFade(f => (f.start === start && f.end === end ? f : { start, end }));
    };

    const revealActive = () => {
        const list = innerRef.current;
        const tab = list?.querySelector<HTMLElement>(`[${TAB_ACTIVE_ATTR}]`);
        if (!list || !tab || list.clientWidth === 0) return;
        if (list.querySelector(`[${TAB_DRAGGING_ATTR}]`)) return;  // a drag scrolls the row itself
        const listRect = list.getBoundingClientRect();
        const tabRect = tab.getBoundingClientRect();
        const left = tabRect.left - listRect.left + list.scrollLeft;
        const right = left + tabRect.width;
        const sticky = list.querySelector<HTMLElement>(`[${TAB_STICKY_END_ATTR}]`);
        const reserved = sticky ? sticky.offsetWidth : 0;
        const reservedStart = list.querySelector<HTMLElement>(`[${TAB_STICKY_START_ATTR}]`)?.offsetWidth ?? 0;
        if (left - reservedStart < list.scrollLeft) list.scrollLeft = left - reservedStart;
        else if (right > list.scrollLeft + list.clientWidth - reserved) list.scrollLeft = right - list.clientWidth + reserved;
    };

    useEffect(() => {
        revealActive();
    }, [props.activeKey]);

    useEffect(measure);

    useEffect(() => {
        const list = innerRef.current;
        if (!list) return;
        const ro = new ResizeObserver(() => { revealActive(); measure(); });
        ro.observe(list);
        return () => ro.disconnect();
    }, []);

    return (
        <div
            className={"tab_scroll" + (props.className ? ` ${props.className}` : "")
                + (props.fades ? " tab_scroll--fades" : "")
                + (fade.start ? " tab_scroll--fade_start" : "")
                + (fade.end ? " tab_scroll--fade_end" : "")
                + (reorder.touchHeld ? ` ${SWIPE_GUARD_CLASS}` : "")}
            ref={setRef}
            onWheel={scrollSideways}
            onScroll={() => { measure(); reorder.onScroll(); }}
            {...reorder.listProps}
        >
            {props.children}
        </div>
    );
});
