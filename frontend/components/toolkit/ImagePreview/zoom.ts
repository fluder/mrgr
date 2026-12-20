import React, { useEffect, useRef } from "react";
import { initComponentStore } from "@/utils/mobx";

const MIN_SCALE = 1;
const MAX_SCALE = 32;
const WHEEL_STEP = 0.0015;
const DOUBLE_TAP_MS = 300;
const DOUBLE_TAP_PX = 30;

/** Zoom and pan state of one image: scale relative to the fit-to-view size, pan offset (px) of the image centre from the surface centre. */
export class ImageZoomState {
    scale: number = 1;
    tx: number = 0;
    ty: number = 0;
    /** Natural-size zoom (100%) relative to the fit size; set by the view once the image is laid out. */
    actualScale: number = 1;

    constructor() {
        initComponentStore(this);
    }

    get zoomed(): boolean {
        return this.scale !== 1 || this.tx !== 0 || this.ty !== 0;
    }

    resetZoom() {
        this.scale = 1;
        this.tx = 0;
        this.ty = 0;
    }

    /** Fit when already at 100%, otherwise 100% around the surface centre. */
    toggleActual() {
        if (Math.abs(this.scale - this.actualScale) < 0.01) this.resetZoom();
        else this.zoomAt(0, 0, this.actualScale);
    }

    /** Sets the zoom keeping the point (cx, cy), given relative to the surface centre, fixed on screen. */
    zoomAt(cx: number, cy: number, scale: number) {
        const s = Math.min(Math.max(scale, MIN_SCALE), Math.max(MAX_SCALE, this.actualScale * 4));
        const k = s / this.scale;
        this.tx = cx - (cx - this.tx) * k;
        this.ty = cy - (cy - this.ty) * k;
        this.scale = s;
        if (s <= MIN_SCALE) { this.tx = 0; this.ty = 0; }
    }

    panBy(dx: number, dy: number) {
        this.tx += dx;
        this.ty += dy;
    }
}

/**
 * Wheel zoom, mouse drag / touch pan, two-finger pinch and double click / double tap reset for an image
 * inside `surfaceRef`. Spread `handlers` on the surface element, apply `transform` to the image.
 * `active` is false while there is no image to zoom; targets inside `ignore` do not start a gesture.
 * `pinched` is true when the current gesture involved two pointers (callers must not treat it as a swipe).
 */
