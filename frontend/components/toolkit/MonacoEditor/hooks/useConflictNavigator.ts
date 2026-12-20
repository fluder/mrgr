import { useEffect, useState, useCallback } from 'react';
import { autorun } from 'mobx';
import * as monaco from 'monaco-editor';
import { MonacoEditorStore } from '../store';
import { parseRegions, revealConflict, Region } from '../conflictLens';

function codeEditorOf(store: MonacoEditorStore): monaco.editor.IStandaloneCodeEditor | null {
    const ed = store.editor;
    if (!ed) return null;
    return store.diff
        ? (ed as monaco.editor.IStandaloneDiffEditor).getModifiedEditor()
        : (ed as monaco.editor.IStandaloneCodeEditor);
}

function regionsOf(code: monaco.editor.IStandaloneCodeEditor): Region[] {
    return parseRegions(code.getModel()?.getLinesContent() ?? []);
}

function viewport(code: monaco.editor.IStandaloneCodeEditor): { top: number; bottom: number } | null {
    const ranges = code.getVisibleRanges();
    if (ranges.length === 0) return null;
    return { top: ranges[0].startLineNumber, bottom: ranges[ranges.length - 1].endLineNumber };
}

// Index of the topmost conflict overlapping the viewport, or -1.
function topmostVisible(regions: Region[], vp: { top: number; bottom: number } | null): number {
    if (!vp) return -1;
    return regions.findIndex(r => r.end + 1 >= vp.top && r.start + 1 <= vp.bottom);
}

export function useConflictNavigator(store: MonacoEditorStore): {
    count: number;
    currentIndex: number;
    goNext: () => void;
    goPrev: () => void;
} {
    const [count, setCount] = useState(0);
    const [currentIndex, setCurrentIndex] = useState(-1);
    // store._conflictJumpLine: last jumped-to conflict. Near EOF the viewport can't
    // scroll it to the top, so the viewport alone can't tell which one is current.

    useEffect(() => {
        let disposables: monaco.IDisposable[] = [];
        const cleanup = () => {
            disposables.forEach(d => d.dispose());
            disposables = [];
        };

        const stop = autorun(() => {
            cleanup();
            store._conflictJumpLine = null;

            const code = store.enableConflictLens ? codeEditorOf(store) : null;
            if (!code) {
                setCount(0);
                setCurrentIndex(-1);
                return;
            }

            let regions = regionsOf(code);
            const updateIndex = () => setCurrentIndex(topmostVisible(regions, viewport(code)));
            const reparse = () => {
                regions = regionsOf(code);
                setCount(regions.length);
                updateIndex();
            };

            reparse();
            disposables.push(code.onDidChangeModelContent(reparse));
            disposables.push(code.onDidScrollChange(e => { if (e.scrollTopChanged || e.scrollHeightChanged) updateIndex(); }));
            disposables.push(code.onDidLayoutChange(updateIndex));
            disposables.push(code.onDidChangeModel(() => { store._conflictJumpLine = null; reparse(); }));
        });

        return () => { stop(); cleanup(); };
    }, [store]);

    // Position to navigate from, as a (possibly fractional) 1-based line: next = first
    // conflict starting below it, prev = last conflict starting above it.
    const anchor = (code: monaco.editor.IStandaloneCodeEditor, regions: Region[]): number => {
        const vp = viewport(code);
        if (!vp) return 0;
        const last = store._conflictJumpLine;
        if (last !== null && last >= vp.top && last <= vp.bottom) {
            // Resolved since the jump: whatever slid into its place hasn't been visited.
            return regions.some(r => r.start + 1 === last) ? last : last - 0.5;
        }
        const i = topmostVisible(regions, vp);
        return i >= 0 ? regions[i].start + 1 : vp.top;
    };

    const goNext = useCallback(() => {
        const code = codeEditorOf(store);
        if (!code) return;
        const regions = regionsOf(code);
        if (regions.length === 0) return;
        const a = anchor(code, regions);
        const target = regions.find(r => r.start + 1 > a) ?? regions[0];
        revealConflict(code, store, target.start + 1);
    }, [store]);

    const goPrev = useCallback(() => {
        const code = codeEditorOf(store);
        if (!code) return;
        const regions = regionsOf(code);
        if (regions.length === 0) return;
        const a = anchor(code, regions);
        const target = [...regions].reverse().find(r => r.start + 1 < a) ?? regions[regions.length - 1];
        revealConflict(code, store, target.start + 1);
    }, [store]);

    return { count, currentIndex, goNext, goPrev };
}
