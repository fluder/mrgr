import { useEffect, MutableRefObject } from 'react';
import * as monaco from 'monaco-editor';
import { autorun, reaction } from 'mobx';
import { appStore } from '@/app_store';
import { MonacoEditorStore, BASE_LINE_HEIGHT, BASE_FONT_SIZE } from '../store';
import { nextModelUri } from '../modelUri';


export function useMonacoSync(
    store: MonacoEditorStore,
    wrapperRef: MutableRefObject<HTMLDivElement | null>,
    viewStateKeyRef: MutableRefObject<string | undefined>,
    scrollSyncKeyRef: MutableRefObject<string | undefined>,
) {
    useEffect(() => {
        // Tracks the previous diffModifiedEditable so the autorun can detect when
        // readOnly is the ONLY thing that changed and skip the layout call.
        // (Calling diffEd.layout() when only readOnly changed triggers Monaco's
        // diff re-render, briefly flashing the original pane and showing empty space.)
        let prevDiffEditable: boolean | undefined = undefined;

        // Font options in their own autorun: pinch zoom changes fontSize on every step, and
        // re-running the main autorun for that would schedule two diffEd.layout() calls (a full
        // diff re-render) and compare the full model texts per step. An editor that is not on
        // screen (hidden, or its section is not the current one) is skipped; it picks up the
        // current size when this autorun re-runs as soon as it becomes visible.
        const fontDisposer = autorun(() => {
            const ed = store.editor;
            if (!ed) return;
            if (store.hidden || (store.scrollSyncSection && appStore.state.currentSection !== store.scrollSyncSection)) return;
            const lineHeight = Math.round(store.fontSize * (BASE_LINE_HEIGHT / BASE_FONT_SIZE));
            if (store.diff) {
                (ed as any).updateOptions({ fontSize: store.fontSize, lineHeight, wordWrap: store.wordWrap ? 'on' : 'off' });
            } else {
                (ed as monaco.editor.IStandaloneCodeEditor).updateOptions({ fontSize: store.fontSize, lineHeight });
            }
        });

        // Sticky scroll follows the account setting live (also while a draft is previewed in Settings).
        const stickyDisposer = autorun(() => {
            const ed = store.editor;
            const enabled = appStore.settings.editorStickyScroll;
            if (!ed) return;
            (ed as any).updateOptions({ stickyScroll: { enabled } });
        });

        // Single autorun that reconciles all store state → Monaco imperative API.
        // Runs immediately on creation (initial sync) and re-runs whenever any
        // accessed observable changes.
        const disposer = autorun(() => {
            const ed = store.editor;
            if (!ed) return;
            const isDiff = store.diff;

            if (isDiff) {
                const diffEd = ed as monaco.editor.IStandaloneDiffEditor;

                // fontSize/lineHeight/wordWrap are synced by the separate font autorun above,
                // so zoom steps don't re-run this one (layout + full model compare on every step).
                const editableChanged = prevDiffEditable !== undefined && store.diffModifiedEditable !== prevDiffEditable;
                prevDiffEditable = store.diffModifiedEditable;
                diffEd.getModifiedEditor().updateOptions({ readOnly: !store.diffModifiedEditable, domReadOnly: !store.diffModifiedEditable });

                // Trigger explicit layout on reveal (diff editor needs imperative sizing).
                // Skip when only readOnly changed — that doesn't affect editor dimensions,
                // and calling layout triggers a full diff re-render causing visual artifacts.
                if (!editableChanged && !store.hidden && wrapperRef.current) {
                    const { clientWidth: width, clientHeight: height } = wrapperRef.current;
                    requestAnimationFrame(() => diffEd.layout({ width, height }));
                }

                const prevKey = viewStateKeyRef.current;
                const keyChanged = prevKey !== store.viewStateKey;
                const existingModel = diffEd.getModel();

                if (existingModel && !store.valueReady) {
                    // New text (same file or another one) still loading: keep the current models and
                    // scroll; the key ref stays on the file whose text is shown, so the switch runs
                    // once the text is there.
                } else if (!keyChanged && existingModel) {
                    // Same file (also another overlay of it): update models in place and keep
                    // cursor / scroll across the replacement (Monaco clamps if the text is shorter).
                    const kept = diffEd.saveViewState();
                    if (existingModel.original.getValue() !== store.original) existingModel.original.setValue(store.original);
                    // When the right side is editable, only re-sync it when `modified` genuinely
                    // reloaded (a new diff) -- never on an incidental autorun, which would clobber
                    // the user's unsaved edits.
                    const modifiedReloaded = store.modified !== store._lastSyncedModified;
                    if ((!store.diffModifiedEditable || modifiedReloaded) && existingModel.modified.getValue() !== store.modified) {
                        existingModel.modified.setValue(store.modified);
                    }
                    store._lastSyncedModified = store.modified;
                    if (existingModel.original.getLanguageId() !== store.language) {
                        monaco.editor.setModelLanguage(existingModel.original, store.language);
                        monaco.editor.setModelLanguage(existingModel.modified, store.language);
                    }
                    if (kept) diffEd.restoreViewState(kept);
                    requestAnimationFrame(() => diffEd.layout());
                } else {
                    // Tab switch or initial load: save old state, replace models, restore new state.
                    if (keyChanged && prevKey) {
                        appStore.state.monacoViewStates.set(prevKey, diffEd.saveViewState());
                        const prevScrollSyncKey = scrollSyncKeyRef.current;
                        if (prevScrollSyncKey) {
                            appStore.state.monacoScrollTops.set(prevScrollSyncKey, diffEd.getModifiedEditor().getVisibleRanges()[0]?.startLineNumber ?? 1);
                        }
                    }
                    viewStateKeyRef.current = store.viewStateKey;
                    scrollSyncKeyRef.current = store.scrollSyncKey;
                    const origModel = monaco.editor.createModel(store.original, store.language, nextModelUri());
                    const modModel = monaco.editor.createModel(store.modified, store.language, nextModelUri());
                    diffEd.setModel({ original: origModel, modified: modModel });
                    store._lastSyncedModified = store.modified;
                    existingModel?.original.dispose();
                    existingModel?.modified.dispose();
                    requestAnimationFrame(() => diffEd.layout());
                    if (store.viewStateKey) {
                        const state = appStore.state.monacoViewStates.get(store.viewStateKey);
                        if (state) {
                            diffEd.restoreViewState(state as monaco.editor.IDiffEditorViewState);
                        } else if (store.scrollSyncKey) {
                            const syncLine = appStore.state.monacoScrollTops.get(store.scrollSyncKey);
                            if (syncLine !== undefined) {
                                requestAnimationFrame(() => {
                                    const modEd = diffEd.getModifiedEditor();
                                    modEd.setScrollTop(modEd.getTopForLineNumber(syncLine));
                                });
                            }
                        }
                    }
                }
            } else {
                const stdEd = ed as monaco.editor.IStandaloneCodeEditor;
                let keyChangedNow = false;

                stdEd.updateOptions({
                    readOnly: store.readOnly,
                    domReadOnly: store.readOnly,
                    wordWrap: store.wordWrap ? 'on' : 'off',
                });

                const model = stdEd.getModel();
                if (model && model.getLanguageId() !== store.language) {
                    monaco.editor.setModelLanguage(model, store.language);
                }

                // Value & view state — must happen before scrollToLine so setValue()
                // doesn't reset the scroll position we are about to apply.
                // viewStateKeyRef names the file whose text the editor holds. While the new
                // text is still loading, the editor keeps the current text and ref (it is hidden
                // under the spinner); the switch to the new file runs once the text is there, so
                // the new file's saved position is restored onto its real text.
                if (store.valueReady) {
                    const prevKey = viewStateKeyRef.current;
                    const keyChanged = prevKey !== store.viewStateKey;
                    if (keyChanged && prevKey) {
                        appStore.state.monacoViewStates.set(prevKey, stdEd.saveViewState());
                        const prevScrollSyncKey = scrollSyncKeyRef.current;
                        if (prevScrollSyncKey) {
                            appStore.state.monacoScrollTops.set(prevScrollSyncKey, stdEd.getVisibleRanges()[0]?.startLineNumber ?? 1);
                        }
                    }
                    viewStateKeyRef.current = store.viewStateKey;
                    scrollSyncKeyRef.current = store.scrollSyncKey;

                    // Same key, new text (e.g. another overlay of the same file): keep cursor and
                    // scroll across the replacement (Monaco clamps them to the new text).
                    if (stdEd.getValue() !== store.value) {
                        const kept = keyChanged ? null : stdEd.saveViewState();
                        stdEd.setValue(store.value);
                        if (kept) stdEd.restoreViewState(kept);
                    }
                    keyChangedNow = keyChanged;
                }

                // Decorations — always re-apply to handle both decorationRanges changes
                // and the implicit clear that editor.setValue() performs.
                store.decorationsCollection?.set(
                    store.decorationRanges.flatMap(r =>
                        Array.from({ length: r.endLine - r.startLine + 1 }, (_, i) => ({
                            range: new monaco.Range(r.startLine + i, 1, r.startLine + i, 1),
                            options: {
                                isWholeLine: true,
                                className: `monaco_line_bg--${r.type}`,
                                linesDecorationsClassName: `monaco_line_bar--${r.type}`,
                            },
                        }))
                    )
                );

                // Restore view state for the incoming tab after value is set.
                if (store.viewStateKey && keyChangedNow) {
                    const state = appStore.state.monacoViewStates.get(store.viewStateKey);
                    if (state) {
                        stdEd.restoreViewState(state as monaco.editor.ICodeEditorViewState);
                    } else {
                        // First visit of this file: the editor still holds the previous file's
                        // scroll, so start at the file's shared top line or at the top.
                        const syncLine = store.scrollSyncKey ? appStore.state.monacoScrollTops.get(store.scrollSyncKey) : undefined;
                        stdEd.setScrollTop(syncLine !== undefined ? stdEd.getTopForLineNumber(syncLine) : 0);
                    }
                }

                // Scroll to line — runs after value sync so setValue() can't reset our position.
                if (store.scrollToLine && store.value && store.valueReady) {
                    const line = store.scrollToLine;
                    stdEd.revealLineInCenter(line);
                    // Select the whole line so the target of the jump is clearly visible.
                    const model = stdEd.getModel();
                    stdEd.setSelection(new monaco.Range(line, 1, line, model ? model.getLineMaxColumn(line) : 1));
                    stdEd.focus();
                    store.onScrollToLineDone();
                }
            }
        });

        // Save scroll position when leaving this section; restore when entering it.
        const sectionDisposer = reaction(
            () => appStore.state.currentSection,
            (newSection, oldSection) => {
                if (!store.scrollSyncSection) return;
                const ed = store.editor;
                if (!ed) return;
                const syncKey = scrollSyncKeyRef.current;
                if (!syncKey) return;

                if (oldSection === store.scrollSyncSection) {
                    const syncLine = store.diff
                        ? (ed as monaco.editor.IStandaloneDiffEditor).getModifiedEditor().getVisibleRanges()[0]?.startLineNumber ?? 1
                        : (ed as monaco.editor.IStandaloneCodeEditor).getVisibleRanges()[0]?.startLineNumber ?? 1;
                    appStore.state.monacoScrollTops.set(syncKey, syncLine);
                } else if (newSection === store.scrollSyncSection) {
                    // Defer the read until after all synchronous reactions have fired,
                    // so the other section's save always completes before we restore.
                    const syncKeyCapture = syncKey;
                    requestAnimationFrame(() => {
                        const syncLine = appStore.state.monacoScrollTops.get(syncKeyCapture);
                        if (syncLine !== undefined) {
                            if (store.diff) {
                                const modEd = (ed as monaco.editor.IStandaloneDiffEditor).getModifiedEditor();
                                modEd.setScrollTop(modEd.getTopForLineNumber(syncLine));
                            } else {
                                const stdEd = ed as monaco.editor.IStandaloneCodeEditor;
                                stdEd.setScrollTop(stdEd.getTopForLineNumber(syncLine));
                            }
                        }
                    });
                }
            }
        );

        return () => {
            fontDisposer();
            stickyDisposer();
            disposer();
            sectionDisposer();
        };
    }, []);
}