export function useImageZoom(zoom: ImageZoomState, opts: {
    surfaceRef: React.RefObject<HTMLElement>;
    imgRef: React.RefObject<HTMLImageElement>;
    active: boolean;
    ignore?: string;
}) {
    const { surfaceRef, imgRef, active, ignore } = opts;
    const pointers = useRef(new Map<number, { x: number; y: number }>());
    const pinchDist = useRef(0);
    const lastTap = useRef({ time: 0, x: 0, y: 0 });
    const moved = useRef(false);
    const pinched = useRef(false);

    // Native listener: React's onWheel is passive and cannot stop the page from scrolling/zooming.
    useEffect(() => {
        const el = surfaceRef.current;
        if (!el) return;
        const onWheel = (e: WheelEvent) => {
            e.preventDefault();
            const c = centerOffset(el, e.clientX, e.clientY);
            const unit = e.deltaMode === 1 ? 16 : 1;
            zoom.zoomAt(c.x, c.y, zoom.scale * Math.exp(-e.deltaY * unit * WHEEL_STEP * (e.ctrlKey ? 3 : 1)));
        };
        el.addEventListener("wheel", onWheel, { passive: false });
        return () => el.removeEventListener("wheel", onWheel);
    }, [zoom, surfaceRef, active]);

    // The section swiper listens to touch events through React's root listener, which also receives events
    // of portaled dialogs (their DOM ancestors carry no swipe guard). Touches that start on the zoom surface
    // belong to the image: stop them here, below the root, so no ancestor swiper sees them.
    useEffect(() => {
        const el = surfaceRef.current;
        if (!el || !active) return;
        const own = new Set<number>();
        const claim = (e: TouchEvent) => {
            if (e.type === "touchstart") {
                if (ignore && (e.target as HTMLElement).closest(ignore)) return;
                for (const t of Array.from(e.changedTouches)) own.add(t.identifier);
            }
            if (own.size === 0) return;
            e.stopPropagation();
            if (e.type === "touchend" || e.type === "touchcancel") {
                for (const t of Array.from(e.changedTouches)) own.delete(t.identifier);
            }
        };
        const types = ["touchstart", "touchmove", "touchend", "touchcancel"] as const;
        types.forEach(n => el.addEventListener(n, claim));
        return () => types.forEach(n => el.removeEventListener(n, claim));
    }, [surfaceRef, active, ignore]);

    const updateActualScale = () => {
        const img = imgRef.current;
        if (img && img.clientWidth > 0) zoom.actualScale = img.naturalWidth / img.clientWidth;
    };

    const onPointerDown = (e: React.PointerEvent<HTMLElement>) => {
        if (!active || (ignore && (e.target as HTMLElement).closest(ignore))) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
        if (pointers.current.size === 1) { moved.current = false; pinched.current = false; }
        if (pointers.current.size === 2) {
            pinchDist.current = pointerDistance(pointers.current);
            moved.current = true;
            pinched.current = true;
        }
    };

    const onPointerMove = (e: React.PointerEvent<HTMLElement>) => {
        const prev = pointers.current.get(e.pointerId);
        if (!prev) return;
        const next = { x: e.clientX, y: e.clientY };
        if (pointers.current.size === 1) {
            if (Math.abs(next.x - prev.x) + Math.abs(next.y - prev.y) > 0) moved.current = true;
            zoom.panBy(next.x - prev.x, next.y - prev.y);
            pointers.current.set(e.pointerId, next);
            return;
        }
        const before = midpoint(pointers.current);
        pointers.current.set(e.pointerId, next);
        if (pointers.current.size !== 2) return;
        const after = midpoint(pointers.current);
        const dist = pointerDistance(pointers.current);
        const c = centerOffset(e.currentTarget, after.x, after.y);
        zoom.panBy(after.x - before.x, after.y - before.y);
        if (pinchDist.current > 0) zoom.zoomAt(c.x, c.y, zoom.scale * dist / pinchDist.current);
        pinchDist.current = dist;
    };

    const onPointerUp = (e: React.PointerEvent<HTMLElement>) => {
        if (!pointers.current.delete(e.pointerId)) return;
        pinchDist.current = 0;
        if (e.pointerType !== "touch" || e.type !== "pointerup" || moved.current || pointers.current.size > 0) return;
        const tap = lastTap.current;
        if (e.timeStamp - tap.time < DOUBLE_TAP_MS && Math.abs(e.clientX - tap.x) + Math.abs(e.clientY - tap.y) < DOUBLE_TAP_PX) {
            zoom.resetZoom();
            lastTap.current = { time: 0, x: 0, y: 0 };
        } else {
            lastTap.current = { time: e.timeStamp, x: e.clientX, y: e.clientY };
        }
    };

    return {
        handlers: {
            onPointerDown,
            onPointerMove,
            onPointerUp,
            onPointerCancel: onPointerUp,
            onDoubleClick: () => zoom.resetZoom(),
        },
        transform: `translate(${zoom.tx}px, ${zoom.ty}px) scale(${zoom.scale})`,
        updateActualScale,
        pinched,
    };
}

function centerOffset(el: HTMLElement, x: number, y: number) {
    const r = el.getBoundingClientRect();
    return { x: x - (r.left + r.width / 2), y: y - (r.top + r.height / 2) };
}

function midpoint(m: Map<number, { x: number; y: number }>) {
    const [a, b] = [...m.values()];
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
}

function pointerDistance(m: Map<number, { x: number; y: number }>) {
    const [a, b] = [...m.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
}
