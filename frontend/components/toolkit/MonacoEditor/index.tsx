import React, { useCallback, useEffect, useRef, useState } from 'react';
import * as monaco from 'monaco-editor';
import { container } from '@/utils/mobx';
import { setupMonacoThemeSync } from './theme';
import { VirtualKeyboard } from '@/components/toolkit/VirtualKeyboard';
import { isTouchDevice } from '@/utils/device';
import { SWIPE_GUARD_CLASS } from '@/utils/swipe';
import { MonacoEditorStore, LineDecoration, EditorContextMenuAction } from './store';
import { useEditorSetup } from './hooks/useEditorSetup';
import { useResizeObserver } from './hooks/useResizeObserver';
import { useInertiaScroll } from './hooks/useInertiaScroll';
import { useTapToCursor } from './hooks/useTapToCursor';
import { usePinchZoom } from './hooks/usePinchZoom';
import { useScrollbarDrag } from './hooks/useScrollbarDrag';
import { useVirtualKeyboard } from './hooks/useVirtualKeyboard';
import { useSuppressNativeMobileKeyboard } from './hooks/useSuppressNativeMobileKeyboard';
import { useContextMenu } from './hooks/useContextMenu';
import { useContextMenuActions } from './hooks/useContextMenuActions';
import { useMonacoSync } from './hooks/useMonacoSync';
import { useConflictLens } from './hooks/useConflictLens';
import { useConflictNavigator } from './hooks/useConflictNavigator';
import { TouchSelection } from './c.TouchSelection';
import { FollowScroller, FollowAdapter } from '@/components/toolkit/FollowScroller';
import { monacoScrollAdapter } from './scrollAdapter';
import './s.monaco_editor.css';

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

export type { EditorContextMenuAction } from './store';

export interface EditorModifier {
    icon: string;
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
    contextMenuActions?: EditorContextMenuAction[];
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
    const overlayRef = useRef<HTMLDivElement>(null);
    const vkbSpacerRef = useRef<HTMLDivElement>(null);
    const isScrollbarDragRef = useRef(false);
    const [touchSelecting, setTouchSelecting] = useState(false);
    const viewStateKeyRef = useRef<string | undefined>(store.viewStateKey);
    const scrollSyncKeyRef = useRef<string | undefined>(store.scrollSyncKey);

    useEditorSetup(containerRef, store, viewStateKeyRef, scrollSyncKeyRef);
    useResizeObserver(containerRef, wrapperRef, store);
    // With a mouse or touchpad the browser scrolls the code editor; touch devices and the diff scroll by our own code.
    const nativeScroll = !IS_TOUCH && !store.diff;
    const [scrollAdapter, setScrollAdapter] = useState<FollowAdapter | null>(null);
    useEffect(() => {
        // Declared after useEditorSetup, so the editor exists.
        if (nativeScroll) setScrollAdapter(monacoScrollAdapter(store.editor as monaco.editor.IStandaloneCodeEditor));
    }, []);
    useInertiaScroll(IS_TOUCH ? overlayRef : containerRef, store, IS_TOUCH, isScrollbarDragRef, nativeScroll);
    useScrollbarDrag(overlayRef, containerRef, store, IS_TOUCH, isScrollbarDragRef);
    useTapToCursor(overlayRef, store, IS_TOUCH);
    usePinchZoom(overlayRef, wrapperRef, store);
    useVirtualKeyboard(containerRef, overlayRef, store, IS_TOUCH);
    useSuppressNativeMobileKeyboard(containerRef, IS_TOUCH);
    useContextMenu(IS_TOUCH ? overlayRef : containerRef, store);
    useContextMenuActions(store);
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
                            >{mod.icon}</button>
                        ))}
                    </div>
                )}
                {nativeScroll ? <FollowScroller adapter={scrollAdapter}>{editorHost}</FollowScroller> : editorHost}
                {IS_TOUCH && <div ref={overlayRef} className="monaco_input_overlay" data-suppress-tap-click onContextMenu={e => e.preventDefault()} />}
                {IS_TOUCH && <div ref={vkbSpacerRef} />}
                {IS_TOUCH && <TouchSelection store={store} wrapperRef={wrapperRef} overlayRef={overlayRef} isScrollbarDragRef={isScrollbarDragRef} onShownChange={setTouchSelecting} />}
                {conflictCount > 0 && (
                    <div className="monaco_conflict_nav">
                        <button className="monaco_conflict_nav__btn" onClick={conflictPrev} title="Previous conflict">↑</button>
                        <button className="monaco_conflict_nav__btn" onClick={conflictNext} title="Next conflict">↓</button>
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
