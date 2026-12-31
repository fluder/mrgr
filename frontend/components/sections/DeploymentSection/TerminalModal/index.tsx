import React, { useCallback, useEffect, useRef, useState } from "react";
import { observer } from "mobx-react-lite";
import { reaction } from "mobx";
import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { appStore } from "@/app_store";
import { VirtualKeyboard } from "@/components/toolkit/VirtualKeyboard";
import { useKeyboardOverlap } from "@/components/toolkit/VirtualKeyboard/overlay";
import { isTouchDevice } from "@/utils/device";
import { SWIPE_GUARD_CLASS } from "@/utils/swipe";
import type { TerminalSessionStore } from "@/app_store/agent/TerminalSession.generated";
import { createOutputHistory, decodeOutput, SCROLLBACK } from "./history";
import "@xterm/xterm/css/xterm.css";
import "./s.terminal_modal.css";
import { Icon } from "@/components/toolkit/Icon";

const IS_TOUCH = isTouchDevice();

// What xterm sends through onData by itself, answering a query in the output: cursor position,
// device attributes and status, mode, window size, focus, and OSC/DCS reports.
const TERMINAL_REPLY = /^\x1b(?:\[[?>]?[\d;]*(?:[Rcnt]|\$y)$|\[[IO]$|[\]P][\s\S]*\x1b\\$)/;

interface Props {
    sessionId: string;
    isNew: boolean;
    isOpen: boolean;
    label: string;
    onClose: () => void;
    // Attach to this session instead of looking `sessionId` up among deployment terminals.
    session?: TerminalSessionStore | null;
    // Hosted inside another dialog: no agent-context button; touch toolbar gets a close button.
    embedded?: boolean;
    // Receives the live xterm instance (null on unmount), e.g. to read its buffer.
    termRef?: React.MutableRefObject<Terminal | null>;
}

export const TerminalModal = observer(function TerminalModal({ sessionId, isNew, isOpen, label, onClose, session, embedded, termRef }: Props) {
    const xtermRef = useRef<HTMLDivElement>(null);
    const vkbSpacerRef = useRef<HTMLDivElement>(null);
    const contentRef = useRef<HTMLDivElement>(null);
    useKeyboardOverlap(contentRef);  // keeps the @ button above the on-screen keyboard
    const sendInputRef = useRef<((data: string) => void) | null>(null);
    const fitRef = useRef<(() => void) | null>(null);
    const [vkbVisible, setVkbVisible] = useState(false);

    const sendCtrlC = useCallback(() => {
        sendInputRef.current?.("\x03");
    }, []);

    const sendTab = useCallback(() => {
        sendInputRef.current?.("\t");
    }, []);

    const sendCtrlD = useCallback(() => {
        sendInputRef.current?.("\x04");
    }, []);

    const sendCtrlZ = useCallback(() => {
        sendInputRef.current?.("\x1a");
    }, []);

    const sendArrowUp = useCallback(() => {
        sendInputRef.current?.("\x1b[A");
    }, []);

    const sendArrowDown = useCallback(() => {
        sendInputRef.current?.("\x1b[B");
    }, []);

    const handleVkbKey = useCallback((key: string) => {
        const data = key === 'Enter' ? '\r' : key === 'Backspace' ? '\x7f' : key;
        sendInputRef.current?.(data);
    }, []);

    const handleVkbHeightChange = useCallback((height: number) => {
        if (vkbSpacerRef.current) {
            vkbSpacerRef.current.style.height = `${height}px`;
        }
        requestAnimationFrame(() => fitRef.current?.());
    }, []);

    useEffect(() => {
        if (!isOpen) setVkbVisible(false);
    }, [isOpen]);

    useEffect(() => {
        if (!vkbVisible) return;
        const handler = (e: PointerEvent) => {
            const vkbEl = document.querySelector(".vkb");
            if (vkbEl && vkbEl.contains(e.target as Node)) return;
            if (xtermRef.current && xtermRef.current.contains(e.target as Node)) return;
            // @ acts on the terminal: its tap keeps the keyboard, as over the editors.
            if ((e.target as Element).closest(".vkb_float_btn")) return;
            setVkbVisible(false);
        };
        document.addEventListener("pointerdown", handler, { capture: true });
        return () => document.removeEventListener("pointerdown", handler, { capture: true });
    }, [vkbVisible]);

    useEffect(() => {
        if (!isOpen || !xtermRef.current) return;

        let disposed = false;

        const term = new Terminal({
            theme: { background: "#0d0d0d" },
            fontFamily: '"JetBrains Mono", "Fira Code", Menlo, monospace',
            fontSize: appStore.settings.scaleFont(13),
            cursorBlink: true,
            scrollback: SCROLLBACK,
        });
        const fitAddon = new FitAddon();
        term.loadAddon(fitAddon);
        term.open(xtermRef.current);
        const cont = xtermRef.current;
        const sessionStore = session ?? appStore.agent.session.project?.deployment?.terminal_sessions[sessionId];
        const sendSize = () => sessionStore?.resize(String(term.cols), String(term.rows));
        // False until the first fit at a real width; nothing is sent or written before that.
        let sized = false;

        // output_chunks is a trimmed tail, so its length stops growing; output_seq counts every chunk
        // ever emitted, and the newest (seq - seen) entries are the ones not yet written.
        let seenSeq = 0;

        const history = createOutputHistory(
            term,
            before => sessionStore!.get_output_before(before),
            value => { replaying = value; },
        );

        const writeNew = () => {
            if (!sessionStore || !sized) return;
            const chunks = sessionStore.output_chunks;
            if (sessionStore.output_seq < seenSeq) { // counter reset (agent restarted)
                seenSeq = 0;
                history.clear();
            }
            const fresh = Math.min(sessionStore.output_seq - seenSeq, chunks.length);
            seenSeq = sessionStore.output_seq;
            const decoded: Uint8Array[] = [];
            for (let i = chunks.length - fresh; i < chunks.length; i++) {
                const encoded = chunks[i];
                if (!encoded) continue;
                try {
                    decoded.push(decodeOutput(encoded));
                } catch {
                    // ignore decode errors
                }
            }
            // output_end is the position right after the newest chunk.
            const end: number | undefined = sessionStore.output_end;
            let pos = end === undefined ? undefined : end - decoded.reduce((sum, b) => sum + b.length, 0);
            for (const bytes of decoded) {
                history.write(bytes, pos);
                if (pos !== undefined) pos += bytes.length;
            }
        };

        // A split that is not measured yet gives the terminal no width, and FitAddon then answers with
        // its minimum of 2 columns. A shell told that size redraws its prompt and erases earlier lines.
        const fit = () => {
            const cols = fitAddon.proposeDimensions()?.cols;
            if (!cont.clientWidth || !cols || cols <= 2) return;
            fitAddon.fit();
            if (sized) return; // later size changes are reported by onResize
            sized = true;
            sendSize();
            writeNew(); // replay what's buffered
            // write() is asynchronous and ordered: this runs after the replay, before later output.
            term.write("", () => { replaying = false; });
        };
        fitRef.current = fit;
        // A UI scale change resets the size (a pinch zoom is relative to it) and refits.
        const stopScaleReaction = reaction(() => appStore.settings.fontFactor, () => {
            term.options.fontSize = appStore.settings.scaleFont(13);
            fit();
        });
        if (termRef) termRef.current = term;
        // The terminal is only created while it is the visible one, so focus it right away
        // (touch devices focus on tap, to keep the native keyboard suppressed).
        if (!IS_TOUCH) term.focus();

        let nativeKbdObserver: MutationObserver | undefined;
        let touchCleanup: (() => void) | undefined;
        if (IS_TOUCH) {
            const suppressNativeKeyboard = () => {
                cont.querySelectorAll<HTMLTextAreaElement>('textarea').forEach(ta => {
                    ta.setAttribute('inputmode', 'none');
                });
            };
            suppressNativeKeyboard();
            nativeKbdObserver = new MutationObserver(suppressNativeKeyboard);
            nativeKbdObserver.observe(cont, { childList: true, subtree: true });

            let lastTouchY = 0;
            let touchMoved = false;
            let scrollAccum = 0;
            let pinchActive = false;
            let pinchStartDist = 0;
            let pinchStartFontSize = 13;

            // Inertia state
            const velSamples: Array<{ dy: number; t: number }> = [];
            let inertiaRafId: number | null = null;

            const cancelInertia = () => {
                if (inertiaRafId !== null) {
                    cancelAnimationFrame(inertiaRafId);
                    inertiaRafId = null;
                }
            };

            const getPinchDist = (touches: TouchList) => {
                const dx = touches[0].clientX - touches[1].clientX;
                const dy = touches[0].clientY - touches[1].clientY;
                return Math.sqrt(dx * dx + dy * dy);
            };

            const onTouchStart = (e: TouchEvent) => {
                cancelInertia();
                velSamples.length = 0;
                if (e.touches.length === 2) {
                    pinchActive = true;
                    pinchStartDist = getPinchDist(e.touches);
                    pinchStartFontSize = term.options.fontSize ?? 13;
                    touchMoved = true; // prevent tap-to-focus when pinching
                    return;
                }
                if (e.touches.length !== 1) return;
                pinchActive = false;
                suppressNativeKeyboard();
                lastTouchY = e.touches[0].clientY;
                touchMoved = false;
                scrollAccum = 0;
            };

            const onTouchMove = (e: TouchEvent) => {
                if (pinchActive && e.touches.length === 2) {
                    e.preventDefault();
                    const dist = getPinchDist(e.touches);
                    const newSize = Math.max(8, Math.min(32, Math.round(pinchStartFontSize * dist / pinchStartDist)));
                    if (newSize !== term.options.fontSize) {
                        term.options.fontSize = newSize;
                        fit();
                    }
                    return;
                }
                if (e.touches.length !== 1) return;
                const currentY = e.touches[0].clientY;
                const dy = lastTouchY - currentY;
                lastTouchY = currentY;
                if (Math.abs(dy) > 1) {
                    touchMoved = true;
                    const lineHeight = (term.options.fontSize || 13) * 1.5;
                    scrollAccum += dy / lineHeight;
                    const lines = Math.trunc(scrollAccum);
                    if (lines !== 0) {
                        term.scrollLines(lines);
                        scrollAccum -= lines;
                    }
                    if (dy < 0) void history.loadOlder();
                    velSamples.push({ dy, t: performance.now() });
                    if (velSamples.length > 8) velSamples.shift();
                    e.preventDefault();
                }
            };

            const onTouchEnd = (e: TouchEvent) => {
                if (e.touches.length < 2) pinchActive = false;
                if (e.touches.length !== 0) return;
                if (!touchMoved) {
                    term.focus();
                    setVkbVisible(true);
                    return;
                }
                // Compute velocity (px/ms) from samples within last 150ms
                const now = performance.now();
                const recent = velSamples.filter(s => now - s.t < 150);
                velSamples.length = 0;
                let vel = 0;
                if (recent.length >= 2) {
                    const span = recent[recent.length - 1].t - recent[0].t;
                    const totalDy = recent.reduce((sum, s) => sum + s.dy, 0);
                    if (span > 0) vel = totalDy / span;
                }
                if (Math.abs(vel) < 0.05) return;
                // Animate inertia: decay velocity by FRICTION per 60fps frame
                const FRICTION = 0.93;
                let lastFrameTime = performance.now();
                const animate = () => {
                    const t = performance.now();
                    const dt = t - lastFrameTime;
                    lastFrameTime = t;
                    vel *= Math.pow(FRICTION, dt / 16.667);
                    if (Math.abs(vel) < 0.005) {
                        inertiaRafId = null;
                        return;
                    }
                    const lineHeight = (term.options.fontSize || 13) * 1.5;
                    scrollAccum += (vel * dt) / lineHeight;
                    const lines = Math.trunc(scrollAccum);
                    if (lines !== 0) {
                        term.scrollLines(lines);
                        scrollAccum -= lines;
                    }
                    inertiaRafId = requestAnimationFrame(animate);
                };
                inertiaRafId = requestAnimationFrame(animate);
            };

            cont.addEventListener('touchstart', onTouchStart, { passive: true });
            cont.addEventListener('touchmove', onTouchMove, { capture: true, passive: false });
            cont.addEventListener('touchend', onTouchEnd, { passive: true });
            touchCleanup = () => {
                cont.removeEventListener('touchstart', onTouchStart);
                cont.removeEventListener('touchmove', onTouchMove, { capture: true });
                cont.removeEventListener('touchend', onTouchEnd);
                cancelInertia();
            };
        }

        const onWheel = (e: WheelEvent) => {
            if (e.deltaY < 0) void history.loadOlder();
        };
        cont.addEventListener("wheel", onWheel, { capture: true, passive: true });

        const ro = new ResizeObserver(() => {
            if (!disposed) fit();
        });
        ro.observe(cont);

        const sendInput = (data: string) => {
            sessionStore?.send_keys(data);
        };
        sendInputRef.current = sendInput;

        // True until the kept output is parsed: its queries were asked (and answered) long ago,
        // so a new answer would reach the shell as typed text.
        let replaying = true;
        const inputDispose = term.onData(data => {
            if (replaying && TERMINAL_REPLY.test(data)) return;
            sendInput(data);
        });

        const resizeDispose = term.onResize(() => {
            if (sized) sendSize();
        });
        fit();

        // Follow new output.
        const disposeChunkReaction = sessionStore
            ? reaction(() => sessionStore.output_seq, writeNew)
            : null;

        return () => {
            disposed = true;
            stopScaleReaction();
            ro.disconnect();
            nativeKbdObserver?.disconnect();
            touchCleanup?.();
            cont.removeEventListener("wheel", onWheel, { capture: true });
            history.dispose();
            inputDispose.dispose();
            resizeDispose.dispose();
            disposeChunkReaction?.();
            fitRef.current = null;
            sendInputRef.current = null;
            if (termRef?.current === term) termRef.current = null;
            term.dispose();
        };
    }, [isOpen, sessionId, isNew, session]);

    const isInContext = appStore.state.isContextRef({ type: "terminal", id: sessionId });
    const toggleTerminalContext = () => {
        appStore.state.toggleContextRef({ type: "terminal", id: sessionId, label: label || sessionId });
    };

    const contextFloatBtn = embedded ? null : (
        <button
            className={"vkb_float_btn terminal_modal__context_btn" + (isInContext ? " terminal_modal__context_btn--active" : "")}
            onClick={toggleTerminalContext}
            title={isInContext ? "Remove from agent context" : "Add to agent context"}
        >@</button>
    );

    if (IS_TOUCH) {
        return (
            <div className={"terminal_modal " + SWIPE_GUARD_CLASS + (isOpen ? " terminal_modal--open" : "")}>
                <div className="terminal_modal__toolbar">
                    <span className="terminal_modal__title">{label || sessionId}</span>
                    <button
                        className="terminal_modal__btn terminal_modal__btn--label"
                        title="Send Ctrl-C"
                        onClick={sendCtrlC}
                    >^C</button>
                    <button
                        className="terminal_modal__btn terminal_modal__btn--label"
                        title="Send Ctrl-D"
                        onClick={sendCtrlD}
                    >^D</button>
                    <button
                        className="terminal_modal__btn terminal_modal__btn--label"
                        title="Send Ctrl-Z"
                        onClick={sendCtrlZ}
                    >^Z</button>
                    <button
                        className="terminal_modal__btn terminal_modal__btn--label"
                        title="Send Tab"
                        onClick={sendTab}
                    ><Icon name="tab" line /></button>
                    <button
                        className="terminal_modal__btn terminal_modal__btn--label"
                        title="Arrow Up"
                        onClick={sendArrowUp}
                    ><Icon name="arrow-up" line /></button>
                    <button
                        className="terminal_modal__btn terminal_modal__btn--label"
                        title="Arrow Down"
                        onClick={sendArrowDown}
                    ><Icon name="arrow-down" line /></button>
                    {embedded && (
                        <button className="terminal_modal__btn terminal_modal__btn--label" title="Close" onClick={onClose}><Icon name="x" line /></button>
                    )}
                </div>
                <div ref={contentRef} className="terminal_modal__content">
                    <div ref={xtermRef} className="terminal_modal__xterm" />
                    <div ref={vkbSpacerRef} />
                    {contextFloatBtn}
                </div>
                <VirtualKeyboard
                    visible={vkbVisible}
                    disableAutoClose
                    onKey={handleVkbKey}
                    onHeightChange={handleVkbHeightChange}
                    onVisibilityChange={setVkbVisible}
                />
            </div>
        );
    }

    return (
        <div className={"terminal_modal " + SWIPE_GUARD_CLASS + (isOpen ? " terminal_modal--open" : "")}>
            <div className="terminal_modal__content">
                <div ref={xtermRef} className="terminal_modal__xterm" />
                {contextFloatBtn}
            </div>
        </div>
    );
});
