import { MutableRefObject, useEffect, useRef } from 'react';
import * as monaco from 'monaco-editor';
import { appStore } from '@/app_store';
import { useInputEvent } from '@/components/toolkit/InputProvider';
import { MonacoEditorStore } from '../store';

// Axis lock thresholds (movement before locking, dominant/other ratio, perpendicular movement that breaks the lock) are account settings.

// Indent/bracket guides are hidden on touch devices while a scroll or fling runs and come back this long after the last scroll movement (covers the end of inertia, which has no event of its own).
const GUIDES_RESTORE_DELAY_MS = 200;

// Guides are hidden only while the scroll speed (px/ms over the last SPEED_WINDOW_MS) is above the hide speed setting and come back once it drops below half of it (hysteresis, so they do not flicker near the limit).
// The hide speed is an account setting; guides come back below this fraction of it.
const GUIDES_SHOW_RATIO = 0.5;
const SPEED_WINDOW_MS = 80;
const SPEED_MIN_SPAN_MS = 32;

function getScrollEditor(store: MonacoEditorStore): monaco.editor.IStandaloneCodeEditor | null {
    const ed = store.editor;
    if (!ed) return null;
    return store.diff
        ? (ed as monaco.editor.IStandaloneDiffEditor).getModifiedEditor()
        : ed as monaco.editor.IStandaloneCodeEditor;
}

