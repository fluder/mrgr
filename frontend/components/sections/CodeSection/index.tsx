import React, { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useAction } from "@/components/toolkit/InputProvider";
import { useKeyboardOverlap } from "@/components/toolkit/VirtualKeyboard/overlay";
import { runInAction } from "mobx";
import { container } from "@/utils/mobx";
import { Tabs } from "@/components/toolkit/Tabs";
import { FileBrowser } from "@/components/FileBrowser";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { Clickable } from "@/components/toolkit/Clickable";
import { NavigationBar } from "@/components/toolkit/NavigationBar";
import { CodeSectionStore } from "./store";
import type { LineDecoration } from "@/components/toolkit/MonacoEditor/store";

const NO_DECORATIONS: LineDecoration[] = [];
import type { EditorModifier, EditorContextMenuAction } from "@/components/toolkit/MonacoEditor";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import { mdToHtml } from "@/utils/markdown";
import { OverlaySelect } from "@/components/OverlaySelect";
import { BranchSelect } from "@/components/BranchSelect";
import { SearchPane } from "./c.SearchPane";
import { FileContextMenuDialogs } from "./c.FileContextMenuDialogs";
import { TechDebtDialog } from "@/components/TechDebtDialog";
import { TechDebtPane } from "@/components/TechDebtPane";
import { activeTechDebt } from "@/app_store/tech_debt";
import { CodeSectionLayout } from "./c.CodeSectionLayout";
import { PumlPreview } from "@/components/toolkit/PumlPreview";
import { MdPreview } from "@/components/toolkit/MdPreview";
import { MdModeToggle } from "@/components/toolkit/MdModeToggle";
import { VaultBrowser } from "@/components/VaultBrowser";
import { ImagePreview } from "@/components/toolkit/ImagePreview";
import * as monaco from "monaco-editor";
import { useFindWidgetBottom } from "@/components/toolkit/FindWidgetOffset";
import { CollapseAllButton } from "@/components/toolkit/CollapseAllButton";
import "./s.code_section.css";

const MilkdownEditor = lazy(() => import("@/components/toolkit/MilkdownEditor").then(m => ({ default: m.MilkdownEditor })));
const MonacoEditor = lazy(() => import("@/components/toolkit/MonacoEditor").then(m => ({ default: m.MonacoEditor })));

