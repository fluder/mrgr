import { useEffect, MutableRefObject } from 'react';
import * as monaco from 'monaco-editor';
import { appStore } from '@/app_store';
import { MonacoEditorStore, BASE_FONT_SIZE, BASE_LINE_HEIGHT } from '../store';
import { nextModelUri } from '../modelUri';
import { isTouchDevice } from '@/utils/device';
import { pingScroll, release } from '@/utils/scroll_activity';


export function useEditorSetup(
    containerRef: MutableRefObject<HTMLDivElement | null>,
    store: MonacoEditorStore,
    viewStateKeyRef: MutableRefObject<string | undefined>,
    scrollSyncKeyRef: MutableRefObject<string | undefined>,
) {
    useEffect(() => {
        if (!containerRef.current) return;
        const isDiff = store.diff;

        const commonOptions: monaco.editor.IEditorOptions = {
            fontSize: store.fontSize,
            fontFamily: '"JetBrains Mono", "Fira Code", "Cascadia Code", Menlo, monospace',
            fontLigatures: true,
            lineHeight: Math.round(store.fontSize * (BASE_LINE_HEIGHT / BASE_FONT_SIZE)),
            minimap: { enabled: false },
            scrollBeyondLastLine: false,
            scrollbar: {
                verticalScrollbarSize: isDiff ? 8 : 16,
                horizontalScrollbarSize: 16,
            },
            overviewRulerLanes: 0,
            overviewRulerBorder: false,
            padding: { top: 8, bottom: isTouchDevice() ? 48 : 8 },  // touch: the last line scrolls above the @ button
            editContext: false,
            wordWrap: store.wordWrap ? 'on' : 'off',
            stickyScroll: { enabled: appStore.settings.editorStickyScroll },
        };

        // Touch screens are narrow: drop the unused breakpoint and folding columns and shrink
        // the line number and decoration columns. The decoration column is also the gap before the code:
        // 9px is about a third of the desktop gap (10px decorations + 16px folding column).
        if (isTouchDevice()) {
            commonOptions.glyphMargin = false;
            commonOptions.folding = false;
            commonOptions.lineNumbersMinChars = 3;
            commonOptions.lineDecorationsWidth = 9;
        }

        let editor: monaco.editor.IStandaloneCodeEditor | monaco.editor.IStandaloneDiffEditor;

        if (isDiff) {
            const diffEditor = monaco.editor.createDiffEditor(containerRef.current, {
                ...commonOptions,
                contextmenu: !store.disableContextMenu,
                renderSideBySide: false,
                // The hunk gutter (Revert Block icon) reserves a 35px empty column left of the line numbers.
                renderGutterMenu: false,
                readOnly: !store.diffModifiedEditable,  // right side editable only when opted in; left stays read-only
                domReadOnly: !store.diffModifiedEditable,
                originalEditable: false,
                renderLineHighlight: 'none',
                codeLens: true,  // diff editor defaults this to false; needed for the merge-conflict lens
                diffCodeLens: true
            });
            const originalModel = monaco.editor.createModel(store.original, store.language, nextModelUri());
            const modifiedModel = monaco.editor.createModel(store.modified, store.language, nextModelUri());
            diffEditor.setModel({ original: originalModel, modified: modifiedModel });
            store._lastSyncedModified = store.modified;
            diffEditor.getModifiedEditor().onDidChangeModelContent((event) => {
                // Skip flush events (programmatic setValue) — those come from useMonacoSync
                // syncing diffContents and must not populate editedModified, which would
                // shadow diffContents and prevent future diff reloads from being visible.
                if (store.diffModifiedEditable && !event.isFlush) store.onChange?.(diffEditor.getModifiedEditor().getValue());
            });
            // Touch: the inline diff puts the old numbers right against the new ones, so keep one
            // blank character before the new ones. Checked again after a configuration change, because
            // the diff editor writes its own options back over the modified editor.
            if (isTouchDevice()) {
                const modified = diffEditor.getModifiedEditor();
                const spaceLineNumbers = () => {
                    const chars = Math.max(3, String(modified.getModel()?.getLineCount() ?? 0).length + 1);
                    if (modified.getOption(monaco.editor.EditorOption.lineNumbersMinChars) !== chars) {
                        modified.updateOptions({ lineNumbersMinChars: chars });
                    }
                };
                spaceLineNumbers();
                modified.onDidChangeModel(spaceLineNumbers);
                modified.onDidChangeModelContent(spaceLineNumbers);
                modified.onDidChangeConfiguration(spaceLineNumbers);
            }
            editor = diffEditor;
        } else {
            const stdModel = monaco.editor.createModel(store.value, store.language, nextModelUri());
            const stdEditor = monaco.editor.create(containerRef.current, {
                ...commonOptions,
                model: stdModel,
                readOnly: store.readOnly,
                domReadOnly: store.readOnly,
                contextmenu: !store.disableContextMenu,
                renderLineHighlight: 'line',
                hideCursorInOverviewRuler: true,
            });
            stdEditor.onDidChangeModelContent(() => {
                store.onChange?.(stdEditor.getValue());
            });
            stdEditor.onMouseDown((e) => {
                if (!e.event.ctrlKey && !e.event.metaKey) return;
                if (e.target.type !== monaco.editor.MouseTargetType.CONTENT_TEXT) return;
                const pos = e.target.position;
                if (!pos) return;
                const model = stdEditor.getModel();
                if (!model) return;
                const word = model.getWordAtPosition(pos);
                if (!word) return;
                store.onCtrlClickSymbol(word.word, pos.lineNumber, pos.column);
            });
            editor = stdEditor;
        }

        // Any scroll of the editor (wheel, touch, inertia, scrollbar drag) pauses applying pushed updates.
        const scrollEditor = isDiff
            ? (editor as monaco.editor.IStandaloneDiffEditor).getModifiedEditor()
            : (editor as monaco.editor.IStandaloneCodeEditor);
        const scrollSource = {};
        const scrollListener = scrollEditor.onDidScrollChange(e => {
            if (e.scrollTopChanged || e.scrollLeftChanged) pingScroll(scrollSource);
        });

        store.attachEditorInstance(editor);

        if (store.viewStateKey) {
            const state = appStore.state.monacoViewStates.get(store.viewStateKey);
            if (state) (editor as any).restoreViewState(state);
        }

        return () => {
            scrollListener.dispose();
            release(scrollSource);
            if (viewStateKeyRef.current) {
                appStore.state.monacoViewStates.set(viewStateKeyRef.current, (editor as any).saveViewState());
            }
            if (scrollSyncKeyRef.current) {
                const syncLine = isDiff
                    ? (editor as monaco.editor.IStandaloneDiffEditor).getModifiedEditor().getVisibleRanges()[0]?.startLineNumber ?? 1
                    : (editor as monaco.editor.IStandaloneCodeEditor).getVisibleRanges()[0]?.startLineNumber ?? 1;
                appStore.state.monacoScrollTops.set(scrollSyncKeyRef.current, syncLine);
            }
            if (isDiff) {
                const diffEd = editor as monaco.editor.IStandaloneDiffEditor;
                const models = diffEd.getModel();
                diffEd.setModel(null);
                editor.dispose();
                models?.original.dispose();
                models?.modified.dispose();
            } else {
                const model = (editor as monaco.editor.IStandaloneCodeEditor).getModel();
                editor.dispose();
                model?.dispose();
            }
            store.attachEditorInstance(null);
        };
    }, []);
}
