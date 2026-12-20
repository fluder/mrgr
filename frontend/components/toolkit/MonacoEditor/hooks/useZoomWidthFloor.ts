import { useEffect, useRef } from 'react';
import * as monaco from 'monaco-editor';
import { MonacoEditorStore } from '../store';

// How long the floor stays after the last zoom step. Monaco re-measures line widths
// 200ms after its last render (ViewLines._asyncUpdateLineWidths); the floor must outlive
// that, otherwise the width collapses for a moment and scrollLeft jumps to 0.
const RELEASE_DELAY_MS = 400;

const WIDGET_ID = 'mrgr.zoomWidthFloor';

// Every editor whose content width must not collapse. In diff mode that's both inner editors:
// the diff editor syncs scrollLeft between them, so if the (hidden, inline-mode) original
// editor gets clamped to 0 it drags the modified editor to 0 too.
function getFloorEditors(store: MonacoEditorStore): monaco.editor.ICodeEditor[] {
    const ed = store.editor;
    if (!ed) return [];
    if (store.diff) {
        const diffEd = ed as monaco.editor.IStandaloneDiffEditor;
        return [diffEd.getModifiedEditor(), diffEd.getOriginalEditor()];
    }
    return [ed as monaco.editor.IStandaloneCodeEditor];
}

type Floor = {
    ed: monaco.editor.ICodeEditor;
    widget: monaco.editor.IOverlayWidget;
    floorPx: number;
    baseWidth: number; // real scroll width at session start
};

function createFloor(ed: monaco.editor.ICodeEditor): Floor {
    const node = document.createElement('div');
    node.style.width = '0';
    node.style.height = '0';
    node.style.pointerEvents = 'none';
    const floor: Floor = {
        ed,
        floorPx: 0,
        baseWidth: 0,
        widget: {
            getId: () => WIDGET_ID,
            getDomNode: () => node,
            getPosition: () => null,
            getMinContentWidthInPx: () => floor.floorPx,
        },
    };
    ed.addOverlayWidget(floor.widget);
    return floor;
}

// Width of the widest visible line (in px, at the current font) when the content fits in the
// view. Then Monaco's scroll width is just the view width, which says nothing about the text:
// scaling it would force a horizontal scrollbar (and a scroll offset) that the real text never needs.
// Lower bound only (tabs and wide characters count as one column).
function estimateTextWidth(ed: monaco.editor.ICodeEditor): number {
    const model = ed.getModel();
    if (!model) return 0;
    if (ed.getOption(monaco.editor.EditorOption.wordWrap) !== 'off') return 0;
    // Only the lines in view: Monaco's own width is measured from the rendered lines too.
    let maxCols = 0;
    for (const r of ed.getVisibleRanges()) {
        for (let i = r.startLineNumber; i <= r.endLineNumber; i++) {
            const len = model.getLineLength(i);
            if (len > maxCols) maxCols = len;
        }
    }
    const charWidth = ed.getOption(monaco.editor.EditorOption.fontInfo).typicalHalfwidthCharacterWidth;
    return Math.ceil(maxCols * charWidth);
}

function getBaseWidth(ed: monaco.editor.ICodeEditor): number {
    const scrollWidth = ed.getScrollWidth();
    const fits = scrollWidth <= ed.getLayoutInfo().contentWidth + 1;
    return fits ? estimateTextWidth(ed) : scrollWidth;
}

// On a font change Monaco resets its measured max line width. On platforms where it can't
// measure lines cheaply (Linux/Android, Safari/iOS, Firefox) the content width then collapses
// to ~viewport width until the delayed re-measure, which clamps scrollLeft to 0 for the whole
// zoom gesture. This keeps a temporary lower bound on the content width via an invisible
// overlay widget's getMinContentWidthInPx() (public API), so scrollLeft is never clamped.
export function useZoomWidthFloor(store: MonacoEditorStore) {
    const state = useRef({
        baseFontSize: 0,  // font size at session start
        active: false,
        releaseTimer: null as ReturnType<typeof setTimeout> | null,
        floors: [] as Floor[],
    });

    const detachAll = () => {
        const s = state.current;
        for (const f of s.floors) {
            try { f.ed.removeOverlayWidget(f.widget); } catch { /* editor already disposed */ }
        }
        s.floors = [];
    };

    // Ensures a floor widget is attached to each current editor (editor instances can be
    // recreated, e.g. std <-> diff). Returns false if there is no editor.
    const ensureAttached = (): boolean => {
        const s = state.current;
        const eds = getFloorEditors(store);
        const same = eds.length === s.floors.length && eds.every((ed, i) => s.floors[i].ed === ed);
        if (!same) {
            detachAll();
            s.floors = eds.map(createFloor);
        }
        return s.floors.length > 0;
    };

    const setFloors = (fn: (f: Floor) => number) => {
        for (const f of state.current.floors) {
            f.floorPx = fn(f);
            f.ed.layoutOverlayWidget(f.widget);
        }
    };

    // Starts (or continues) a zoom session. Continuing keeps the original base so chained
    // steps never read a width that was already affected by the zoom.
    const begin = () => {
        const s = state.current;
        if (s.releaseTimer !== null) {
            clearTimeout(s.releaseTimer);
            s.releaseTimer = null;
        }
        if (!ensureAttached() || s.active) return;
        s.active = true;
        s.baseFontSize = store.fontSize;
        // Same base for all editors: scrollLeft is synced between diff inner editors, so the one
        // with less content (original in inline mode) must not clamp below the other's target.
        const base = Math.max(...s.floors.map(f => getBaseWidth(f.ed)));
        for (const f of s.floors) f.baseWidth = base;
    };

    // Call BEFORE applying the new font size so the floors are in place when Monaco re-lays out.
    const update = (nextFontSize: number) => {
        const s = state.current;
        if (!s.active || s.baseFontSize <= 0) return;
        setFloors(f => Math.ceil(f.baseWidth * nextFontSize / s.baseFontSize));
    };

    const end = () => {
        const s = state.current;
        if (!s.active) return;
        if (s.releaseTimer !== null) clearTimeout(s.releaseTimer);
        s.releaseTimer = setTimeout(() => {
            s.releaseTimer = null;
            s.active = false;
            setFloors(() => 0);
        }, RELEASE_DELAY_MS);
    };

    useEffect(() => () => {
        const s = state.current;
        if (s.releaseTimer !== null) clearTimeout(s.releaseTimer);
        detachAll();
    }, []);

    return { begin, update, end };
}
