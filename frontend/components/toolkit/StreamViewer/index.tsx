import React, { useCallback, useEffect, useRef, useState } from "react";
import { observer } from "mobx-react-lite";
import { forwardHeldInput } from "./held_input";
import { createRealTouch, LONG_PRESS_MS, LONG_PRESS_SLOP_PX, probeTouch, TouchSession } from "./real_touch";
import { useWhepVideo } from "./useWhepVideo";
import "./s.stream_viewer.css";

// Live view of an app running in an X server (browser, Android emulator, ...): the WHEP video,
// its scaling (desktop: 1:1 with pinch zoom; mobile: fit), stream keepalive and mouse/touch/key
// forwarding to the session in stream pixels / X keysyms. The owner adds its own toolbar around
// it and floating controls inside it (`controls`).

const DESKTOP_WIDTH = 1280;
const DESKTOP_HEIGHT = 720;

const STREAM_KEEPALIVE_MS = 20_000;

// What the viewer needs from a streamed session (BrowserSession, AndroidSession).
export interface StreamSession extends TouchSession {
    prolong_stream(): Promise<unknown>;
    scroll(dy: number): Promise<unknown>;
    key(keysym: number, pressed: boolean): Promise<unknown>;
}

// Handed to the owner's floating controls.
export interface StreamViewerApi {
    pinchEnabled: boolean;
    togglePinch: () => void;
    // Before a change that restarts the stream (resize, quality): back to 1:1 and the preloader.
    resetZoom: () => void;
    showLoading: () => void;
}