export const CodeSection = container((props: {
    store: CodeSectionStore;
}) => {
    const store = props.store;

    const isDirty = store.isFileDirty(store.activeTabPath);
    const find = useFindWidgetBottom();
    const floatClass = "code_section__float" + (find.bottom ? " code_section__float--find" : "");
    const isSaving = store.activeTabPath ? store.savingPaths.has(store.activeTabPath) : false;

    const editorModifiers: EditorModifier[] = [
        {
            icon: '▋',
            title: store.showDecorations ? 'Hide change highlights' : 'Show change highlights',
            active: store.showDecorations,
            onClick: () => store.setShowDecorations(!store.showDecorations),
        },
        {
            icon: '↵',
            title: store.wordWrap ? 'Disable word wrap' : 'Enable word wrap',
            active: store.wordWrap,
            onClick: () => store.setWordWrap(!store.wordWrap),
        },
    ];

    const editorContextMenuActions: EditorContextMenuAction[] = store.canAddTechDebt ? [
        {
            id: "add-tech-debt",
            label: t("tech_debt_add_title"),
            run: (line: number) => { if (store.activeRelativePath) store.techDebtDialogStore.open(store.activeRelativePath, line); },
        },
    ] : [];

    const collapseRef = React.useRef<(() => void) | null>(null);

    useAction('codesection', 'close-tab',        () => { if (store.activeTabPath) store.closeTab(store.activeTabPath); }, [store]);
    useAction('codesection', 'prev-tab',         () => store.navigateTab(-1), [store]);
    useAction('codesection', 'next-tab',         () => store.navigateTab(1), [store]);
    useAction('codesection', 'move-tab-left',    () => store.moveActiveTab(-1), [store]);
    useAction('codesection', 'move-tab-right',   () => store.moveActiveTab(1), [store]);
    useAction('codesection', 'collapse-tree',    () => collapseRef.current?.(), []);
    useAction('codesection', 'close-other-tabs', () => store.closeAllTabsExceptActive(), [store]);
    useAction('codesection', 'save-file',        () => { if (store.activeTabPath) store.saveFile(store.activeTabPath); }, [store]);

    // Ctrl+Shift+F etc. prefill the search with the editor selection.
    useEffect(() => {
        appStore.state.searchSelectionProvider = () => store.selectionAsQuery();
        return () => { appStore.state.searchSelectionProvider = null; };
    }, [store]);

    // On mobile the editor and explorer are in an accordion — only one pane is visible at a time.
    // When the global search overlay opens, force the accordion to the sidebar pane (index 0)
    // so the SearchPane is actually visible. Without this the user could trigger search while
    // the editor pane is open and see nothing happen.
    useEffect(() => {
        if (appStore.state.isSearchOpen && store.isMobile) {
            runInAction(() => { store.mobileAccordionIndex = 0; });
        }
    }, [appStore.state.isSearchOpen, store.isMobile]);

    const handleExplorerCollapse = useCallback(() => {
        collapseRef.current?.();
    }, []);

    const handleFileContextMenu = useCallback((path: string, isDir: boolean, x: number, y: number, loadedItemCount?: number | null) => {
        // Vault tree is <vault>/files/... and <vault>/keys/<key>: the vault dir and its
        // files/keys dirs are fixed structure (no rename/delete), nothing can be created
        // at the root (FileBrowser reports a background click as path "/") or directly in
        // a vault dir, and key names can't contain "/" (no folders in keys/).
        const depth = path.split("/").filter(Boolean).length;
        const vaultStructural = appStore.state.vaultMode && isDir && depth <= 2;
        if (appStore.state.vaultMode && isDir && depth <= 1) return;
        const inVaultKeys = appStore.state.vaultMode && path.split("/")[1] === "keys";
        // An overlay (delivery / change) is read-only: no create / rename / delete there.
        const readOnly = store.overlayActive && !appStore.state.vaultMode;
        const items = readOnly ? [] : [
            ...(isDir && !inVaultKeys ? [{ title: t("file_create_folder_title"), value: "create_folder" }] : []),
            ...(isDir ? [{ title: t("file_create_file_title"), value: "create_file" }] : []),
            ...(depth > 0 && !vaultStructural ? [{ title: t("file_rename_title"), value: "rename" }] : []),
            // Folders can't be deleted in the vault (not supported there).
            ...(!isDir || (depth > 0 && !appStore.state.vaultMode) ? [{ title: t("file_delete_btn"), value: "delete" }] : []),
        ];
        if (!isDir) {
            items.unshift(
                ...(appStore.state.vaultMode ? [] : [{ title: t("file_add_to_context"), value: "add_to_context" }]),
                { title: t("file_download"), value: "download" },
            );
        }
        if (items.length === 0) return;
        store.contextMenuStore.show(x, y, items, (value: string) => {
            const parentPath = isDir ? path : path.split("/").slice(0, -1).join("/");
            if (value === "rename") store.openRenameDialog(path);
            else if (value === "delete") {
                if (isDir) store.openDeleteFolderDialog(path, loadedItemCount ?? null);
                else store.deleteConfirmPath = path;
            }
            else if (value === "add_to_context") { appStore.state.addContextFile(path); }
            else if (value === "download") { void store.downloadFile(path); }
            else if (value === "create_folder") { store.openCreateFolderDialog(parentPath); }
            else if (value === "create_file") { store.openCreateFileDialog(parentPath); }
        }, path);
    }, [store]);

    const handleBackgroundContextMenu = useCallback((x: number, y: number) => {
        // The vault root only lists vaults; nothing can be created there; an overlay is read-only.
        if (appStore.state.vaultMode || store.overlayActive) return;
        const items = [
            { title: t("file_create_folder_title"), value: "create_folder" },
            { title: t("file_create_file_title"), value: "create_file" },
        ];
        store.contextMenuStore.show(x, y, items, (value: string) => {
            const rootPath = store.fileBrowserRootPath;
            if (value === "create_folder") store.openCreateFolderDialog(rootPath);
            else if (value === "create_file") store.openCreateFileDialog(rootPath);
        });
    }, [store]);

    // "Tech debt" picked in BranchSelect: the explorer lists tech debt instead of the file tree.
    const techDebt = appStore.state.techDebtMode && !appStore.state.vaultMode ? activeTechDebt() : null;

    // Pane content shared between Split (desktop) and Accordion (mobile)
    const leftPane = (
        <div className="code_section__pane code_section__pane--sidebar">
            {appStore.state.isSearchOpen ? (
                <SearchPane onClose={() => appStore.state.closeSearch()} />
            ) : (
                <>
                    {!store.isMobile && (
                        <div className="code_section__pane_label">
                            <BranchSelect enableTechDebt />
                            <CollapseAllButton title={t("code_collapse_tree")} onClick={handleExplorerCollapse} />
                        </div>
                    )}
                    {store.isMobile && store.isLandscape && (
                        <div className="branch_select_row">
                            <BranchSelect enableTechDebt />
                        </div>
                    )}
                    {store.isMerging && (
                        <div className="code_section__merge_banner" role="status" title={t("review_merge_in_progress_banner")}>
                            ⚠ {t("code_merge_in_progress")}
                        </div>
                    )}
                    {techDebt ? (
                        <TechDebtPane
                            techDebt={techDebt}
                            onOpen={(file: string, line: number) => appStore.state.setActiveFilePath(file, line > 0 ? line : 1)}
                            onEdit={item => store.techDebtDialogStore.openEdit(item)}
                        />
                    ) : (<>
                        {store.overlayActive && !appStore.state.vaultMode && (
                            <Clickable onClick={() => appStore.overlay.reset()}>
                                <div className="code_section__overlay_banner" role="status" title={t("overlay_banner_hint")}>
                                    {t(appStore.overlay.isWithdrawn ? "overlay_banner_withdrawn" : "overlay_banner").replace("{name}", appStore.overlay.name ?? "")}
                                </div>
                            </Clickable>
                        )}
                        {appStore.state.vaultMode ? (
                            <VaultBrowser
                                activePath={store.activeTabPath}
                                onOpen={(path, isDir) => { if (!isDir) store.openFile(path); }}
                                onContextMenu={handleFileContextMenu}
                                onBackgroundContextMenu={handleBackgroundContextMenu}
                                contextMenuTarget={store.contextMenuStore.openTarget}
                                collapseRef={collapseRef}
                            />
                        ) : (
                            <div className="code_section__browser_wrap">
                                <FileBrowser
                                    key="code"
                                    overlayAware
                                    mode="tree"
                                    clickMode="single"
                                    rootPath={store.fileBrowserRootPath}
                                    sandbox={appStore.agent.session.container?.sandbox ?? null}
                                    activePath={store.activeTabPath}
                                    onOpen={(path: string, isDir: boolean) => { if (!isDir) store.openFile(path); }}
                                    onContextMenu={handleFileContextMenu}
                                    onBackgroundContextMenu={handleBackgroundContextMenu}
                                    contextMenuTarget={store.contextMenuStore.openTarget}
                                    collapseRef={collapseRef}
                                />
                            </div>
                        )}
                    </>)}
                </>
            )}
        </div>
    );

    const rightPaneRef = useRef<HTMLDivElement>(null);
    useKeyboardOverlap(rightPaneRef);
    const [mdVkbBarClosed, setMdVkbBarClosed] = useState(false);

    const rightPane = (
        // Keyed: the recorder keeps following nodes it has already recorded, so `rr-block` only holds
        // on a pane created with it; and a new pane without it is recorded whole right away.
        <div ref={rightPaneRef} key={store.isPaneBlocked ? "blocked" : "recorded"} className={"code_section__pane" + (store.isPaneBlocked ? " rr-block" : "")}>
            <Tabs
                leftSlot={!store.isMobile ? <NavigationBar /> : undefined}
                tabs={store.openTabs}
                activeTabPath={store.activeTabPath}
                onTabChange={(path: string) => store.setActiveTab(path)}
                onTabClose={(path: string) => store.closeTab(path)}
                onTabCloseAll={() => store.closeAllTabs()}
                onTabCloseOthers={(path) => { store.setActiveTab(path); store.closeAllTabsExceptActive(); }}
                onTabReorder={(from, to) => store.reorderTabs(from, to)}
            >
            {store.activeTabPath && (
            <div className={floatClass} ref={find.ref} style={find.style}>
            {(store.isMarkdown || store.isPuml || (isDirty && !store.overlayActive)) && (
                <div className="md_mode_overlay">
                    {store.isMarkdown && (
                        <MdModeToggle
                            previewActive={store.mdPreviewActive}
                            editActive={store.mdEditActive}
                            onRaw={() => { store.setMdPreviewActive(false); store.setMdEditActive(false); }}
                            onPreview={() => store.setMdPreviewActive(true)}
                            onEdit={!store.overlayActive ? () => store.setMdEditActive(true) : undefined}
                            editLabel={t("md_edit")}
                        />
                    )}
                    {store.isPuml && (
                        <>
                            <Clickable onClick={() => store.setPumlPreviewActive(false)}>
                                <button className={"md_mode_btn" + (!store.pumlPreviewActive ? " md_mode_btn--active" : "")}>
                                    Raw
                                </button>
                            </Clickable>
                            <Clickable onClick={() => store.setPumlPreviewActive(true)}>
                                <button className={"md_mode_btn" + (store.pumlPreviewActive ? " md_mode_btn--active" : "")}>
                                    Preview
                                </button>
                            </Clickable>
                        </>
                    )}
                    {isDirty && !store.overlayActive && (
                        <Clickable onClick={() => !isSaving && store.saveFile(store.activeTabPath!)}>
                            <button
                                className={"md_mode_btn code_section__save_btn" + ((store.isMarkdown || store.isPuml) ? " code_section__save_btn--sep" : "")}
                                disabled={isSaving}
                            >
                                {isSaving ? <span className="code_section__save_spinner" /> : "Save"}
                            </button>
                        </Clickable>
                    )}
                </div>
            )}
            <OverlaySelect path={store.activeRelativePath} />
            </div>
            )}
                {!store.activeTabPath && (
                    <div className="code_section__no_tabs">{t("code_no_files")}</div>
                )}
                {store.isActiveFileNotInBranch && (
                    <div className="code_section__no_tabs">{t("code_file_not_in_branch")}</div>
                )}
                {store.activeTabPath && store.isActiveFileDeleted && (
                    <div className="code_section__no_tabs">{t("code_file_deleted")}</div>
                )}
                {store.activeTabPath && !store.isImage && !store.isActiveFileDeleted && !store.isActiveContentReady && !store.isActiveFileNotInBranch && (
                    <div className="code_section__loading">
                        <div className="code_section__loading_spinner" />
                    </div>
                )}
                <div style={store.isImage || store.previewVisible || store.mdEditVisible || store.pumlPreviewVisible ? { display: "none" } : { display: "contents" }}>
                    <Suspense fallback={null}>
                        <MonacoEditor
                            store={store.monacoEditorStore}
                            value={store.activeContent}
                            language={store.activeTabLanguage}
                            readOnly={!store.isInEditMode(store.activeTabPath ?? "")}
                            onChange={(v: string) => store.onEditorChange(v)}
                            enableConflictLens
                            getConflicts={() => store.getActiveConflicts()}
                            stashConflict={store.stashConflict}
                            saveNow={() => store.saveActive()}
                            viewStateKey={store.activeViewStateKey}
                            valueReady={store.isActiveContentReady}
                            scrollSyncKey={store.activeRelativePath ?? undefined}
                            scrollSyncSection="code"
                            disableContextMenu={!store.isInEditMode(store.activeTabPath ?? "")}
                            disableSelection={!store.isInEditMode(store.activeTabPath ?? "")}
                            fontSize={store.editorFontSize}
                            onFontSizeChange={(size: number) => store.setEditorFontSize(size)}
                            hidden={!store.activeTabPath || store.isActiveFileDeleted || store.isActiveFileNotInBranch || !store.isActiveContentReady}
                            decorationRanges={store.showDecorations && !store.overlayActive ? store.activeTabDecorations : NO_DECORATIONS}
                            wordWrap={store.wordWrap}
                            modifiers={editorModifiers}
                            contextMenuActions={editorContextMenuActions}
                            onCtrlClickSymbol={(symbol, line, col) => {
                                if (store.activeTabPath) store.goToDefinition(symbol, line, col, store.activeTabPath);
                            }}
                            scrollToLine={store.pendingScrollToLine}
                            onScrollToLineDone={() => store.clearScrollToLine()}
                        />
                    </Suspense>
                </div>
                {store.isImage && store.activeTabPath && !store.isActiveFileDeleted && !store.isActiveFileNotInBranch && (
                    <ImagePreview
                        key={appStore.overlay.currentRev ?? ""}
                        path={store.activeTabPath}
                        loader={store.activeImageLoader}
                        version={store.activeImageVersion}
                    />
                )}
                {store.previewVisible && store.activeTabPath && store.isActiveContentReady && (
                    <MdPreview
                        html={mdToHtml(store.activeContent)}
                        fontSize={store.editorFontSize}
                        onFontSizeChange={store.setEditorFontSize}
                    />
                )}
                {store.mdEditVisible && store.activeTabPath && store.isActiveContentReady && (
                    <Suspense fallback={null}>
                        <MilkdownEditor
                            key={store.activeTabPath}
                            value={store.fileContents.get(store.activeTabPath) ?? ""}
                            fontSize={store.editorFontSize}
                            onFontSizeChange={store.setEditorFontSize}
                            onChange={(v: string) => { if (store.activeTabPath) store.setFileContent(store.activeTabPath, v); }}
                            onVkbBarClosedChange={setMdVkbBarClosed}
                        />
                    </Suspense>
                )}
                {store.pumlPreviewVisible && store.activeTabPath && store.isActiveContentReady && (
                    <PumlPreview isPuml={store.isPuml} content={store.pumlContent} active={store.pumlPreviewActive} />
                )}
            </Tabs>
            {store.activeRelativePath && !appStore.state.isVaultItem({ type: "file", id: store.activeRelativePath }) && (
                <button
                    className={"vkb_float_btn code_section__context_btn" + (store.monacoEditorStore.vkbBarClosed || mdVkbBarClosed ? " vkb_float_btn--above_bar" : "") + (appStore.state.isContextFile(store.activeRelativePath) ? " code_section__context_btn--active" : "")}
                    onClick={() => appStore.state.toggleContextFile(store.activeRelativePath!)}
                    title={appStore.state.isContextFile(store.activeRelativePath) ? "Remove from agent context" : "Add to agent context"}
                >@</button>
            )}
        </div>
    );

    const overlays = (
        <>
            <ContextMenu store={store.contextMenuStore} options={store.contextMenuStore.options ?? []} />
            <FileContextMenuDialogs store={store} />
            <TechDebtDialog store={store.techDebtDialogStore} />
        </>
    );

    return (
        <CodeSectionLayout
            store={store}
            leftPane={leftPane}
            rightPane={rightPane}
            overlays={overlays}
            onExplorerCollapse={handleExplorerCollapse}
        />
    );
}, CodeSectionStore);
