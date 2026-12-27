import { useEffect, useRef, MutableRefObject } from 'react';
import * as monaco from 'monaco-editor';
import { useInputEvent } from '@/components/toolkit/InputProvider';
import { MonacoEditorStore, MIN_FONT_SIZE, MAX_FONT_SIZE } from '../store';
import { useZoomWidthFloor } from './useZoomWidthFloor';
import { appStore } from '@/app_store';

type Point = { x: number; y: number };

// The content point under the zoom focus (pinch center / mouse pointer), stored in
// font-independent units so it can be put back under the focus after the font changes.
type ZoomAnchor = {
    line: number;      // model line under the focus
    lineFrac: number;  // 0..1 how far down that line the focus sits
    column: number;    // horizontal content offset in (fractional) character widths
};

function getScrollEditor(store: MonacoEditorStore): monaco.editor.ICodeEditor | null {
    const ed = store.editor;
    if (!ed) return null;
    return store.diff
        ? (ed as monaco.editor.IStandaloneDiffEditor).getModifiedEditor()
        : ed as monaco.editor.IStandaloneCodeEditor;
}

function lineBottom(ed: monaco.editor.ICodeEditor, line: number, lineCount: number): number {
    return line < lineCount ? ed.getTopForLineNumber(line + 1) : ed.getScrollHeight();
}

function captureAnchor(ed: monaco.editor.ICodeEditor, focus: Point): ZoomAnchor | null {
    const dom = ed.getDomNode();
    const model = ed.getModel();
    if (!dom || !model) return null;
    const rect = dom.getBoundingClientRect();
    const { contentLeft } = ed.getLayoutInfo();
    const charWidth = ed.getOption(monaco.editor.EditorOption.fontInfo).typicalHalfwidthCharacterWidth;
    if (charWidth <= 0) return null;

    // Vertical: binary-search the line whose top is at/above the focus (works with wrap + view zones).
    const lineCount = model.getLineCount();
    const y = ed.getScrollTop() + (focus.y - rect.top);
    let lo = 1, hi = lineCount;
    while (lo < hi) {
        const mid = (lo + hi + 1) >> 1;
        if (ed.getTopForLineNumber(mid) <= y) lo = mid; else hi = mid - 1;
    }
    const top = ed.getTopForLineNumber(lo);
    const bottom = lineBottom(ed, lo, lineCount);
    const lineFrac = bottom > top ? Math.min(1, Math.max(0, (y - top) / (bottom - top))) : 0;

    // Horizontal: content-area x under the focus, in character widths (monospace → scales with font).
    const x = ed.getScrollLeft() + (focus.x - rect.left - contentLeft);
    return { line: lo, lineFrac, column: Math.max(0, x / charWidth) };
}

// Scrolls so the anchored content point sits under `focus` with the editor's current font/layout.
function applyAnchor(ed: monaco.editor.ICodeEditor, anchor: ZoomAnchor, focus: Point) {
    const dom = ed.getDomNode();
    const model = ed.getModel();
    if (!dom || !model) return;
    const rect = dom.getBoundingClientRect();
    const { contentLeft } = ed.getLayoutInfo();
    const charWidth = ed.getOption(monaco.editor.EditorOption.fontInfo).typicalHalfwidthCharacterWidth;

    const lineCount = model.getLineCount();
    const line = Math.min(anchor.line, lineCount);
    const top = ed.getTopForLineNumber(line);
    const y = top + anchor.lineFrac * (lineBottom(ed, line, lineCount) - top);
    ed.setScrollTop(Math.max(0, y - (focus.y - rect.top)), monaco.editor.ScrollType.Immediate);

    const x = anchor.column * charWidth;
    ed.setScrollLeft(Math.max(0, x - (focus.x - rect.left - contentLeft)), monaco.editor.ScrollType.Immediate);
}

// The diff editor recomputes its view zones (inline deleted-line blocks, alignment padding)
// in a setTimeout(0) after a line-height change, so an anchor applied right after the font
// step is computed against stale zone heights and the content shifts a tick later.
// For a short window after each step, re-apply the latest anchor whenever zones change.
const ZONE_SETTLE_MS = 250;
type ZoneSettle = {
    ed: monaco.editor.ICodeEditor;
    sub: monaco.IDisposable;
    timer: ReturnType<typeof setTimeout> | null;
    anchor: ZoomAnchor;
    focus: Point;
};

