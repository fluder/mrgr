import { useEffect } from 'react';
import { reaction } from 'mobx';
import * as monaco from 'monaco-editor';
import { MonacoEditorStore } from '../store';

/** Registers `store.contextMenuActions` as items in Monaco's own context menu
 * (the modified side in diff mode). Re-registers when the editor or the set of action ids
 * changes; `run` is looked up live so callers can pass fresh closures each render. */
export function useContextMenuActions(store: MonacoEditorStore) {
    useEffect(() => {
        let disposables: monaco.IDisposable[] = [];
        const clear = () => { disposables.forEach(d => d.dispose()); disposables = []; };
        const stop = reaction(
            () => [store.codeEditor, store.contextMenuActions.map(a => `${a.id}:${a.label}`).join('|')] as const,
            ([ed]) => {
                clear();
                if (!ed) return;
                store.contextMenuActions.forEach((action, i) => {
                    disposables.push(ed.addAction({
                        id: `mrgr.${action.id}`,
                        label: action.label,
                        contextMenuGroupId: 'mrgr',
                        contextMenuOrder: i,
                        run: (e) => {
                            const line = e.getPosition()?.lineNumber ?? 1;
                            store.contextMenuActions.find(a => a.id === action.id)?.run(line);
                        },
                    }));
                });
            },
            { fireImmediately: true },
        );
        return () => { stop(); clear(); };
    }, []);
}
