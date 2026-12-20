import { useEffect, MutableRefObject } from 'react';
import { MonacoEditorStore } from '../store';

export function useContextMenu(
    targetRef: MutableRefObject<HTMLDivElement | null>,
    store: MonacoEditorStore,
) {
    useEffect(() => {
        if (!store.disableContextMenu) return;
        const el = targetRef.current!;
        const handler = (e: MouseEvent) => e.preventDefault();
        el.addEventListener('contextmenu', handler);
        return () => el.removeEventListener('contextmenu', handler);
    }, []);
}
