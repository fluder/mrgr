import { useEffect, MutableRefObject } from 'react';
import * as monaco from 'monaco-editor';
import { MonacoEditorStore } from '../store';

export function useResizeObserver(
    containerRef: MutableRefObject<HTMLDivElement | null>,
    wrapperRef: MutableRefObject<HTMLDivElement | null>,
    store: MonacoEditorStore,
) {
    useEffect(() => {
        const isDiff = store.diff;
        // Diff editor needs explicit size from the wrapper; standard editor auto-measures from containerRef.
        const resizeTarget = isDiff ? wrapperRef.current! : containerRef.current!;
        const observer = new ResizeObserver(([entry]) => {
            if (isDiff) {
                const { width, height } = entry.contentRect;
                requestAnimationFrame(() => (store.editor as monaco.editor.IStandaloneDiffEditor)?.layout({ width, height }));
            } else {
                requestAnimationFrame(() => (store.editor as monaco.editor.IStandaloneCodeEditor)?.layout());
            }
        });
        observer.observe(resizeTarget);
        return () => observer.disconnect();
    }, []);
}