export function usePinchZoom(
    overlayRef: MutableRefObject<HTMLDivElement | null>,
    wrapperRef: MutableRefObject<HTMLDivElement | null>,
    store: MonacoEditorStore,
) {
    const initialFontSizeRef = useRef(store.fontSize);
    // Captured once at pinch start and reused for every step, so rounding/clamping in
    // one step can't accumulate into drift over the gesture.
    const pinchAnchorRef = useRef<ZoomAnchor | null>(null);
    const widthFloor = useZoomWidthFloor(store);
    const zoneSettleRef = useRef<ZoneSettle | null>(null);

    const disposeZoneSettle = () => {
        const s = zoneSettleRef.current;
        if (!s) return;
        s.sub.dispose();
        if (s.timer !== null) clearTimeout(s.timer);
        zoneSettleRef.current = null;
    };

    const scheduleZoneSettle = (ed: monaco.editor.ICodeEditor, anchor: ZoomAnchor, focus: Point) => {
        if (!store.diff) return;
        let s = zoneSettleRef.current;
        if (!s || s.ed !== ed) {
            disposeZoneSettle();
            s = {
                ed,
                // Microtask: let Monaco finish its changeViewZones pass before reading line tops.
                sub: (ed as unknown as { onDidChangeViewZones(l: () => void): { dispose(): void } }).onDidChangeViewZones(() => queueMicrotask(() => {
                    const cur = zoneSettleRef.current;
                    if (cur) applyAnchor(cur.ed, cur.anchor, cur.focus);
                })),
                timer: null,
                anchor,
                focus,
            };
            zoneSettleRef.current = s;
        }
        s.anchor = anchor;
        s.focus = focus;
        if (s.timer !== null) clearTimeout(s.timer);
        s.timer = setTimeout(disposeZoneSettle, ZONE_SETTLE_MS);
    };

    useEffect(() => disposeZoneSettle, []);

    // Zoom input can arrive several times per frame, but each real font change costs a full
    // Monaco re-layout. Input only records the latest wanted size/focus; one flush per animation
    // frame applies it (latest wins). Pinch end flushes at once, so the final size is always applied.
    const pendingRef = useRef<{ size: number; focus: Point; wheel: boolean } | null>(null);
    const rafRef = useRef<number | null>(null);

    // Monaco writes the new font size to the DOM at once but moves the content (scroll offset)
    // in its own render pass. Inside an animation-frame callback that pass would only run in the
    // NEXT frame, so one frame would show the new font at the old scroll offset (content jumps
    // sideways and back). Rendering here puts font, size and scroll into the same frame.
    const renderNow = () => {
        const ed = store.editor;
        if (!ed) return;
        if (store.diff) {
            const diffEd = ed as monaco.editor.IStandaloneDiffEditor;
            diffEd.getModifiedEditor().render();
            diffEd.getOriginalEditor().render();
        } else {
            (ed as monaco.editor.IStandaloneCodeEditor).render();
        }
    };

    const flushZoom = () => {
        if (rafRef.current !== null) {
            cancelAnimationFrame(rafRef.current);
            rafRef.current = null;
        }
        const p = pendingRef.current;
        pendingRef.current = null;
        if (!p) return;
        const ed = getScrollEditor(store);
        if (p.wheel) {
            // Wheel steps: capture the anchor at the pointer right before the change.
            if (p.size === store.fontSize) return;
            const anchor = ed ? captureAnchor(ed, p.focus) : null;
            widthFloor.begin();
            widthFloor.update(p.size);
            store.applyZoomSize(p.size);
            if (ed && anchor) {
                applyAnchor(ed, anchor, p.focus);
                scheduleZoneSettle(ed, anchor, p.focus);
            }
            renderNow();
            widthFloor.end();
            return;
        }
        if (p.size !== store.fontSize) {
            widthFloor.update(p.size);
            store.applyZoomSize(p.size); // Monaco re-layouts synchronously via useMonacoSync's autorun
        }
        // Re-apply on every move (not only font steps): keeps the same word under the
        // fingers and lets the two-finger midpoint pan the view.
        if (ed && pinchAnchorRef.current) {
            applyAnchor(ed, pinchAnchorRef.current, p.focus);
            scheduleZoneSettle(ed, pinchAnchorRef.current, p.focus);
        }
        renderNow();
    };

    const queueZoom = (size: number, focus: Point, wheel: boolean) => {
        pendingRef.current = { size, focus, wheel };
        if (rafRef.current === null) rafRef.current = requestAnimationFrame(() => {
            rafRef.current = null;
            flushZoom();
        });
    };

    // The editor or the page is going away: take over a not yet drawn step and save now.
    const saveZoomNow = () => {
        const p = pendingRef.current;
        if (p && p.size !== store.fontSize) store.applyZoomSize(p.size);
        return store.commitZoom();
    };

    useEffect(() => {
        // A closing tab doesn't live until the next sync round, so the save is also sent at once.
        const onLeave = () => {
            if (saveZoomNow()) appStore.account.sendNow();
        };
        const onVisibility = () => {
            if (document.visibilityState === 'hidden') onLeave();
        };
        window.addEventListener('pagehide', onLeave);
        document.addEventListener('visibilitychange', onVisibility);
        return () => {
            window.removeEventListener('pagehide', onLeave);
            document.removeEventListener('visibilitychange', onVisibility);
            if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
            saveZoomNow();
            rafRef.current = null;
            pendingRef.current = null;
        };
    }, [store]);

    useInputEvent('pinch', (e) => {
        if (e.phase === 'start') {
            flushZoom();
            store.holdZoomCommit(); // this pinch's end saves, also what an earlier wheel zoom left
            initialFontSizeRef.current = store.fontSize;
            widthFloor.begin();
            const ed = getScrollEditor(store);
            pinchAnchorRef.current = ed ? captureAnchor(ed, e.center) : null;
        } else if (e.phase === 'change') {
            const next = Math.min(MAX_FONT_SIZE, Math.max(MIN_FONT_SIZE, Math.round(initialFontSizeRef.current * e.scale)));
            queueZoom(next, e.center, false);
        } else {
            flushZoom();
            pinchAnchorRef.current = null;
            widthFloor.end();
            store.commitZoom();
        }
    }, [store], { target: overlayRef });

    // Each wheel step zooms around the mouse pointer; the floor is released shortly after the last one.
    useInputEvent('ctrl_wheel', (e) => {
        const delta = e.deltaY < 0 ? 1 : -1;
        const base = pendingRef.current?.wheel ? pendingRef.current.size : store.fontSize;
        const next = Math.min(MAX_FONT_SIZE, Math.max(MIN_FONT_SIZE, base + delta));
        queueZoom(next, e.position, true);
        store.commitZoomLater();
        return true;
    }, [store], { target: wrapperRef });
}
