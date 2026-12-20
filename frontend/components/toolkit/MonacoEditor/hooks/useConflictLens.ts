import { useEffect } from 'react';
import { autorun, reaction } from 'mobx';
import { MonacoEditorStore } from '../store';
import { attachConflictLens, fireLensChange } from '../conflictLens';

/** Enables the merge-conflict CodeLens once the editor is attached and the store
 * has it enabled. Works for the std code editor and the diff editor's modified
 * (right) side. Provider/command read the store's callbacks live. */
export function useConflictLens(store: MonacoEditorStore) {
    useEffect(() => {
        let dispose: (() => void) | null = null;
        const stop = autorun(() => {
            const ed = store.editor;  // observable.ref -- re-runs on attach/detach
            const enabled = !!ed && store.enableConflictLens;
            if (enabled && !dispose) {
                dispose = attachConflictLens(store);
            } else if (!enabled && dispose) {
                dispose();
                dispose = null;
            }
        });
        // Refresh lenses when the live `conflicts` model, active file or label mode changes.
        const stopRefresh = reaction(
            () => JSON.stringify([store.stashConflict, store.getConflicts?.() ?? []]),
            () => fireLensChange(),
        );
        return () => { stop(); stopRefresh(); dispose?.(); };
    }, []);
}
