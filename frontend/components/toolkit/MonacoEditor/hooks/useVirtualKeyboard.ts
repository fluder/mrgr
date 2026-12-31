import { useEffect, MutableRefObject } from 'react';
import * as monaco from 'monaco-editor';
import { useInputEvent } from '@/components/toolkit/InputProvider';
import { MonacoEditorStore } from '../store';
import { isOnEditorWidget } from '../widgets';

export function useVirtualKeyboard(
    containerRef: MutableRefObject<HTMLDivElement | null>,
    overlayRef: MutableRefObject<HTMLDivElement | null>,
    store: MonacoEditorStore,
    isTouch: boolean,
) {
    useInputEvent('tap', (e) => {
        if (!isTouch || isOnEditorWidget(e.startTarget)) return;
        const isEditable = store.diff ? store.diffModifiedEditable : !store.readOnly;
        if (!isEditable) return;
        // Re-patch inputmode before programmatic focus — focus() doesn't mutate the DOM
        // so the MutationObserver in suppressNativeMobileKeyboard won't fire, but the browser
        // may still show the native keyboard if inputmode isn't set at the moment of focus.
        const patchTarget = store.diff
            ? (store.editor as monaco.editor.IStandaloneDiffEditor | null)?.getModifiedEditor().getDomNode() ?? null
            : containerRef.current;
        patchTarget?.querySelectorAll<HTMLTextAreaElement>('textarea')
            .forEach(ta => ta.setAttribute('inputmode', 'none'));
        store.openVkb();
    }, [isTouch, store], { target: overlayRef });

    useEffect(() => {
        if (!isTouch) return;

        const containerEl = containerRef.current!;

        const onPopState = () => store.handlePopState();
        window.addEventListener('popstate', onPopState);

        const vkbObserver = new IntersectionObserver(([entry]) => {
            if (!entry.isIntersecting && store.vkbVisible) store.closeVkb();
        });
        vkbObserver.observe(containerEl);

        return () => {
            window.removeEventListener('popstate', onPopState);
            vkbObserver.disconnect();
        };
    }, []);
}
