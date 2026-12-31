import React, { MutableRefObject } from 'react';
import * as monaco from 'monaco-editor';
import { observer } from 'mobx-react-lite';
import { t } from '@/i18n';
import { useInputEvent } from '@/components/toolkit/InputProvider';
import { SelectionPill } from '@/components/toolkit/SelectionPill';
import { writeClipboard } from '@/utils/clipboard';
import { MonacoEditorStore } from './store';
import './s.touch_selection.css';

const MARGIN_PX = 8;
const HANDLES_GAP_PX = 28;   // below the selection: the drag handles hang right under its end
const EDGE_PX = 28;          // a drag this close to the editor's edge scrolls it
const EDGE_SPEED = 0.4;      // px per ms
const EDIT_SOURCE = 'touch-selection';

type Point = { x: number; y: number };
type Box = { left: number; top: number; height: number };
// Selection ends in wrapper coordinates (null while scrolled out of view) and whether the pill has a place.
type Layout = { start: Box | null; end: Box | null };
type Drag = { fixed: monaco.IRange; point: Point; grabX: number; grabY: number };

// Position under a viewport point, clamped into the text area. The handles and the scrollbar strips lie above
// the text and Monaco hit-tests the DOM, so they step aside for the call.
function hitTest(ed: monaco.editor.IStandaloneCodeEditor, wrapper: HTMLElement, point: Point, clamp: boolean) {
    let { x, y } = point;
    if (clamp) {
        const rect = ed.getDomNode()!.getBoundingClientRect();
        const layout = ed.getLayoutInfo();
        x = Math.max(rect.left + layout.contentLeft + 1, Math.min(x, rect.left + layout.width - layout.verticalScrollbarWidth - 2));
        y = Math.max(rect.top + 1, Math.min(y, rect.top + layout.height - layout.horizontalScrollbarHeight - 2));
    }
    wrapper.classList.add('monaco_editor_wrapper--hit_test');
    const target = ed.getTargetAtClientPoint(x, y);
    wrapper.classList.remove('monaco_editor_wrapper--hit_test');
    return target;
}

// The word (or the single other character) at a position; empty range when there is nothing there.
function wordRange(model: monaco.editor.ITextModel, pos: monaco.IPosition): monaco.Range {
    const word = model.getWordAtPosition(pos);
    if (word) return new monaco.Range(pos.lineNumber, word.startColumn, pos.lineNumber, word.endColumn);
    const line = model.getLineContent(pos.lineNumber);
    const column = Math.min(pos.column, line.length);
    if (column > 0 && line[column - 1].trim()) return new monaco.Range(pos.lineNumber, column, pos.lineNumber, column + 1);
    return new monaco.Range(pos.lineNumber, pos.column, pos.lineNumber, pos.column);
}

