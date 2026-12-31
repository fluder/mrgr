import { MutableRefObject, useEffect } from 'react';
import * as monaco from 'monaco-editor';
import { MonacoEditorStore } from '../store';
import { isOnEditorWidget } from '../widgets';

// Rightmost pixel band for vertical scroll zone.
// Diff: scrollbar (8px) + overview ruler (30px) = 38px. Standard: scrollbar (16px).
const V_ZONE_DIFF = 38;
const V_ZONE_STD = 16;

// Bottom pixel band for horizontal scroll zone (16px for both modes).
const H_ZONE_DIFF = 16;
const H_ZONE_STD = 16;

const THUMB_TOLERANCE = 6; // extra hit px on each side of the thumb

function thumbRange(scroll: number, content: number, visible: number): [number, number] {
    const size = Math.round(visible * visible / content);
    const pos  = Math.round(scroll * (visible - size) / (content - visible));
    return [pos - THUMB_TOLERANCE, pos + size + THUMB_TOLERANCE];
}

function isOnThumbV(tapY: number, scroll: number, content: number, visible: number): boolean {
    const [lo, hi] = thumbRange(scroll, content, visible);
    return tapY >= lo && tapY <= hi;
}

function isOnThumbH(tapX: number, scroll: number, content: number, visible: number): boolean {
    const [lo, hi] = thumbRange(scroll, content, visible);
    return tapX >= lo && tapX <= hi;
}