export function useInertiaScroll(
    targetRef: MutableRefObject<HTMLDivElement | null>,
    store: MonacoEditorStore,
    isTouch: boolean,
    isScrollbarDragRef: MutableRefObject<boolean>,
    // The browser scrolls this editor itself (FollowScroller).
    off: boolean,
) {
    const pendingRef = useRef({ dx: 0, dy: 0, dist: 0, rafId: null as number | null });
    // Set at gesture start; keeps the whole gesture (including post-lift inertia) suppressed.
    const suppressGestureRef = useRef(false);
    // Direction lock state: which scroll axis is active, plus running totals for detection.
    const dirRef = useRef({
        axis: null as 'h' | 'v' | null, // null = not yet detected or diagonal, 'h'/'v' = locked
        detected: false,                 // true once we've picked (or given up on) a lock
        escaped: false,                  // true once the user broke out of the lock
        totalDx: 0,
        totalDy: 0,
    });

    // Guides option value to restore, set while guides are hidden by a scroll.
    const savedGuidesRef = useRef<{ ed: monaco.editor.IStandaloneCodeEditor; guides: monaco.editor.IGuidesOptions } | null>(null);
    // Recent scroll movement samples (time, distance) used to measure the speed.
    const speedSamplesRef = useRef<Array<{ t: number; d: number }>>([]);
    const gestureStartRef = useRef(0);
    const guidesTimerRef = useRef<number | null>(null);

    const restoreGuides = () => {
        if (guidesTimerRef.current !== null) {
            clearTimeout(guidesTimerRef.current);
            guidesTimerRef.current = null;
        }
        const saved = savedGuidesRef.current;
        savedGuidesRef.current = null;
        if (saved) saved.ed.updateOptions({ guides: saved.guides });
    };

    const armGuidesRestore = () => {
        if (!savedGuidesRef.current) return;
        if (guidesTimerRef.current !== null) clearTimeout(guidesTimerRef.current);
        guidesTimerRef.current = window.setTimeout(restoreGuides, GUIDES_RESTORE_DELAY_MS);
    };

    // Adds a movement sample and returns the speed in px/ms over the recent window. The divisor is at least SPEED_MIN_SPAN_MS so that two events arriving close together do not read as a burst of speed.
    const measureSpeed = (distance: number): number => {
        const now = performance.now();
        const samples = speedSamplesRef.current;
        samples.push({ t: now, d: distance });
        while (samples.length > 1 && now - samples[0].t > SPEED_WINDOW_MS) samples.shift();
        let sum = 0;
        for (const s of samples) sum += s.d;
        const span = Math.max(SPEED_MIN_SPAN_MS, Math.min(SPEED_WINDOW_MS, now - gestureStartRef.current));
        return sum / span;
    };

    const updateGuidesBySpeed = (ed: monaco.editor.IStandaloneCodeEditor, distance: number) => {
        if (!appStore.settings.editorHideGuidesAtHighSpeed) {
            restoreGuides();
            return;
        }
        const speed = measureSpeed(distance);
        const hideSpeed = appStore.settings.editorGuidesHideSpeed;
        if (savedGuidesRef.current) {
            if (speed < hideSpeed * GUIDES_SHOW_RATIO) restoreGuides();
            else armGuidesRestore();
        } else if (speed > hideSpeed) {
            hideGuides(ed);
        }
    };

    const hideGuides = (ed: monaco.editor.IStandaloneCodeEditor) => {
        if (!savedGuidesRef.current) {
            savedGuidesRef.current = { ed, guides: ed.getOption(monaco.editor.EditorOption.guides) };
            ed.updateOptions({
                guides: { indentation: false, bracketPairs: false, bracketPairsHorizontal: false, highlightActiveIndentation: false, highlightActiveBracketPair: false },
            });
        }
        armGuidesRestore();
    };

    useEffect(() => restoreGuides, []);

    const applyPending = (ed: monaco.editor.IStandaloneCodeEditor) => {
        const p = pendingRef.current;
        // The editor keeps whole-pixel scroll positions and drops the fraction of a requested position (toward zero), so a small positive step would vanish while a small negative one would still move a full pixel. Apply the whole pixels and keep the fraction for the next step.
        const wholeDy = Math.trunc(p.dy);
        const wholeDx = Math.trunc(p.dx);
        if (wholeDy !== 0) ed.setScrollTop(ed.getScrollTop() + wholeDy, monaco.editor.ScrollType.Immediate);
        if (wholeDx !== 0) ed.setScrollLeft(ed.getScrollLeft() + wholeDx, monaco.editor.ScrollType.Immediate);
        p.dy -= wholeDy;
        p.dx -= wholeDx;
        // The guides speed is measured once per applied frame (not once per touch event, which can come faster than the frame rate).
        if (p.dist > 0) {
            const dist = p.dist;
            p.dist = 0;
            updateGuidesBySpeed(ed, dist);
        }
    };

    const flushToEditor = (ed: monaco.editor.IStandaloneCodeEditor) => {
        if (pendingRef.current.rafId === null) {
            pendingRef.current.rafId = requestAnimationFrame(() => {
                pendingRef.current.rafId = null;
                const e2 = getScrollEditor(store);
                if (e2) applyPending(e2);
            });
        }
    };

    useInputEvent('scroll', (e) => {
        if (off) return;
        if (e.phase === 'start') {
            if (pendingRef.current.rafId !== null) {
                cancelAnimationFrame(pendingRef.current.rafId);
                pendingRef.current.rafId = null;
            }
            pendingRef.current.dx = 0;
            pendingRef.current.dy = 0;
            pendingRef.current.dist = 0;
            suppressGestureRef.current = isScrollbarDragRef.current;
            dirRef.current = { axis: null, detected: false, escaped: false, totalDx: 0, totalDy: 0 };
            speedSamplesRef.current = [];
            gestureStartRef.current = performance.now();
            return;
        }
        if (suppressGestureRef.current) return;
        if (e.phase !== 'change') {
            armGuidesRestore();
            return;
        }
        if (e.source === 'wheel' && !isTouch) return;

        const { lockPx: DIRECTION_LOCK_PX, ratio: DIRECTION_LOCK_RATIO, escapePx: DIRECTION_ESCAPE_PX } = appStore.settings.touchAxisLock;
        const dir = dirRef.current;
        const isInertia = !!(e as { inertia?: boolean }).inertia;

        // Direction detection and escape only run on real touch events, not inertia.
        // During inertia the lock is frozen so it carries over cleanly from the gesture.
        if (!isInertia) {
            dir.totalDx += Math.abs(e.dx);
            dir.totalDy += Math.abs(e.dy);

            if (!dir.detected) {
                if (dir.totalDx >= DIRECTION_LOCK_PX || dir.totalDy >= DIRECTION_LOCK_PX) {
                    const dominant = Math.max(dir.totalDx, dir.totalDy);
                    const recessive = Math.min(dir.totalDx, dir.totalDy);
                    if (recessive === 0 || dominant / recessive >= DIRECTION_LOCK_RATIO) {
                        dir.axis = dir.totalDx >= dir.totalDy ? 'h' : 'v';
                    }
                    // else: diagonal intent — leave axis null, scroll freely
                    dir.detected = true;
                } else {
                    // Still undecided: the content already follows the finger along the axis that dominates so far, the other axis is held back (and stays dropped if a lock follows).
                    const dominantIsX = dir.totalDx > dir.totalDy;
                    const ed = getScrollEditor(store);
                    if (ed) {
                        pendingRef.current.dx += dominantIsX ? e.dx : 0;
                        pendingRef.current.dy += dominantIsX ? 0 : e.dy;
                        if (isTouch) pendingRef.current.dist += Math.abs(dominantIsX ? e.dx : e.dy);
                        flushToEditor(ed);
                    }
                    return true;
                }
            } else if (!dir.escaped && dir.axis !== null) {
                const perp = dir.axis === 'v' ? dir.totalDx : dir.totalDy;
                if (perp >= DIRECTION_ESCAPE_PX) {
                    dir.axis = null;
                    dir.escaped = true;
                }
            }
        }

        // Filter deltas according to the current lock.
        const dx = dir.axis === 'v' ? 0 : e.dx;
        const dy = dir.axis === 'h' ? 0 : e.dy;

        pendingRef.current.dx += dx;
        pendingRef.current.dy += dy;

        const ed = getScrollEditor(store);
        if (ed) {
            if (isTouch && (dx !== 0 || dy !== 0)) pendingRef.current.dist += Math.hypot(dx, dy);
            if (isInertia) applyPending(ed);
            else flushToEditor(ed);
        }

        return true;
    }, [isTouch, store], { target: targetRef, inertia: true });
}
