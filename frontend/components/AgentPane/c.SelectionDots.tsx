import React from "react";
import { createPortal } from "react-dom";
import { t } from "@/i18n";
import { useInputEvent } from "@/components/toolkit/InputProvider";

const DOT_GAP_PX = 4;      // between a dot and its line
const DRAG_MIN_PX = 4;     // a shorter move is a click
const EDGE_PX = 28;        // a drag this close to the list's edge scrolls it
const EDGE_SPEED = 0.4;    // px per ms

type End = "start" | "end";
type Drag = {
    x: number; y: number;            // the pointer now
    downX: number; downY: number;
    grabX: number; grabY: number;    // from the moved end's line to the pointer, kept while dragging
    node: Node; offset: number;      // the end that stays
    scroller: HTMLElement | null;
    moved: boolean;
};

const elementOf = (node: Node) => node instanceof Element ? node : node.parentElement;

// The part of the list where its text is seen: the pinned prompt banners cover its top and bottom.
function seen(list: Element, root: HTMLElement) {
    const { top, bottom, left, right } = list.getBoundingClientRect();
    const banner = (edge: string) => root.querySelector(`.agent_pane__prompt_banner--${edge}`)?.getBoundingClientRect();
    return { top: Math.max(top, banner("top")?.bottom ?? top), bottom: Math.min(bottom, banner("bottom")?.top ?? bottom), left, right };
}

// The line boxes of the two ends of the range.
function endRects(range: Range): Record<End, DOMRect> | null {
    const all = Array.from(range.getClientRects());
    const wide = all.filter(r => r.width > 0);
    const rects = wide.length ? wide : all;
    return rects.length ? { start: rects[0], end: rects[rects.length - 1] } : null;
}

function caretAt(x: number, y: number): { node: Node; offset: number } | null {
    const doc = document as any;
    if (doc.caretPositionFromPoint) {
        const p = doc.caretPositionFromPoint(x, y);
        return p && { node: p.offsetNode, offset: p.offset };
    }
    const r: Range | null = doc.caretRangeFromPoint(x, y);
    return r && { node: r.startContainer, offset: r.startOffset };
}

// True while the last press on the page was a finger: its selection has the system's own handles, so no dots.
export function useFingerPress() {
    const finger = React.useRef(false);
    React.useEffect(() => {
        const onDown = (e: PointerEvent) => {
            if (e.target instanceof Element && e.target.closest(".selection_menu__dot")) return;
            finger.current = e.pointerType === "touch";
        };
        document.addEventListener("pointerdown", onDown, true);
        return () => document.removeEventListener("pointerdown", onDown, true);
    }, []);
    return finger;
}

