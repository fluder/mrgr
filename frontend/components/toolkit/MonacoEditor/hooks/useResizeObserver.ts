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
        // The diff editor needs explicit dimensions and watches the wrapper, but takes them from the container: the
        // wrapper also holds the spacer for the on-screen keyboard. The standard editor auto-measures from containerRef.
        const resizeTarget = isDiff ? wrapperRef.current! : containerRef.current!;
        const observer = new ResizeObserver(() => {
            if (isDiff) {
                requestAnimationFrame(() => {
                    const el = containerRef.current;
                    if (el) (store.editor as monaco.editor.IStandaloneDiffEditor)?.layout({ width: el.clientWidth, height: el.clientHeight });
                });
            } else {
                requestAnimationFrame(() => (store.editor as monaco.editor.IStandaloneCodeEditor)?.layout());
            }
        });
        observer.observe(resizeTarget);
        return () => observer.disconnect();
    }, []);
}