// Touch selection for the editor: a long press selects a word and shows drag handles and the actions pill.
// Monaco draws its own selection in a virtualized DOM, so the phone's native handles and menu cannot reach it.
export const TouchSelection = observer(function TouchSelection(props: {
    store: MonacoEditorStore;
    wrapperRef: MutableRefObject<HTMLDivElement | null>;
    overlayRef: MutableRefObject<HTMLDivElement | null>;
    isScrollbarDragRef: MutableRefObject<boolean>;
    onShownChange: (shown: boolean) => void;   // the handles are there
}) {
    const { store, wrapperRef, overlayRef, isScrollbarDragRef, onShownChange } = props;
    const [active, setActive] = React.useState(false);
    const [dragging, setDragging] = React.useState(false);   // finger down: no pill
    const [refused, setRefused] = React.useState(false);     // the browser did not give the clipboard
    const [, setRevision] = React.useState(0);
    const pillRef = React.useRef<HTMLDivElement>(null);
    const startRef = React.useRef<HTMLDivElement>(null);
    const endRef = React.useRef<HTMLDivElement>(null);
    const dragRef = React.useRef<Drag | null>(null);
    const scrollRafRef = React.useRef<number | null>(null);
    const activeRef = React.useRef(active);
    activeRef.current = active;

    const ed = store.codeEditor;
    const editable = store.diff ? store.diffModifiedEditable : !store.readOnly;
    const hidden = store.hidden;

    // Drops the selection and everything shown with it.
    const dismiss = React.useCallback(() => {
        if (!activeRef.current) return;
        activeRef.current = false;
        setActive(false);
        setRefused(false);
        const editor = store.codeEditor;
        const position = editor?.getPosition();
        if (editor && position) editor.setPosition(position);
    }, [store]);

    // ── Dragging (the long-pressed finger, or a handle) ──────────────────────
    const stopEdgeScroll = () => {
        if (scrollRafRef.current !== null) cancelAnimationFrame(scrollRafRef.current);
        scrollRafRef.current = null;
    };

    const extendTo = (point: Point) => {
        const editor = store.codeEditor, wrapper = wrapperRef.current, drag = dragRef.current;
        if (!editor || !wrapper || !drag) return;
        const pos = hitTest(editor, wrapper, { x: point.x - drag.grabX, y: point.y - drag.grabY }, true)?.position;
        if (!pos) return;
        const fixedStart = { lineNumber: drag.fixed.startLineNumber, column: drag.fixed.startColumn };
        const fixedEnd = { lineNumber: drag.fixed.endLineNumber, column: drag.fixed.endColumn };
        if (monaco.Position.isBefore(pos, fixedStart)) editor.setSelection(monaco.Selection.fromPositions(fixedEnd, pos));
        else if (monaco.Position.isBefore(fixedEnd, pos)) editor.setSelection(monaco.Selection.fromPositions(fixedStart, pos));
        // Inside the fixed range: the word of the long press stays; a handle's fixed range is one point, never collapsed onto.
        else if (!monaco.Range.isEmpty(drag.fixed)) editor.setSelection(monaco.Selection.fromPositions(fixedStart, fixedEnd));
    };

    const edgeScroll = (last: number) => (now: number) => {
        scrollRafRef.current = null;
        const editor = store.codeEditor, drag = dragRef.current;
        if (!editor || !drag) return;
        const rect = editor.getDomNode()!.getBoundingClientRect();
        const layout = editor.getLayoutInfo();
        const { x, y } = drag.point;
        const dirY = y < rect.top + EDGE_PX ? -1 : y > rect.bottom - EDGE_PX ? 1 : 0;
        const dirX = x < rect.left + layout.contentLeft + EDGE_PX ? -1 : x > rect.right - EDGE_PX ? 1 : 0;
        const step = Math.ceil((now - last) * EDGE_SPEED);
        const top = editor.getScrollTop(), left = editor.getScrollLeft();
        if (dirY) editor.setScrollTop(top + dirY * step, monaco.editor.ScrollType.Immediate);
        if (dirX) editor.setScrollLeft(left + dirX * step, monaco.editor.ScrollType.Immediate);
        if (editor.getScrollTop() !== top || editor.getScrollLeft() !== left) extendTo(drag.point);
        scrollRafRef.current = requestAnimationFrame(edgeScroll(now));
    };

    const moveDrag = (point: Point) => {
        const drag = dragRef.current;
        if (!drag) return;
        drag.point = point;
        extendTo(point);
        if (scrollRafRef.current === null) scrollRafRef.current = requestAnimationFrame(edgeScroll(performance.now()));
    };

    const endDrag = () => {
        dragRef.current = null;
        stopEdgeScroll();
        setDragging(false);
    };

    // ── Long press ───────────────────────────────────────────────────────────
    useInputEvent('long_press', (e) => {
        if (e.phase === 'change') {
            // The finger rests on the text it selected; a small jitter must not change the selection.
            const drag = dragRef.current;
            if (drag && Math.hypot(e.position.x - drag.point.x, e.position.y - drag.point.y) >= 1) moveDrag(e.position);
            return true;
        }
        if (e.phase !== 'start') { endDrag(); return true; }
        const editor = store.codeEditor, wrapper = wrapperRef.current;
        const model = editor?.getModel();
        if (!editor || !wrapper || !model || store.hidden || isScrollbarDragRef.current) return false;
        // Text, or the empty space after it; the gutter, CodeLens links and deleted-line blocks stay as they are.
        const target = hitTest(editor, wrapper, e.position, false);
        const onText = target?.type === monaco.editor.MouseTargetType.CONTENT_TEXT;
        if (!target?.position || (!onText && target.type !== monaco.editor.MouseTargetType.CONTENT_EMPTY)) return false;
        const pos = target.position;
        const range = onText ? wordRange(model, pos) : new monaco.Range(pos.lineNumber, pos.column, pos.lineNumber, pos.column);
        dragRef.current = { fixed: range, point: e.position, grabX: 0, grabY: 0 };
        setDragging(true);
        setRefused(false);
        setActive(true);
        activeRef.current = true;
        editor.setSelection(range);
        navigator.vibrate?.(10);
        return true;
    }, [store], { target: overlayRef });

    // A tap anywhere but the pill, the handles and the on-screen keyboard (its keys act on the selection) hides them.
    useInputEvent('tap', (e) => {
        const node = e.startTarget;
        if (!node || pillRef.current?.contains(node) || startRef.current?.contains(node) || endRef.current?.contains(node) || node.closest('.vkb')) return;
        dismiss();
    }, [dismiss]);

    // ── Handles ──────────────────────────────────────────────────────────────
    const handleDown = (which: 'start' | 'end') => (e: React.PointerEvent) => {
        const editor = store.codeEditor;
        const selection = editor?.getSelection();
        if (!editor || !selection || !e.isPrimary) return;
        e.preventDefault();
        e.currentTarget.setPointerCapture(e.pointerId);
        const moving = which === 'start' ? selection.getStartPosition() : selection.getEndPosition();
        const fixed = which === 'start' ? selection.getEndPosition() : selection.getStartPosition();
        const visible = editor.getScrolledVisiblePosition(moving);
        const rect = editor.getDomNode()!.getBoundingClientRect();
        if (!visible) return;
        // The finger is below the text it moves: keep that distance while dragging.
        dragRef.current = {
            fixed: monaco.Range.fromPositions(fixed),
            point: { x: e.clientX, y: e.clientY },
            grabX: e.clientX - (rect.left + visible.left),
            grabY: e.clientY - (rect.top + visible.top + visible.height / 2),
        };
        setDragging(true);
        setRefused(false);
    };
    const handleMove = (e: React.PointerEvent) => {
        if (dragRef.current && e.currentTarget.hasPointerCapture(e.pointerId)) moveDrag({ x: e.clientX, y: e.clientY });
    };

    // ── Follow the editor ────────────────────────────────────────────────────
    React.useEffect(() => {
        if (!ed || !active) return;
        const update = () => setRevision(r => r + 1);
        const close = () => { activeRef.current = false; setActive(false); setRefused(false); };
        let last = ed.getSelection();
        const subscriptions = [
            ed.onDidScrollChange(update),
            ed.onDidLayoutChange(update),
            ed.onDidContentSizeChange(update),
            ed.onDidChangeCursorSelection(e => {
                // A cursor that moved on its own (arrow keys) ends the selection.
                if (!dragRef.current && e.selection.isEmpty() && !last?.equalsSelection(e.selection)) close();
                last = e.selection;
                update();
            }),
            ed.onDidChangeModelContent(close),   // typing
            ed.onDidChangeModel(close),
        ];
        window.addEventListener('scroll', update, true);   // the page around the editor
        const viewport = window.visualViewport;
        viewport?.addEventListener('resize', update);
        viewport?.addEventListener('scroll', update);
        update();
        return () => {
            subscriptions.forEach(s => s.dispose());
            window.removeEventListener('scroll', update, true);
            viewport?.removeEventListener('resize', update);
            viewport?.removeEventListener('scroll', update);
        };
    }, [ed, active]);

    // Another editor, or this one hidden: nothing to show any more.
    React.useEffect(() => () => {
        dragRef.current = null;
        stopEdgeScroll();
        activeRef.current = false;
        setActive(false);
        setDragging(false);
    }, [ed, hidden]);

    const selection = active ? ed?.getSelection() : null;
    const layout = ((): Layout | null => {
        const wrapper = wrapperRef.current, dom = ed?.getDomNode();
        if (!ed || !selection || !wrapper || !dom) return null;
        const wrapperRect = wrapper.getBoundingClientRect();
        const rect = dom.getBoundingClientRect();
        const info = ed.getLayoutInfo();
        const box = (pos: monaco.IPosition): Box | null => {
            const v = ed.getScrolledVisiblePosition(pos);
            if (!v || v.top + v.height <= 0 || v.top >= info.height || v.left < info.contentLeft - 1 || v.left > info.width) return null;
            return { left: rect.left - wrapperRect.left + v.left, top: rect.top - wrapperRect.top + v.top, height: v.height };
        };
        return { start: box(selection.getStartPosition()), end: box(selection.getEndPosition()) };
    })();

    // Below the selection, else above its start, else above its end line; inside the visible part of the editor in any case.
    React.useLayoutEffect(() => {
        const pill = pillRef.current, dom = ed?.getDomNode();
        const current = ed?.getSelection();
        if (!pill || !ed || !dom || !current) return;
        const rect = dom.getBoundingClientRect();
        const start = ed.getScrolledVisiblePosition(current.getStartPosition());
        const end = ed.getScrolledVisiblePosition(current.getEndPosition());
        if (!start || !end) return;
        const view = window.visualViewport;
        const viewLeft = view?.offsetLeft ?? 0, viewTop = view?.offsetTop ?? 0;
        const top = Math.max(rect.top, viewTop);
        const bottom = Math.min(rect.bottom, viewTop + (view?.height ?? window.innerHeight));
        const startTop = rect.top + start.top, endBottom = rect.top + end.top + end.height;
        pill.style.visibility = endBottom <= top || startTop >= bottom ? 'hidden' : '';   // scrolled away
        const { width, height } = pill.getBoundingClientRect();
        let x = rect.left + end.left;
        let y = endBottom + (current.isEmpty() ? MARGIN_PX : HANDLES_GAP_PX);
        if (y + height > bottom) {
            const above = startTop - height - MARGIN_PX;
            if (above >= top) { y = above; x = rect.left + start.left; }
            else y = Math.min(bottom, rect.top + end.top) - height - MARGIN_PX;   // clear of the end handle
        }
        const viewWidth = view?.width ?? window.innerWidth;
        pill.style.left = `${viewLeft + Math.max(MARGIN_PX, Math.min(x - viewLeft - width / 2, viewWidth - width - MARGIN_PX))}px`;
        pill.style.top = `${Math.max(top + MARGIN_PX, y)}px`;
    });

    const shown = !!(ed && selection && layout && !hidden);
    React.useLayoutEffect(() => {
        if (!shown) return;
        onShownChange(true);
        return () => onShownChange(false);
    }, [shown]);

    if (!ed || !selection || !layout || hidden) return null;
    const empty = selection.isEmpty();

    const collapse = () => ed.setPosition(selection.getEndPosition());
    const close = () => { activeRef.current = false; setActive(false); setRefused(false); };
    const replaceSelection = (text: string) => {
        ed.pushUndoStop();
        ed.executeEdits(EDIT_SOURCE, [{ range: selection, text, forceMoveMarkers: true }],
            inverse => [monaco.Selection.fromPositions(inverse[0].range.getEndPosition())]);
        ed.pushUndoStop();
    };
    const selectedText = () => ed.getModel()!.getValueInRange(selection);
    const copy = () => {
        void writeClipboard(selectedText());
        collapse();
        close();
    };
    const cut = async () => {
        // Nothing is removed unless the text is safely on the clipboard.
        if (await writeClipboard(selectedText())) replaceSelection('');
        close();
    };
    const paste = async () => {
        let text: string;
        try { text = await navigator.clipboard.readText(); } catch { setRefused(true); return; }   // missing or denied
        if (ed.getModel() && text) replaceSelection(text);
        close();
    };
    const selectAll = () => ed.setSelection(ed.getModel()!.getFullModelRange());

    const handle = (which: 'start' | 'end') => {
        const box = layout[which];
        return (
            <div ref={which === 'start' ? startRef : endRef}
                 className={`monaco_touch_handle monaco_touch_handle--${which}`}
                 data-testid={`editor-handle-${which}`} data-suppress-tap-click
                 style={box && !empty ? { left: box.left, top: box.top + box.height } : { visibility: 'hidden' }}
                 onPointerDown={handleDown(which)} onPointerMove={handleMove}
                 onPointerUp={endDrag} onPointerCancel={endDrag} />
        );
    };

    return (
        <>
            {handle('start')}
            {handle('end')}
            {!dragging && (
                <SelectionPill ref={pillRef} testId="editor-edit-menu" note={refused ? t('editor_edit_paste_refused') : undefined} buttons={[
                    editable && !empty && { label: t('editor_edit_cut'), onClick: () => { void cut(); } },
                    !empty && { label: t('agent_selection_copy'), onClick: copy },
                    editable && { label: t('browser_edit_paste'), onClick: () => { void paste(); } },
                    { label: t('browser_edit_select_all'), onClick: selectAll },
                ]} />
            )}
        </>
    );
});