// The mouse handles of a selection, one at each end. Dragging one moves its end (past the other one too), a click
// without a drag calls `onOpen`. They are drawn inside `root`, in the chat's own layer.
export function SelectionDots(props: { root: HTMLElement; onOpen: (x: number, y: number) => void }) {
    const startRef = React.useRef<HTMLButtonElement>(null);
    const endRef = React.useRef<HTMLButtonElement>(null);
    const drag = React.useRef<Drag | null>(null);
    const dragged = React.useRef(false);   // the last press became a drag: its click opens nothing
    const frame = React.useRef<number | null>(null);
    const [dragging, setDragging] = React.useState(false);

    // Puts each dot on its end. An end scrolled out of the list has no dot until it is back.
    const place = () => {
        const selection = document.getSelection();
        if (!selection || selection.rangeCount === 0) return;
        const range = selection.getRangeAt(0);
        const rects = endRects(range);
        if (!rects) return;
        for (const which of ["start", "end"] as End[]) {
            const el = which === "start" ? startRef.current : endRef.current;
            if (!el) continue;
            const rect = rects[which];
            const node = which === "start" ? range.startContainer : range.endContainer;
            const view = seen(elementOf(node)?.closest(".virtual_list__scroller") ?? props.root, props.root);
            const middle = rect.top + rect.height / 2;
            el.style.visibility = middle < view.top || middle > view.bottom ? "hidden" : "";
            el.style.left = `${(which === "start" ? rect.left : rect.right) - el.offsetWidth / 2}px`;
            el.style.top = `${which === "start" ? rect.top - DOT_GAP_PX - el.offsetHeight : rect.bottom + DOT_GAP_PX}px`;
        }
    };
    React.useLayoutEffect(place);
    // Messages arriving or loading can move the text without any scroll.
    React.useEffect(() => {
        const observer = new MutationObserver(place);
        observer.observe(props.root, { childList: true, subtree: true, characterData: true });
        return () => observer.disconnect();
    }, [props.root]);

    // Moves the dragged end to the text under the pointer; over anything but a message it stays.
    const extend = () => {
        const d = drag.current, selection = document.getSelection();
        if (!d || !selection) return;
        let x = d.x - d.grabX, y = d.y - d.grabY;
        if (d.scroller) {
            const view = seen(d.scroller, props.root);
            x = Math.max(view.left + 1, Math.min(x, view.right - 1));
            y = Math.max(view.top + 1, Math.min(y, view.bottom - 1));
        }
        const hit = caretAt(x, y);
        if (!hit || !props.root.contains(hit.node) || !elementOf(hit.node)?.closest(".virtual_list__row")) return;
        if (hit.node === d.node && hit.offset === d.offset) return;   // never collapsed: the dots would go
        const { anchorNode, anchorOffset, focusNode, focusOffset } = selection;
        selection.setBaseAndExtent(d.node, d.offset, hit.node, hit.offset);
        // Sender and time lines are not selectable: a move that leaves no text is undone, the dots would go.
        if (!selection.toString().trim()) selection.setBaseAndExtent(anchorNode!, anchorOffset, focusNode!, focusOffset);
    };

    const edgeSpeed = () => {
        const d = drag.current;
        if (!d?.scroller) return 0;
        const view = seen(d.scroller, props.root);
        return d.y < view.top + EDGE_PX ? -EDGE_SPEED : d.y > view.bottom - EDGE_PX ? EDGE_SPEED : 0;
    };
    // Scrolls frame by frame while the pointer rests at an edge.
    const edgeScroll = () => {
        if (frame.current !== null || !edgeSpeed()) return;
        let last: number | null = null;
        const step = (now: number) => {
            const speed = edgeSpeed();
            if (!speed) { frame.current = null; return; }
            if (last !== null) {
                drag.current!.scroller!.scrollTop += speed * (now - last);
                extend();
            }
            last = now;
            frame.current = requestAnimationFrame(step);
        };
        frame.current = requestAnimationFrame(step);
    };
    const stop = () => {
        drag.current = null;
        if (frame.current !== null) cancelAnimationFrame(frame.current);
        frame.current = null;
        setDragging(false);
    };
    React.useEffect(() => stop, []);

    useInputEvent("drag", (e) => {
        if (e.button !== 0) return;
        const { x, y } = e.position;
        if (e.phase === "start") {
            const which: End | null = startRef.current?.contains(e.startTarget) ? "start"
                : endRef.current?.contains(e.startTarget) ? "end" : null;
            const selection = document.getSelection();
            if (!which || !selection || selection.rangeCount === 0) return;
            const range = selection.getRangeAt(0);
            const rect = endRects(range)?.[which];
            if (!rect) return;
            const moving = which === "start" ? range.startContainer : range.endContainer;
            dragged.current = false;
            drag.current = {
                x, y, downX: x, downY: y, moved: false,
                grabX: x - (which === "start" ? rect.left : rect.right),
                grabY: y - (rect.top + rect.height / 2),
                node: which === "start" ? range.endContainer : range.startContainer,
                offset: which === "start" ? range.endOffset : range.startOffset,
                scroller: elementOf(moving)?.closest<HTMLElement>(".virtual_list__scroller") ?? null,
            };
            return;
        }
        const d = drag.current;
        if (!d) return;
        if (e.phase !== "change") { stop(); return; }
        d.x = x;
        d.y = y;
        if (!d.moved) {
            if (Math.hypot(x - d.downX, y - d.downY) < DRAG_MIN_PX) return;
            d.moved = dragged.current = true;
            setDragging(true);
        }
        extend();
        edgeScroll();
    }, [props.root]);

    const dot = (which: End) => (
        <button type="button" ref={which === "start" ? startRef : endRef}
                className={dragging ? "selection_menu__dot selection_menu__dot--dragging" : "selection_menu__dot"}
                data-testid={which === "start" ? "selection-dot-start" : "selection-dot"}
                aria-label={t("agent_selection_copy") + " / " + t("agent_selection_quote")}
                onMouseDown={e => { e.preventDefault(); dragged.current = false; }}
                onClick={e => {
                    if (e.detail !== 0 && dragged.current) return;
                    const r = e.currentTarget.getBoundingClientRect();
                    props.onOpen(r.left, r.bottom);
                }} />
    );
    return createPortal(<>{dot("start")}{dot("end")}</>, props.root);
}