export const StreamViewer = observer(function StreamViewer(props: {
    active: boolean;
    // Identity of the stream; a change reconnects and resets input handlers.
    streamKey: string;
    whepUrl: string | null;
    session: StreamSession | null;
    viewMode: "desktop" | "mobile";
    // Pointer cursor over the stream (desktop mode).
    cursor?: string;
    controls?: (api: StreamViewerApi) => React.ReactNode;
    // A long touch (client coordinates): a tap is sent to the session first, the rest of the touch is not forwarded; called after the tap.
    onLongPress?: (x: number, y: number) => void;
    // A short tap of a finger (stream pixels), sent as a real touch or as a click; called before the page gets its end.
    onShortTap?: (x: number, y: number) => void;
}) {
    const { active, streamKey, whepUrl, session, viewMode, cursor = "default", controls } = props;
    const longPressRef = useRef(props.onLongPress);
    longPressRef.current = props.onLongPress;
    const shortTapRef = useRef(props.onShortTap);
    shortTapRef.current = props.onShortTap;
    const videoRef = useRef<HTMLVideoElement>(null);
    const scrollWrapperRef = useRef<HTMLDivElement>(null);
    const zoomWrapperRef = useRef<HTMLDivElement>(null);
    const overlayRef = useRef<HTMLDivElement>(null);
    // Input handlers are bound once per stream; they read the latest session (it may arrive later).
    const sessionRef = useRef(session);
    sessionRef.current = session;
    const [userZoom, setUserZoom] = useState(1);
    const [pinchEnabled, setPinchEnabled] = useState(true);
    const [videoLoading, setVideoLoading] = useState(true);

    useEffect(() => {
        if (active) setVideoLoading(true);
    }, [active, streamKey, whepUrl]);

    useEffect(() => {
        const video = videoRef.current;
        if (!video) return;
        const onPlaying = () => setVideoLoading(false);
        video.addEventListener("playing", onPlaying);
        return () => video.removeEventListener("playing", onPlaying);
    }, []);
    const userZoomRef = useRef(1);
    const pinchEnabledRef = useRef(true);
    const pinchRef = useRef({ active: false, startDist: 0, startZoom: 1 });
    const lastSingleTouchRef = useRef<{ x: number; y: number } | null>(null);
    const tapStartRef = useRef<{ x: number; y: number } | null>(null);

    const applyDesktopScale = useCallback(() => {
        const video = videoRef.current;
        const wrapper = zoomWrapperRef.current;
        const scroller = scrollWrapperRef.current;
        if (!video || !scroller) return;
        const contentWidth = video.videoWidth || DESKTOP_WIDTH;
        const contentHeight = video.videoHeight || DESKTOP_HEIGHT;
        const w = scroller.clientWidth;
        const h = scroller.clientHeight;
        const baseScale = Math.min(1, w / contentWidth, h / contentHeight);
        const totalZoom = baseScale * userZoomRef.current;
        video.style.objectFit = "";
        video.style.width = `${contentWidth}px`;
        video.style.height = `${contentHeight}px`;
        video.style.zoom = String(totalZoom);
        video.style.transform = "";
        video.style.transformOrigin = "";
        if (wrapper) {
            wrapper.style.width = `${Math.round(contentWidth * totalZoom)}px`;
            wrapper.style.height = `${Math.round(contentHeight * totalZoom)}px`;
        }
    }, []);

    // Mobile: stretch the wrapper to fill the scroller, then let CSS object-fit contain
    // the stream inside it. This avoids zoom/scale math and handles any stream dimensions.
    const applyMobileScale = useCallback(() => {
        const video = videoRef.current;
        const wrapper = zoomWrapperRef.current;
        const scroller = scrollWrapperRef.current;
        if (!video || !scroller) return;
        video.style.zoom = "";
        video.style.transform = "";
        video.style.transformOrigin = "";
        video.style.width = "100%";
        video.style.height = "100%";
        video.style.objectFit = "contain";
        if (wrapper) {
            wrapper.style.width = `${scroller.clientWidth}px`;
            wrapper.style.height = `${scroller.clientHeight}px`;
        }
    }, []);

    useEffect(() => {
        const video = videoRef.current;
        const scroller = scrollWrapperRef.current;
        if (!video || !scroller || !active) return;

        const applyScale = viewMode === "desktop" ? applyDesktopScale : applyMobileScale;
        applyScale();
        const ro = new ResizeObserver(applyScale);
        ro.observe(scroller);
        return () => ro.disconnect();
    }, [viewMode, active, applyDesktopScale, applyMobileScale]);

    useEffect(() => {
        if (active && viewMode === "desktop") {
            applyDesktopScale();
        }
    }, [userZoom, active, viewMode, applyDesktopScale]);

    // Re-apply scale when video stream reconnects with new dimensions (after resize)
    useEffect(() => {
        const video = videoRef.current;
        if (!video) return;
        const onMeta = () => {
            if (viewMode === "desktop") applyDesktopScale();
            else applyMobileScale();
        };
        video.addEventListener("loadedmetadata", onMeta);
        return () => video.removeEventListener("loadedmetadata", onMeta);
    }, [viewMode, applyDesktopScale, applyMobileScale]);

    useEffect(() => {
        if (!active || viewMode !== "desktop") {
            userZoomRef.current = 1;
            setUserZoom(1);
            setPinchEnabled(true);
            pinchEnabledRef.current = true;
        }
    }, [active, viewMode]);

    useWhepVideo(videoRef, active ? whepUrl : null, streamKey, () => setVideoLoading(true));

    // Stream keepalive: the agent stops an unwatched stream after BROWSER_STREAM_TIMEOUT (60s).
    useEffect(() => {
        if (!active || !session) return;
        const prolong = () => { session.prolong_stream().catch(() => {}); };
        prolong();
        const timer = setInterval(prolong, STREAM_KEEPALIVE_MS);
        return () => clearInterval(timer);
    }, [active, session]);

    useEffect(() => { probeTouch(session); }, [session]);

    // Touch and pinch-zoom handler (desktop mode)
    useEffect(() => {
        const el = overlayRef.current;
        if (!el || !active || viewMode !== "desktop") return;


        const getTouchDist = (touches: TouchList) => {
            const dx = touches[0].clientX - touches[1].clientX;
            const dy = touches[0].clientY - touches[1].clientY;
            return Math.sqrt(dx * dx + dy * dy);
        };

        const getVideoPoint = (clientX: number, clientY: number) => {
            const video = videoRef.current;
            if (!video) return null;
            const rect = video.getBoundingClientRect();
            const zoom = parseFloat(video.style.zoom) || 1;
            return {
                x: Math.round((clientX - rect.left) / zoom),
                y: Math.round((clientY - rect.top) / zoom),
            };
        };

        let pressTimer: ReturnType<typeof setTimeout> | null = null;
        let pressed = false;   // the long press fired: the rest of this touch is not forwarded
        const clearPress = () => { if (pressTimer !== null) { clearTimeout(pressTimer); pressTimer = null; } };

        const realTouch = createRealTouch({
            getSession: () => sessionRef.current,
            getLongPress: () => longPressRef.current,
            toPoint: (x, y) => {
                const pt = getVideoPoint(x, y);
                const video = videoRef.current;
                const vw = video?.videoWidth || DESKTOP_WIDTH;
                const vh = video?.videoHeight || DESKTOP_HEIGHT;
                return pt && pt.x >= 0 && pt.y >= 0 && pt.x <= vw && pt.y <= vh ? pt : null;
            },
            isPanning: () => pinchEnabledRef.current && userZoomRef.current > 1,
            onShortTap: (pt) => shortTapRef.current?.(pt.x, pt.y),
        });

        const onStart = (e: TouchEvent) => {
            clearPress();
            pressed = false;
            if (!realTouch.start(e) && e.touches.length === 1 && longPressRef.current) {
                const x = e.touches[0].clientX, y = e.touches[0].clientY;
                pressTimer = setTimeout(() => {
                    pressTimer = null;
                    pressed = true;
                    // Tap first (same path and mapping as a normal tap) so an unfocused input gets focus; the menu opens after it. Skipped while text is selected (a tap would collapse it).
                    const pt = getVideoPoint(x, y);
                    const video = videoRef.current;
                    const vw = video?.videoWidth || DESKTOP_WIDTH;
                    const vh = video?.videoHeight || DESKTOP_HEIGHT;
                    const s = sessionRef.current;
                    const tap = pt && s && !s.has_selection && pt.x >= 0 && pt.y >= 0 && pt.x <= vw && pt.y <= vh
                        ? s.mouse_move(pt.x, pt.y).then(() => s.mouse_button(0, true)).then(() => s.mouse_button(0, false))
                        : Promise.resolve();
                    void tap.catch(() => {}).then(() => longPressRef.current?.(x, y));
                }, LONG_PRESS_MS);
            }
            if (e.touches.length === 2 && pinchEnabledRef.current) {
                pinchRef.current = { active: true, startDist: getTouchDist(e.touches), startZoom: userZoomRef.current };
                lastSingleTouchRef.current = null;
                tapStartRef.current = null;
            } else if (e.touches.length === 1) {
                lastSingleTouchRef.current = { x: e.touches[0].clientX, y: e.touches[0].clientY };
                tapStartRef.current = { x: e.touches[0].clientX, y: e.touches[0].clientY };
                pinchRef.current.active = false;
            }
        };

        const onMove = (e: TouchEvent) => {
            if (realTouch.move(e)) { e.preventDefault(); return; }
            if (pressed) { e.preventDefault(); return; }
            if (pressTimer !== null) {
                const start = tapStartRef.current, touch = e.touches[0];
                if (e.touches.length !== 1 || !start || !touch
                    || Math.abs(touch.clientX - start.x) > LONG_PRESS_SLOP_PX
                    || Math.abs(touch.clientY - start.y) > LONG_PRESS_SLOP_PX) clearPress();
            }
            if (pinchRef.current.active && e.touches.length === 2) {
                e.preventDefault();
                const dist = getTouchDist(e.touches);
                const newZoom = Math.max(1, Math.min(5, pinchRef.current.startZoom * dist / pinchRef.current.startDist));
                userZoomRef.current = newZoom;
                setUserZoom(newZoom);
            } else if (e.touches.length === 1 && lastSingleTouchRef.current) {
                e.preventDefault();
                const ddx = lastSingleTouchRef.current.x - e.touches[0].clientX;
                const ddy = lastSingleTouchRef.current.y - e.touches[0].clientY;
                if (pinchEnabledRef.current && userZoomRef.current > 1) {
                    const scroller = scrollWrapperRef.current;
                    if (scroller) {
                        scroller.scrollLeft += ddx;
                        scroller.scrollTop += ddy;
                    }
                } else {
                    void sessionRef.current?.scroll(ddy);
                }
                lastSingleTouchRef.current = { x: e.touches[0].clientX, y: e.touches[0].clientY };
            }
        };

        const onEnd = (e: TouchEvent) => {
            clearPress();
            if (e.touches.length < 2) pinchRef.current.active = false;
            if (realTouch.end(e)) {
                if (e.touches.length === 0) { lastSingleTouchRef.current = null; tapStartRef.current = null; }
                e.preventDefault();
                return;
            }
            if (pressed) {
                if (e.touches.length === 0) { pressed = false; lastSingleTouchRef.current = null; tapStartRef.current = null; }
                e.preventDefault();
                return;
            }
            if (e.touches.length === 0) {
                const start = tapStartRef.current;
                const touch = e.changedTouches[0];
                if (start && touch) {
                    const dx = Math.abs(touch.clientX - start.x);
                    const dy = Math.abs(touch.clientY - start.y);
                    if (dx < 8 && dy < 8) {
                        e.preventDefault();
                        const pt = getVideoPoint(touch.clientX, touch.clientY);
                        const video = videoRef.current;
                        const vw = video?.videoWidth || DESKTOP_WIDTH;
                        const vh = video?.videoHeight || DESKTOP_HEIGHT;
                        if (pt && pt.x >= 0 && pt.y >= 0 && pt.x <= vw && pt.y <= vh) {
                            shortTapRef.current?.(pt.x, pt.y);
                            void sessionRef.current?.mouse_move(pt.x, pt.y);
                            void sessionRef.current?.mouse_button(0, true);
                            void sessionRef.current?.mouse_button(0, false);
                        }
                    }
                }
                lastSingleTouchRef.current = null;
                tapStartRef.current = null;
            }
        };

        el.addEventListener("touchstart", onStart, { passive: true });
        el.addEventListener("touchmove", onMove, { passive: false });
        el.addEventListener("touchend", onEnd, { passive: false });
        el.addEventListener("touchcancel", realTouch.cancel);
        return () => {
            realTouch.dispose();
            el.removeEventListener("touchcancel", realTouch.cancel);
            clearPress();
            el.removeEventListener("touchstart", onStart);
            el.removeEventListener("touchmove", onMove);
            el.removeEventListener("touchend", onEnd);
        };
    }, [active, viewMode, streamKey]);

    // Mobile mode: touch tap/drag + mouse click/move/scroll (desktop browser emulation)
    useEffect(() => {
        const el = overlayRef.current;
        if (!el || !active || viewMode !== "mobile") return;

        let lastTouch: { x: number; y: number } | null = null;
        let moved = false;
        let pressTimer: ReturnType<typeof setTimeout> | null = null;
        let pressed = false;   // the long press fired: the rest of this touch is not forwarded
        const clearPress = () => { if (pressTimer !== null) { clearTimeout(pressTimer); pressTimer = null; } };

        // Map a client coordinate to stream coordinates, accounting for
        // object-fit: contain letterboxing/pillarboxing inside the video element.
        const getVideoPoint = (clientX: number, clientY: number) => {
            const video = videoRef.current;
            if (!video) return null;
            const streamW = video.videoWidth;
            const streamH = video.videoHeight;
            if (!streamW || !streamH) return null;
            const rect = video.getBoundingClientRect();
            const elemW = rect.width;
            const elemH = rect.height;
            if (!elemW || !elemH) return null;
            const streamAR = streamW / streamH;
            const elemAR = elemW / elemH;
            let vx: number, vy: number, vw: number, vh: number;
            if (elemAR > streamAR) {
                // pillarbox: bars on left and right
                vh = elemH;
                vw = elemH * streamAR;
                vx = rect.left + (elemW - vw) / 2;
                vy = rect.top;
            } else {
                // letterbox: bars on top and bottom
                vw = elemW;
                vh = elemW / streamAR;
                vx = rect.left;
                vy = rect.top + (elemH - vh) / 2;
            }
            return {
                x: Math.round((clientX - vx) / vw * streamW),
                y: Math.round((clientY - vy) / vh * streamH),
            };
        };

        // ── touch (real mobile device) ────────────────────────────────────────
        const realTouch = createRealTouch({
            getSession: () => sessionRef.current,
            getLongPress: () => longPressRef.current,
            toPoint: getVideoPoint,
            onTap: () => el.focus(),   // hardware keys go to the overlay
            onShortTap: (pt) => shortTapRef.current?.(pt.x, pt.y),
        });
        const onTouchStart = (e: TouchEvent) => {
            clearPress();
            pressed = false;
            if (realTouch.start(e)) return;
            if (e.touches.length !== 1) return;
            lastTouch = { x: e.touches[0].clientX, y: e.touches[0].clientY };
            moved = false;
            if (longPressRef.current) {
                const x = lastTouch.x, y = lastTouch.y;
                pressTimer = setTimeout(() => {
                    pressTimer = null;
                    pressed = true;
                    // Tap first (same path and mapping as a normal tap) so an unfocused input gets focus; the menu opens after it. Skipped while text is selected (a tap would collapse it).
                    const pt = getVideoPoint(x, y);
                    const s = sessionRef.current;
                    const tap = pt && s && !s.has_selection
                        ? s.mouse_move(pt.x, pt.y).then(() => s.mouse_button(0, true)).then(() => s.mouse_button(0, false))
                        : Promise.resolve();
                    void tap.catch(() => {}).then(() => longPressRef.current?.(x, y));
                }, LONG_PRESS_MS);
            }
        };
        const onTouchMove = (e: TouchEvent) => {
            if (realTouch.move(e)) { e.preventDefault(); return; }
            if (pressed) { e.preventDefault(); return; }
            if (e.touches.length !== 1 || !lastTouch) { clearPress(); return; }
            const dx = lastTouch.x - e.touches[0].clientX;
            const dy = lastTouch.y - e.touches[0].clientY;
            if (!moved && (Math.abs(dx) > 4 || Math.abs(dy) > 4)) moved = true;
            if (moved) {
                clearPress();
                e.preventDefault();
                void sessionRef.current?.scroll(dy);
            }
            lastTouch = { x: e.touches[0].clientX, y: e.touches[0].clientY };
        };
        const onTouchEnd = (e: TouchEvent) => {
            clearPress();
            // No mouse events made up by the browser from this touch: the mouse handlers would send a second click, which the page takes for a double click.
            e.preventDefault();
            if (realTouch.end(e)) return;
            if (pressed) {
                pressed = false; lastTouch = null; moved = false;
                return;
            }
            const t = e.changedTouches[0];
            if (!moved && t) {
                const pt = getVideoPoint(t.clientX, t.clientY);
                if (pt) {
                    el.focus();   // hardware keys go to the overlay
                    shortTapRef.current?.(pt.x, pt.y);
                    void sessionRef.current?.mouse_move(pt.x, pt.y);
                    void sessionRef.current?.mouse_button(0, true);
                    void sessionRef.current?.mouse_button(0, false);
                }
            }
            lastTouch = null;
            moved = false;
        };

        // ── mouse (desktop browser using mobile emulation) ────────────────────
        const MOVE_INTERVAL = 100;
        let lastMoveAt = 0;
        let pendingMoveTimer: ReturnType<typeof setTimeout> | null = null;
        const sendMove = (pt: { x: number; y: number }) => {
            lastMoveAt = Date.now();
            void sessionRef.current?.mouse_move(pt.x, pt.y);
        };
        const onMouseMove = (e: MouseEvent) => {
            const pt = getVideoPoint(e.clientX, e.clientY);
            if (!pt) return;
            const elapsed = Date.now() - lastMoveAt;
            if (elapsed >= MOVE_INTERVAL) {
                if (pendingMoveTimer !== null) { clearTimeout(pendingMoveTimer); pendingMoveTimer = null; }
                sendMove(pt);
            } else {
                const captured = pt;
                if (pendingMoveTimer !== null) clearTimeout(pendingMoveTimer);
                pendingMoveTimer = setTimeout(() => { pendingMoveTimer = null; sendMove(captured); }, MOVE_INTERVAL - elapsed);
            }
        };
        const onWheel = (e: WheelEvent) => {
            e.preventDefault();
            void sessionRef.current?.scroll(e.deltaY);
        };

        const stopHeldInput = forwardHeldInput(el, () => sessionRef.current);
        el.addEventListener("touchstart", onTouchStart, { passive: true });
        el.addEventListener("touchmove", onTouchMove, { passive: false });
        el.addEventListener("touchend", onTouchEnd, { passive: false });
        el.addEventListener("touchcancel", realTouch.cancel);
        el.addEventListener("mousemove", onMouseMove);
        el.addEventListener("wheel", onWheel, { passive: false });
        return () => {
            if (pendingMoveTimer !== null) { clearTimeout(pendingMoveTimer); pendingMoveTimer = null; }
            clearPress();
            stopHeldInput();
            realTouch.dispose();
            el.removeEventListener("touchcancel", realTouch.cancel);
            el.removeEventListener("touchstart", onTouchStart);
            el.removeEventListener("touchmove", onTouchMove);
            el.removeEventListener("touchend", onTouchEnd);
            el.removeEventListener("mousemove", onMouseMove);
            el.removeEventListener("wheel", onWheel);
        };
    }, [active, viewMode, streamKey]);

    // Mouse and keyboard input
    useEffect(() => {
        const el = overlayRef.current;
        if (!el || !active || viewMode !== "desktop") return;

        const getVideoPoint = (clientX: number, clientY: number) => {
            const video = videoRef.current;
            if (!video) return null;
            const rect = video.getBoundingClientRect();
            const zoom = parseFloat(video.style.zoom) || 1;
            return {
                x: Math.round((clientX - rect.left) / zoom),
                y: Math.round((clientY - rect.top) / zoom),
            };
        };

        const MOVE_INTERVAL = 100;
        let lastMoveAt = 0;
        let pendingMoveTimer: ReturnType<typeof setTimeout> | null = null;
        const sendMove = (pt: { x: number; y: number }) => {
            lastMoveAt = Date.now();
            void sessionRef.current?.mouse_move(pt.x, pt.y);
        };
        const onMouseMove = (e: MouseEvent) => {
            const pt = getVideoPoint(e.clientX, e.clientY);
            if (!pt) return;
            const elapsed = Date.now() - lastMoveAt;
            if (elapsed >= MOVE_INTERVAL) {
                if (pendingMoveTimer !== null) { clearTimeout(pendingMoveTimer); pendingMoveTimer = null; }
                sendMove(pt);
            } else {
                const captured = pt;
                if (pendingMoveTimer !== null) clearTimeout(pendingMoveTimer);
                pendingMoveTimer = setTimeout(() => { pendingMoveTimer = null; sendMove(captured); }, MOVE_INTERVAL - elapsed);
            }
        };
        const onWheel = (e: WheelEvent) => {
            e.preventDefault();
            void sessionRef.current?.scroll(e.deltaY);
        };
        const onMouseLeave = () => { el.style.cursor = ""; };

        const stopHeldInput = forwardHeldInput(el, () => sessionRef.current);
        el.addEventListener("mousemove", onMouseMove);
        el.addEventListener("wheel", onWheel, { passive: false });
        el.addEventListener("mouseleave", onMouseLeave);

        return () => {
            if (pendingMoveTimer !== null) { clearTimeout(pendingMoveTimer); pendingMoveTimer = null; }
            stopHeldInput();
            el.removeEventListener("mousemove", onMouseMove);
            el.removeEventListener("wheel", onWheel);
            el.removeEventListener("mouseleave", onMouseLeave);
        };
    }, [active, viewMode, streamKey]);

    const api: StreamViewerApi = {
        pinchEnabled,
        togglePinch: () => setPinchEnabled(v => { pinchEnabledRef.current = !v; return !v; }),
        resetZoom: () => { userZoomRef.current = 1; setUserZoom(1); },
        showLoading: () => setVideoLoading(true),
    };

    return (
        <div className={"stream_viewer" + (viewMode === "mobile" ? " stream_viewer--mobile" : "")}>
            <div
                ref={scrollWrapperRef}
                className={"stream_viewer__scroller" + (viewMode === "mobile" ? " stream_viewer__scroller--mobile" : "")}
            >
                <div ref={zoomWrapperRef}>
                    <video
                        ref={videoRef}
                        className="stream_viewer__frame"
                        autoPlay
                        playsInline
                        muted
                    />
                </div>
            </div>
            {videoLoading && (
                <div className="stream_viewer__preloader">
                    <div className="stream_viewer__spinner" />
                </div>
            )}
            <div
                ref={overlayRef}
                className="stream_viewer__pinch_overlay"
                tabIndex={0}
                style={{
                    outline: "none",
                    cursor: viewMode === "desktop" ? cursor : "default",
                }}
            />
            {controls?.(api)}
        </div>
    );
});
