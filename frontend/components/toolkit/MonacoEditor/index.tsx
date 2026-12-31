import React, { useCallback, useEffect, useRef, useState } from 'react';
import * as monaco from 'monaco-editor';
import { container } from '@/utils/mobx';
import { setupMonacoThemeSync } from './theme';
import { VirtualKeyboard } from '@/components/toolkit/VirtualKeyboard';
import { isTouchDevice } from '@/utils/device';
import { SWIPE_GUARD_CLASS } from '@/utils/swipe';
import { MonacoEditorStore, LineDecoration } from './store';
import { useEditorSetup } from './hooks/useEditorSetup';
import { useResizeObserver } from './hooks/useResizeObserver';
import { useTapToCursor } from './hooks/useTapToCursor';
import { usePinchZoom } from './hooks/usePinchZoom';
import { useScrollbarDrag } from './hooks/useScrollbarDrag';
import { useVirtualKeyboard } from './hooks/useVirtualKeyboard';
import { useSuppressNativeMobileKeyboard } from './hooks/useSuppressNativeMobileKeyboard';
import { useContextMenu } from './hooks/useContextMenu';
import { useMonacoSync } from './hooks/useMonacoSync';
import { useConflictLens } from './hooks/useConflictLens';
import { useConflictNavigator } from './hooks/useConflictNavigator';
import { useInputManager } from '@/components/toolkit/InputProvider';
import { EDITOR_WIDGETS } from './widgets';
import { TouchSelection } from './c.TouchSelection';
import { FollowScroller, FollowAdapter } from '@/components/toolkit/FollowScroller';
import { monacoScrollAdapter } from './scrollAdapter';
import './s.monaco_editor.css';
import { Icon, IconName } from "@/components/toolkit/Icon";

const IS_TOUCH = isTouchDevice();

setupMonacoThemeSync();

// The bundled typings mark the namespace deprecated and empty; the runtime still provides it.
const tsLanguage = (monaco.languages as unknown as { typescript: any }).typescript;

const jsxCompilerOptions = {
    jsx: tsLanguage.JsxEmit.React,
    allowJs: true,
};
tsLanguage.typescriptDefaults.setCompilerOptions({
    ...tsLanguage.typescriptDefaults.getCompilerOptions(),
    ...jsxCompilerOptions,
});
tsLanguage.javascriptDefaults.setCompilerOptions({
    ...tsLanguage.javascriptDefaults.getCompilerOptions(),
    ...jsxCompilerOptions,
});
// The worker only knows the single open file (no tsconfig paths, node_modules or sibling files),
// so semantic checks would flag every import and JSX element. Keep syntax errors only.
const syntaxOnlyDiagnostics = { noSemanticValidation: true, noSyntaxValidation: false };
tsLanguage.typescriptDefaults.setDiagnosticsOptions({
    ...tsLanguage.typescriptDefaults.getDiagnosticsOptions(),
    ...syntaxOnlyDiagnostics,
});
tsLanguage.javascriptDefaults.setDiagnosticsOptions({
    ...tsLanguage.javascriptDefaults.getDiagnosticsOptions(),
    ...syntaxOnlyDiagnostics,
});

export interface EditorModifier {
    icon: IconName;
    title: string;
    active?: boolean;
    onClick: () => void;
}