export function useScrollbarDrag(
    overlayRef: MutableRefObject<HTMLDivElement | null>,
    containerRef: MutableRefObject<HTMLDivElement | null>,
    store: MonacoEditorStore,
    isTouch: boolean,
    isScrollbarDragRef: MutableRefObject<boolean>,
) {
    useEffect(() => {
        if (!isTouch) return;
        const overlay = overlayRef.current;
        const container = containerRef.current;
        if (!overlay || !container) return;

        let capturedId: number | null = null;
        let dragAxis: 'vertical' | 'horizontal' | null = null;
        let startY = 0;
        let startX = 0;
        let startScrollTop = 0;
        let startScrollLeft = 0;

        const vZone = store.diff ? V_ZONE_DIFF : V_ZONE_STD;
        const hZone = store.diff ? H_ZONE_DIFF : H_ZONE_STD;

        const getScrollEditor = (): monaco.editor.IStandaloneCodeEditor | null => {
            const ed = store.editor;
            if (!ed) return null;
            return store.diff
                ? (ed as monaco.editor.IStandaloneDiffEditor).getModifiedEditor()
                : (ed as monaco.editor.IStandaloneCodeEditor);
        };

        const onDown = (e: PointerEvent) => {
            if (e.pointerType !== 'touch' || capturedId !== null || isOnEditorWidget(e.target)) return;
            const rect = container.getBoundingClientRect();
            const inV = e.clientX >= rect.right - vZone;
            const inH = e.clientY >= rect.bottom - hZone;
            if (!inV && !inH) return;

            const ed = getScrollEditor();
            if (!ed) return;

            capturedId = e.pointerId;
            isScrollbarDragRef.current = true;

            // Horizontal takes priority at the corner so a bottom-edge touch scrolls horizontally.
            if (inH) {
                dragAxis = 'horizontal';
                startX = e.clientX;
                const layout = ed.getLayoutInfo();
                const scrollWidth = ed.getScrollWidth();
                const visibleWidth = layout.contentWidth;
                const scrollLeft = ed.getScrollLeft();
                // The horizontal scrollbar track starts at contentLeft (after gutter/line-numbers).
                // Thumb position is in content-area coordinates, so we must subtract contentLeft
                // from the raw tap X before comparing — without this the gutter offset shifts
                // the tap out of the thumb range entirely, especially in diff mode.
                const tapX = e.clientX - rect.left - layout.contentLeft;
                if (scrollWidth > visibleWidth && !isOnThumbH(tapX, scrollLeft, scrollWidth, visibleWidth)) {
                    const tapRatio = tapX / visibleWidth;
                    const jumped = tapRatio * (scrollWidth - visibleWidth);
                    ed.setScrollLeft(jumped, monaco.editor.ScrollType.Immediate);
                    startScrollLeft = jumped;
                } else {
                    startScrollLeft = scrollLeft;
                }
            } else {
                dragAxis = 'vertical';
                startY = e.clientY;
                const contentHeight = ed.getContentHeight();
                const visibleHeight = ed.getLayoutInfo().height;
                const scrollTop = ed.getScrollTop();
                // Apply thumb detection across the entire vertical zone (scrollbar strip AND
                // overview ruler). The viewport indicator in the overview ruler sits at the
                // same proportional position as the scrollbar thumb, so the same check works.
                if (contentHeight > visibleHeight && isOnThumbV(e.clientY - rect.top, scrollTop, contentHeight, visibleHeight)) {
                    startScrollTop = scrollTop;
                } else if (contentHeight > visibleHeight) {
                    const tapRatio = (e.clientY - rect.top) / rect.height;
                    const jumped = tapRatio * (contentHeight - visibleHeight);
                    ed.setScrollTop(jumped, monaco.editor.ScrollType.Immediate);
                    startScrollTop = jumped;
                } else {
                    startScrollTop = scrollTop;
                }
            }

            try { overlay.setPointerCapture(e.pointerId); } catch { /* no-op */ }
            e.stopImmediatePropagation();
        };

        // Pointer moves can come faster than the frame rate: only the latest position is applied, once per frame.
        let latest: { x: number; y: number } | null = null;
        let rafId: number | null = null;
        const applyLatest = () => {
            rafId = null;
            const p = latest;
            latest = null;
            if (p) applyMove(p.x, p.y);
        };
        const flushLatest = () => {
            if (rafId !== null) { cancelAnimationFrame(rafId); rafId = null; }
            applyLatest();
        };

        const onMove = (e: PointerEvent) => {
            if (e.pointerId !== capturedId) return;
            latest = { x: e.clientX, y: e.clientY };
            if (rafId === null) rafId = requestAnimationFrame(applyLatest);
        };

        const applyMove = (clientX: number, clientY: number) => {
            const ed = getScrollEditor();
            if (!ed) return;

            if (dragAxis === 'vertical') {
                const contentHeight = ed.getContentHeight();
                const visibleHeight = ed.getLayoutInfo().height;
                if (visibleHeight <= 0 || contentHeight <= visibleHeight) return;
                const ratio = contentHeight / visibleHeight;
                ed.setScrollTop(startScrollTop + (clientY - startY) * ratio, monaco.editor.ScrollType.Immediate);
            } else if (dragAxis === 'horizontal') {
                const contentWidth = ed.getScrollWidth();
                const visibleWidth = ed.getLayoutInfo().contentWidth;
                if (visibleWidth <= 0 || contentWidth <= visibleWidth) return;
                const ratio = contentWidth / visibleWidth;
                ed.setScrollLeft(startScrollLeft + (clientX - startX) * ratio, monaco.editor.ScrollType.Immediate);
            }
        };

        const onUp = (e: PointerEvent) => {
            if (e.pointerId !== capturedId) return;
            flushLatest();
            capturedId = null;
            dragAxis = null;
            isScrollbarDragRef.current = false;
        };

        overlay.addEventListener('pointerdown', onDown, { capture: true });
        overlay.addEventListener('pointermove', onMove);
        overlay.addEventListener('pointerup', onUp);
        overlay.addEventListener('pointercancel', onUp);

        return () => {
            if (rafId !== null) cancelAnimationFrame(rafId);
            overlay.removeEventListener('pointerdown', onDown, { capture: true });
            overlay.removeEventListener('pointermove', onMove);
            overlay.removeEventListener('pointerup', onUp);
            overlay.removeEventListener('pointercancel', onUp);
        };
    }, []);
}
