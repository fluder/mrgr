import { MutableRefObject } from 'react';
import * as monaco from 'monaco-editor';
import { useInputEvent } from '@/components/toolkit/InputProvider';
import { MonacoEditorStore } from '../store';
import { isOnEditorWidget } from '../widgets';

function positionCursorFromTap(ed: monaco.editor.IStandaloneCodeEditor, x: number, y: number) {
    const dom = ed.getDomNode();
    const model = ed.getModel();
    if (!dom || !model) return;
    const rect = dom.getBoundingClientRect();
    const layout = ed.getLayoutInfo();
    const lineHeight = ed.getOption(monaco.editor.EditorOption.lineHeight);
    const relY = y - rect.top + ed.getScrollTop();
    const lineNumber = Math.max(1, Math.min(model.getLineCount(), Math.floor(relY / lineHeight) + 1));
    const charWidth = ed.getOption(monaco.editor.EditorOption.fontInfo).typicalHalfwidthCharacterWidth;
    const relX = x - rect.left - layout.contentLeft + ed.getScrollLeft();
    const column = Math.max(1, Math.round(relX / charWidth) + 1);
    ed.setPosition(model.validatePosition({ lineNumber, column }));
    setTimeout(() => ed.focus(), 0);
}

export function useTapToCursor(
    targetRef: MutableRefObject<HTMLDivElement | null>,
    store: MonacoEditorStore,
    isTouch: boolean,
) {
    useInputEvent('tap', (e) => {
        if (!isTouch || isOnEditorWidget(e.startTarget)) return;
        // The touches go to the scroller around the editor, not to Monaco, so its widgets
        // (CodeLens "Accept mine/Accept theirs" links) never receive them. Find CodeLens
        // anchor elements by bounding rect and dispatch synthetic mousedown — Monaco's
        // CodeLensController fires via editor.onMouseDown (not DOM 'click'), so only a
        // mousedown that bubbles to Monaco's viewDomNode triggers the command.
        // Search from the scroller's parent so this works for both std and
        // diff editors without needing getDomNode(), which is absent on DiffEditorWidget.
        const wrapper = targetRef.current?.parentElement;
        if (wrapper) {
            const links = wrapper.querySelectorAll<HTMLElement>('.codelens-decoration a');
            for (const link of links) {
                const rect = link.getBoundingClientRect();
                if (e.position.x >= rect.left && e.position.x <= rect.right &&
                    e.position.y >= rect.top && e.position.y <= rect.bottom) {
                    link.dispatchEvent(new MouseEvent('mousedown', {
                        bubbles: true,
                        cancelable: true,
                        view: window,
                        button: 0,
                        buttons: 1,
                        clientX: e.position.x,
                        clientY: e.position.y,
                    }));
                    return;
                }
            }
        }
        if (store.diff) {
            if (!store.diffModifiedEditable) return;
            const ed = (store.editor as monaco.editor.IStandaloneDiffEditor | null)?.getModifiedEditor();
            if (ed) positionCursorFromTap(ed, e.position.x, e.position.y);
            return;
        }
        if (store.readOnly) return;
        const ed = store.editor as monaco.editor.IStandaloneCodeEditor | null;
        if (!ed) return;
        positionCursorFromTap(ed, e.position.x, e.position.y);
    }, [isTouch, store], { target: targetRef });
}