export const MonacoEditor = container((props: {
    store: MonacoEditorStore;
    // standard mode
    value?: string;
    readOnly?: boolean;
    onChange?: (value: string) => void;
    decorationRanges?: LineDecoration[];
    scrollToLine?: number | null;
    onScrollToLineDone?: () => void;
    onCtrlClickSymbol?: (symbol: string, line: number, col: number) => void;
    // merge-conflict CodeLens (standard mode): fetch regions for the open file and save after a resolution
    enableConflictLens?: boolean;
    getConflicts?: (() => any[]) | null;
    saveNow?: () => void;
    stashConflict?: boolean;
    // diff mode
    diff?: boolean;
    original?: string;
    modified?: string;
    diffModifiedEditable?: boolean;  // make the right (modified) side editable
    // shared
    language?: string;
    viewStateKey?: string;
    valueReady?: boolean;
    disableContextMenu?: boolean;
    disableSelection?: boolean;
    fontSize?: number;
    onFontSizeChange?: (size: number) => void;
    hidden?: boolean;
    wordWrap?: boolean;
    modifiers?: EditorModifier[];
    scrollSyncKey?: string;
    scrollSyncSection?: "code" | "review";
}) => {
    const store = props.store;
    const containerRef = useRef<HTMLDivElement>(null);
    const wrapperRef = useRef<HTMLDivElement>(null);
    const vkbSpacerRef = useRef<HTMLDivElement>(null);
    const isScrollbarDragRef = useRef(false);
    const [touchSelecting, setTouchSelecting] = useState(false);
    const viewStateKeyRef = useRef<string | undefined>(store.viewStateKey);
    const scrollSyncKeyRef = useRef<string | undefined>(store.scrollSyncKey);

    useEditorSetup(containerRef, store, viewStateKeyRef, scrollSyncKeyRef);
    useResizeObserver(containerRef, wrapperRef, store);
    // The browser scrolls the editor (FollowScroller). On touch devices its scroller also gets the fingers, and the
    // editor's own gestures listen there.
    const [scrollAdapter, setScrollAdapter] = useState<FollowAdapter | null>(null);
    const scrollerRef = useRef<HTMLDivElement>(null);
    useEffect(() => {
        // Declared after useEditorSetup, so the editor exists.
        if (store.diff) {
            // The right side scrolls, Monaco keeps the left side in step with it.
            const diffEditor = store.editor as monaco.editor.IStandaloneDiffEditor;
            setScrollAdapter(monacoScrollAdapter(diffEditor.getModifiedEditor(), [diffEditor.getOriginalEditor()]));
        } else {
            setScrollAdapter(monacoScrollAdapter(store.editor as monaco.editor.IStandaloneCodeEditor));
        }
    }, []);
    useScrollbarDrag(scrollerRef, containerRef, store, IS_TOUCH, isScrollbarDragRef);
    useTapToCursor(scrollerRef, store, IS_TOUCH);
    usePinchZoom(scrollerRef, wrapperRef, store);
    useVirtualKeyboard(containerRef, scrollerRef, store, IS_TOUCH);
    useSuppressNativeMobileKeyboard(containerRef, IS_TOUCH);
    useContextMenu(IS_TOUCH ? scrollerRef : containerRef, store);
    const inputManager = useInputManager();
    useEffect(() => {
        if (!IS_TOUCH) return;
        // A long press selects and drags: the browser must not pan then.
        return inputManager?.blockPanDuringLongPress(scrollerRef.current!);
    }, []);
    useMonacoSync(store, wrapperRef, viewStateKeyRef, scrollSyncKeyRef);
    useConflictLens(store);
    const { count: conflictCount, goNext: conflictNext, goPrev: conflictPrev } = useConflictNavigator(store);

    const handleVkbHeightChange = useCallback((height: number) => {
        if (vkbSpacerRef.current) {
            vkbSpacerRef.current.style.height = `${height}px`;
        }
        if (store.diff && containerRef.current) {
            // Diff editor needs explicit dimensions — read from containerRef after spacer resize.
            const { clientWidth: w, clientHeight: h } = containerRef.current;
            (store.editor as monaco.editor.IStandaloneDiffEditor | null)?.layout({ width: w, height: h });
        } else {
            (store.editor as any)?.layout();
        }
    }, []);

    const editorHost = <div ref={containerRef} className={`monaco_editor${store.disableSelection ? ' monaco_editor--no_select' : ''}`} />;

    return (
        <>
            <div ref={wrapperRef} className={`monaco_editor_wrapper ${SWIPE_GUARD_CLASS}${IS_TOUCH ? ' monaco_editor_wrapper--touch' : ''}${touchSelecting ? ' monaco_editor_wrapper--touch_selection' : ''}${store.vkbBarClosed ? ' monaco_editor_wrapper--vkb_closed' : ''}`} style={store.hidden ? { opacity: 0, pointerEvents: 'none' } : undefined}>
                {props.modifiers && props.modifiers.length > 0 && (
                    <div className="monaco_editor__modifiers">
                        {props.modifiers.map((mod, i) => (
                            <button
                                key={i}
                                className={`monaco_editor__modifier_btn${mod.active ? ' monaco_editor__modifier_btn--active' : ''}`}
                                title={mod.title}
                                onClick={mod.onClick}
                            ><Icon name={mod.icon} line /></button>
                        ))}
                    </div>
                )}
                <FollowScroller adapter={scrollAdapter} touchRef={IS_TOUCH ? scrollerRef : undefined} clickable={IS_TOUCH ? EDITOR_WIDGETS : undefined}>
                    {editorHost}
                    {/* A finger on a scrollbar drags it (useScrollbarDrag) instead of panning. */}
                    {IS_TOUCH && <div className={`monaco_scrollbar_strip monaco_scrollbar_strip--vertical${store.diff ? ' monaco_scrollbar_strip--diff' : ''}`} />}
                    {IS_TOUCH && <div className="monaco_scrollbar_strip monaco_scrollbar_strip--horizontal" />}
                </FollowScroller>
                {IS_TOUCH && <div ref={vkbSpacerRef} />}
                {IS_TOUCH && <TouchSelection store={store} wrapperRef={wrapperRef} overlayRef={scrollerRef} isScrollbarDragRef={isScrollbarDragRef} onShownChange={setTouchSelecting} />}
                {conflictCount > 0 && (
                    <div className="monaco_conflict_nav">
                        <button className="monaco_conflict_nav__btn" onClick={conflictPrev} title="Previous conflict"><Icon name="arrow-up" line /></button>
                        <button className="monaco_conflict_nav__btn" onClick={conflictNext} title="Next conflict"><Icon name="arrow-down" line /></button>
                        <span className="monaco_conflict_nav__count">
                            {conflictCount} {conflictCount === 1 ? 'conflict' : 'conflicts'}
                        </span>
                    </div>
                )}
            </div>
            {!store.hidden && IS_TOUCH && (
                <VirtualKeyboard
                    visible={store.vkbVisible}
                    collapsed={store.vkbCollapsed}
                    initialCollapsed
                    disableAutoClose
                    enableSplitter
                    onKey={store.handleVkbKey}
                    onHeightChange={handleVkbHeightChange}
                    onVisibilityChange={store.applyVkbVisible}
                    onCollapsedChange={store.applyVkbCollapsed}
                />
            )}
        </>
    );
}, MonacoEditorStore);
