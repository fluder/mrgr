import { autorun, reaction, runInAction, when, untracked } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { diffLines } from "diff";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import { SandboxStore, SandboxSessionStore } from "@/app_store/agent";
import { isImagePath, MAX_IMAGE_BYTES } from "@/components/toolkit/ImagePreview/store";
import { imageResolver, type ImageResolver } from "@/components/toolkit/ImagePreview/project_image";
import { activeCodeSearch } from "@/app_store/code_search";
import { CodeLink } from "@/app_store/code_links";
import { Tab, evictAndAddTab } from "@/components/toolkit/Tabs/store";
import { RpcError } from "@/app_store/rpc_error";

import { ContextMenuStore } from "@/components/toolkit/ContextMenu/store";
import { TOUCH_MEDIA_QUERY, isTouchDevice } from "@/utils/device";
import { LineDecoration, MonacoEditorStore } from "@/components/toolkit/MonacoEditor/store";
import { getLanguage } from "@/utils/language";
import * as monaco from "monaco-editor";
import type { CodeDiagnosticData } from "@/app_store/agent/CodeDiagnostic.generated";

function computeLineDecorations(original: string, modified: string): LineDecoration[] {
    const hunks = diffLines(original, modified);
    const result: LineDecoration[] = [];
    let line = 1;
    let prevWasRemove = false;

    for (const hunk of hunks) {
        const count = hunk.count ?? 0;
        if (hunk.removed) {
            prevWasRemove = true;
        } else if (hunk.added) {
            if (count > 0) {
                result.push({
                    startLine: line,
                    endLine: line + count - 1,
                    type: prevWasRemove ? 'modified' : 'added',
                });
                line += count;
            }
            prevWasRemove = false;
        } else {
            line += count;
            prevWasRemove = false;
        }
    }

    return result;
}

const EMPTY_DECORATIONS: LineDecoration[] = [];

// Marker owner for language-server diagnostics; the worker's own (syntax) markers keep their owner.
const LSP_MARKER_OWNER = "language-server";
const LSP_EXTENSIONS = new Set(["ts", "tsx", "js", "jsx", "mjs", "cjs"]);
const DIAGNOSTICS_DEBOUNCE_MS = 500;
// Hints (severity 4, e.g. "declared but never read") are not shown: the worker already reports them itself.
const HINT_SEVERITY = 4;

function isLspPath(path: string | null): path is string {
    if (!path) return false;
    const dot = path.lastIndexOf(".");
    return dot >= 0 && LSP_EXTENSIONS.has(path.slice(dot + 1).toLowerCase());
}

function toMarker(d: CodeDiagnosticData): monaco.editor.IMarkerData {
    const severity = d.severity === 1 ? monaco.MarkerSeverity.Error
        : d.severity === 2 ? monaco.MarkerSeverity.Warning
        : monaco.MarkerSeverity.Info;
    return {
        severity,
        message: d.message,
        source: d.source,
        code: String(d.code),
        startLineNumber: d.line,
        startColumn: d.column,
        endLineNumber: d.end_line,
        endColumn: d.end_column,
    };
}

const LANDSCAPE_QUERY = "(min-aspect-ratio: 1)";

export class CodeSectionStore {

    constructor() {
        initComponentStore(this, {
            contextMenuStore: false, _recordedEditorStore: false, _blockedEditorStore: false,
            _vaultSessionSource: false, _containerSessionSource: false,
        });
        this._tabsLoaded = false;

        this._initDisposer = when(
            () => !appStore.agent.isOperationPending,
            () => {
                void this._initContainerSession();
                void this._initVaultSession();
            },
        );

        // The container sandbox is replaced on a branch switch (and appears after the initial
        // load); a session belongs to one sandbox, so open a new one on the new sandbox.
        reaction(
            () => this._containerSource(),
            (source) => {
                this._releaseContainerSession();
                if (source) void this._initContainerSession();
            }
        );

        // The vault sandbox appears after the initial load and may be replaced with the project:
        // move the session to the new one.
        reaction(
            () => this._vaultSource(),
            (sandbox) => {
                this._releaseVaultSession();
                if (sandbox) void this._initVaultSession();
            }
        );

        const project = appStore.project.selectedProject;
        if (project) {
            const rawPaths = this.isMobile ? (project.open_tabs_mobile ?? []) : (project.open_tabs ?? []);
            const maxTabs = this.isMobile
                ? (appStore.account.settings?.max_open_tabs_mobile ?? 2)
                : (appStore.account.settings?.max_open_tabs_desktop ?? 10);
            const savedPaths = rawPaths.length > maxTabs ? rawPaths.slice(rawPaths.length - maxTabs) : rawPaths;
            const rawActive = this.isMobile ? (project.active_tab_path_mobile || null) : (project.active_tab_path || null);
            const savedActive = rawActive && savedPaths.includes(rawActive) ? rawActive : (savedPaths[savedPaths.length - 1] ?? null);
            runInAction(() => {
                this.openTabs = savedPaths.map(encoded => {
                    const isVault = encoded.startsWith("vault:");
                    const path = isVault ? encoded.slice(6) : encoded;
                    const filename = path.split("/").filter(Boolean).pop() ?? path;
                    return { path, label: isVault ? `vault:${filename}` : filename, ...(isVault ? { isVault: true as const } : {}) };
                });
                this.activeTabPath = savedActive?.startsWith("vault:") ? savedActive.slice(6) : (savedActive ?? null);
            });
            if (this.activeTabPath) {
                appStore.state.setActiveFilePath(this.activeTabPath);
            }
        }
        this._tabsLoaded = true;

        reaction(
            () => this.openTabs.map(t => t.path).join(",") + "|" + (this.activeTabPath ?? ""),
            () => {
                if (!this._tabsLoaded) return;
                appStore.project.updateOpenTabs(
                    this.openTabs.map(t => t.isVault ? `vault:${t.path}` : t.path),
                    this.activeTabPath
                        ? (this.openTabs.find(t => t.path === this.activeTabPath)?.isVault ? `vault:${this.activeTabPath}` : this.activeTabPath)
                        : null,
                    this.isMobile,
                );
            }
        );

        reaction(
            () => appStore.project.selectedProjectId,
            () => {
                this._tabsLoaded = false;
                const project = appStore.project.selectedProject;
                const rawPaths = project
                    ? (this.isMobile ? (project.open_tabs_mobile ?? []) : (project.open_tabs ?? []))
                    : [];
                const maxTabs = this.isMobile
                    ? (appStore.account.settings?.max_open_tabs_mobile ?? 2)
                    : (appStore.account.settings?.max_open_tabs_desktop ?? 10);
                const savedPaths = rawPaths.length > maxTabs ? rawPaths.slice(rawPaths.length - maxTabs) : rawPaths;
                const rawActive = project
                    ? (this.isMobile ? (project.active_tab_path_mobile || null) : (project.active_tab_path || null))
                    : null;
                const savedActive = rawActive && savedPaths.includes(rawActive) ? rawActive : (savedPaths[savedPaths.length - 1] ?? null);
                runInAction(() => {
                    this.fileContents = new Map();
                    this.savedFileContents = new Map();
                    this.vaultBufferPaths = new Set();
                    this.openTabs = savedPaths.map(encoded => {
                        const isVault = encoded.startsWith("vault:");
                        const path = isVault ? encoded.slice(6) : encoded;
                        const filename = path.split("/").filter(Boolean).pop() ?? path;
                    return { path, label: isVault ? `vault:${filename}` : filename, ...(isVault ? { isVault: true as const } : {}) };
                    });
                    this.activeTabPath = savedActive?.startsWith("vault:") ? savedActive.slice(6) : (savedActive ?? null);
                });
                this._tabsLoaded = true;
                appStore.state.setActiveFilePath(this.activeTabPath);
                // Reinit sessions since both container and vault change with project. The old
                // sessions are destroyed: dropping only their ids leaves their file watches running
                // on the agent. (The sandbox reactions re-init again if a source is replaced later.)
                this._releaseContainerSession();
                this._releaseVaultSession();
                void this._initContainerSession();
                void this._initVaultSession();
                this._updateFileWatches();
            }
        );

        // React to global activeFilePath / pendingLine changes (history nav, ReviewSection, deep links, etc.)
        reaction(
            () => ({ path: appStore.state.activeFilePath, line: appStore.state.pendingLine }),
            ({ path, line }) => {
                if (!path) return;
                this._syncToPath(path);
                if (this.isMobile && appStore.state.activeFileReveal) this.mobileAccordionIndex = 1;
                if (line !== null) {
                    runInAction(() => { this.pendingScrollToLine = line; });
                }
            }
        );

        // Direct open-in-code request from AgentPane widgets — route through global state so history is tracked.
        reaction(
            () => appStore.state.openInCodeRequest,
            (req) => {
                if (req) {
                    appStore.state.setActiveFilePath(req.path);
                    if (this.isMobile) this.mobileAccordionIndex = 1;
                }
            }
        );

        // When the container session becomes available, register file watches
        reaction(
            () => this._containerSessionId != null ? this._containerSource()?.sessions[this._containerSessionId] : null,
            (session) => { if (session) this._updateFileWatches(); }
        );

        // When the vault session becomes available, register file watches
        reaction(
            () => this._vaultSessionId != null ? this._vaultSource()?.sessions[this._vaultSessionId] : null,
            (session) => { if (session) this._updateFileWatches(); }
        );

        // A file leaves every delivery: the tab of one it added closes (the branch has no such file),
        // unless the branch changes it itself.
        appStore.overlay.onFilesGone(files => {
            const paths = files.filter(f => f.added && !appStore.git.changes?.some(e => e.path === f.path)).map(f => f.path);
            runInAction(() => this.closeTabs(paths));
        });

        // Fetch the active file's version in the current overlay.
        autorun(() => {
            const path = this.activeTabPath;
            // The overlay commit is read here so a new hand-in of the overlay reloads the file.
            if (path && appStore.overlay.currentRev) appStore.overlay.loadFile(path);
        });

        // Sync both sessions' files → fileContents live
        autorun(() => {
            const vaultSession = this._vaultSessionId ? this._vaultSource()?.sessions[this._vaultSessionId] : null;
            const containerSession = this._containerSessionId ? this._containerSource()?.sessions[this._containerSessionId] : null;

            for (const tab of this.openTabs) {
                const session = tab.isVault ? vaultSession : containerSession;
                if (!session) continue;
                const content = session.files[tab.path];
                if (content === undefined) continue;
                // Disk still holds the saved baseline: keep unsaved edits (e.g. a renamed tab's buffer).
                const saved = untracked(() => this.savedFileContents.get(tab.path));
                const current = untracked(() => this.fileContents.get(tab.path));
                if (content === saved && current !== undefined && current !== saved) continue;
                if (tab.isVault) this.vaultBufferPaths.add(tab.path);
                else this.vaultBufferPaths.delete(tab.path);
                this.fileContents.set(tab.path, content);
                this.savedFileContents.set(tab.path, content);
            }
        });

        window.matchMedia(TOUCH_MEDIA_QUERY).addEventListener("change", (e) => {
            runInAction(() => { this.isMobile = e.matches; });
        });

        window.matchMedia(LANDSCAPE_QUERY).addEventListener("change", (e) => {
            runInAction(() => { this.isLandscape = e.matches; });
        });

        // Reload diff decorations when the active file or its git status entry changes
        reaction(
            () => {
                const path = this.activeRelativePath;
                const entry = appStore.git.changes?.find(e => e.path === path);
                return `${path ?? ''}|${entry ? entry.flags : 'none'}`;
            },
            (sig) => {
                const path = this.activeRelativePath;
                if (!path) return;
                const inGit = appStore.git.changes?.some(e => e.path === path) ?? false;
                if (!inGit) {
                    runInAction(() => { this.changedLineRanges.delete(path); });
                    return;
                }
                void this.loadChangedLines(path);
            },
            { fireImmediately: true }
        );

        appStore.state.vaultFileCheck = (path) => this.openTabs.some(t => t.isVault && t.path === path);
        this._initDiagnostics();
    }
    isMobile: boolean = isTouchDevice();
    isLandscape: boolean = window.matchMedia(LANDSCAPE_QUERY).matches;
    openTabs: Tab[] = [];
    activeTabPath: string | null = null;
    fileContents: Map<string, string> = new Map();
    savedFileContents: Map<string, string> = new Map();
    savingPaths: Set<string> = new Set();
    // Numbers are pixels. Same default as the Review tab, which shares the saved width.
    get splitSizes(): (number | string)[] {
        return appStore.account.listSplitSizes;
    }
    get mobileAccordionIndex() { return appStore.state.mobileAccordionIndex; }
    editModes: Set<string> = new Set();
    contextMenuStore: ContextMenuStore = new ContextMenuStore();
    // One editor store per pane kind: the pane remounts when `isPaneBlocked` flips, and the editor
    // being removed must never receive the content of the one replacing it.
    _recordedEditorStore: MonacoEditorStore = new MonacoEditorStore();
    _blockedEditorStore: MonacoEditorStore = new MonacoEditorStore();
    get monacoEditorStore(): MonacoEditorStore {
        return this.isPaneBlocked ? this._blockedEditorStore : this._recordedEditorStore;
    }

    /** Paths whose buffer was read from the vault: it outlives the tab, so a project tab of the
     * same path shows it until its own content arrives. */
    vaultBufferPaths: Set<string> = new Set();

    /** The editor pane is left out of the session recording: it may show vault content. */
    get isPaneBlocked(): boolean {
        const path = this.activeTabPath;
        return appStore.state.vaultMode
            || (!!path && (this.vaultBufferPaths.has(path) || this.openTabs.some(t => t.isVault && t.path === path)));
    }
    deleteConfirmPath: string | null = null;
    deleteFolderPath: string | null = null;
    deleteFolderItemCount: number | null = null;
    deleteFolderError: string | null = null;
    isDeletingFolder: boolean = false;
    renamePath: string | null = null;
    renameValue: string = "";
    isRenaming: boolean = false;
    renameError: string | null = null;
    createFolderParentPath: string | null = null;
    createFolderName: string = "";
    isCreatingFolder: boolean = false;
    createFolderError: string | null = null;
    createFileParentPath: string | null = null;
    createFileName: string = "";
    isCreatingFile: boolean = false;
    createFileError: string | null = null;
    // Shown in a dialog when a file operation (save, delete, create, download) fails.
    fileError: string | null = null;
    changedLineRanges: Map<string, LineDecoration[]> = new Map();
    pendingScrollToLine: number | null = null;
    mdPreviewActive: boolean = false;
    mdEditActive: boolean = false;
    pumlPreviewActive: boolean = false;
    showDecorations: boolean = true;
    wordWrap: boolean = false;

    private _tabsLoaded!: boolean;
    private _vaultSessionId: string | null = null;
    private _containerSessionId: string | null = null;
    // Bumped on every container session init; a reply from an older init is discarded.
    private _containerInitSeq = 0;
    private _vaultInitSeq = 0;
    // The sandbox each open session was created on: it must be destroyed there, even after
    // the current source has been replaced (project/branch switch).
    private _vaultSessionSource: SandboxStore | null = null;
    private _containerSessionSource: SandboxStore | null = null;
    private _initDisposer: (() => void) | null = null;
    // File currently registered with the language server for diagnostics (and the context it was registered in).
    private _diagWatched: { path: string; cs: NonNullable<ReturnType<typeof activeCodeSearch>> } | null = null;
    set mobileAccordionIndex(v: number) { appStore.state.mobileAccordionIndex = v; }

    get activeRelativePath(): string | null {
        if (!this.activeTabPath) return null;
        return this.activeTabPath;
    }

    /** Reads the active image's bytes: the overlay's version, else through the sandbox session; null while there is no session. */
    get activeImageLoader(): (() => Promise<any> | null) | null {
        const path = this.activeTabPath;
        return path ? this._imageLoader(path, path) : null;
    }

    /** Loads the project pictures named in the active file (markdown Preview and Edit). */
    get activeImageResolver(): ImageResolver | undefined {
        const file = this.activeTabPath;
        if (!file) return undefined;
        // Read here so that a new resolver (with an empty cache) follows a change of what is read from.
        void [this.overlayActive, appStore.overlay.currentRev, this._sessionForPath(file)];
        return imageResolver(file, path => this._imageLoader(path, file));
    }

    /** Reads `path` as the tab `tab` sees the files. */
    private _imageLoader(path: string, tab: string): (() => Promise<any>) | null {
        if (this.overlayActive) return appStore.overlay.imageLoader(path, MAX_IMAGE_BYTES);
        const session = this._sessionForPath(tab);
        if (!session) return null;
        return () => session.read_file(path, MAX_IMAGE_BYTES, true);
    }

    /** Bumped when the file changes on disk, so the preview reloads. */
    get activeImageVersion(): number {
        const path = this.activeTabPath;
        const session = path ? this._sessionForPath(path) : null;
        const v = path ? session?.files[path] : undefined;
        return v ? v.length : 0;
    }

    /** The active file in the current overlay once loaded (undefined: no overlay / loading). */
    get activeOverlayFile() {
        return appStore.overlay.currentFile(this.activeTabPath);
    }

    /** Content shown for the active file: the overlay's version, or the branch buffer. */
    get activeContent(): string {
        const path = this.activeTabPath;
        if (!path) return "";
        if (this.overlayActive) return this.activeOverlayFile?.modified ?? "";
        return this.fileContents.get(path) ?? "";
    }

    /** Monaco view-state key: one per file tab, shared by the branch and all overlays. */
    get activeViewStateKey(): string | undefined {
        return this.activeTabPath ?? undefined;
    }

    get activeTabLanguage(): string {
        return this.activeTabPath ? getLanguage(this.activeTabPath) : "plaintext";
    }

    /** Line marks of the shown version: the branch against git, an overlay's file against its diff base. */
    get activeTabDecorations(): LineDecoration[] {
        if (this.overlayActive) {
            const f = this.activeOverlayFile;
            return f ? computeLineDecorations(f.original, f.modified) : EMPTY_DECORATIONS;
        }
        const path = this.activeRelativePath;
        if (!path) return EMPTY_DECORATIONS;
        return this.changedLineRanges.get(path) ?? EMPTY_DECORATIONS;
    }

    get isMarkdown(): boolean {
        return this.activeTabPath ? getLanguage(this.activeTabPath) === "markdown" : false;
    }

    /** The active file is an image: shown by ImagePreview (bytes via read_file), never written back. */
    get isImage(): boolean {
        return isImagePath(this.activeTabPath);
    }

    get isPuml(): boolean {
        return this.activeTabPath ? getLanguage(this.activeTabPath) === "puml" : false;
    }

    /** In the branch, the active file exists only in an overlay (added by a delivery, not landed). */
    get isActiveFileNotInBranch(): boolean {
        const path = this.activeTabPath;
        return !!path && appStore.overlay.isOnlyInOverlay(path, this.fileContents.get(path));
    }

    /** Content of the active file is there to show (or the file is gone in the overlay). */
    get isActiveContentReady(): boolean {
        const path = this.activeTabPath;
        if (!path) return false;
        if (this.overlayActive) return !!this.activeOverlayFile || appStore.overlay.currentFileFailed(path);
        return this.fileContents.has(path);
    }

    get isActiveFileDeleted(): boolean {
        const path = this.activeRelativePath;
        if (!path) return false;
        if (this.overlayActive) {
            const f = this.activeOverlayFile;
            return !!f && !f.modified_exists;
        }
        const entry = appStore.git.changes?.find(e => e.path === path);
        if (!entry) return false;
        return entry.labels.some(l => l === "index_deleted" || l === "wt_deleted");
    }

    isFileDirty(path: string | null): boolean {
        if (!path) return false;
        const current = this.fileContents.get(path);
        const saved = this.savedFileContents.get(path);
        if (current === undefined || saved === undefined) return false;
        return current !== saved;
    }

    // Git merge (or stash re-apply) in progress.
    get isMerging(): boolean {
        const ws: any = (appStore.agent.session.container as any)?.workspace;
        return ws?.pending_merge ?? false;
    }

    isInEditMode(path: string | null): boolean {
        if (this.overlayActive) return false;
        if (!this.isMobile) return true;
        if (!path) return false;
        return this.editModes.has(path);
    }

    get previewVisible(): boolean {
        return this.isMarkdown && this.mdPreviewActive;
    }

    get mdEditVisible(): boolean {
        return this.isMarkdown && this.mdEditActive && !this.overlayActive;
    }

    get pumlPreviewVisible(): boolean {
        return this.isPuml && this.pumlPreviewActive;
    }

    get pumlContent(): string {
        return this.isPuml ? this.activeContent : "";
    }

    /** An overlay (delivery / change) is shown instead of the branch: the content is read-only. */
    get overlayActive(): boolean {
        return appStore.overlay.current !== null;
    }

    /** Editor change: only the branch buffer is editable, an overlay never writes into it. */
    onEditorChange(value: string) {
        if (this.overlayActive || !this.activeTabPath) return;
        this.setFileContent(this.activeTabPath, value);
    }

    async loadChangedLines(relativePath: string) {
        try {
            const entry = appStore.git.changes?.find(e => e.path === relativePath);
            const isUntracked = entry?.labels.includes("wt_new") ?? false;
            const isStaged = entry?.labels.some(l => l.startsWith("index_")) ?? false;
            const a = isUntracked ? "" : "HEAD";
            const staged = isStaged && !isUntracked;
            console.log(`[CodeSection] loadChangedLines start`, { relativePath, a, staged, labels: entry?.labels });
            const diff = await appStore.git.getDiffFile(relativePath, { a, staged });
            console.log(`[CodeSection] loadChangedLines done`, {
                relativePath,
                originalLen: diff.original.length,
                modifiedLen: diff.modified.length,
                originalSnippet: diff.original.slice(0, 80),
            });
            const ranges = computeLineDecorations(diff.original, diff.modified);
            console.log(`[CodeSection] loadChangedLines ranges`, { relativePath, ranges });
            runInAction(() => { this.changedLineRanges.set(relativePath, ranges); });
        } catch (e) {
            console.error(`[CodeSection] loadChangedLines error`, { relativePath, error: e });
        }
    }

    // Stored size at 100% scale.
    get editorBaseFontSize(): number {
        const settings = appStore.account.settings;
        return (this.isMobile ? settings?.editor_font_size_mobile : settings?.editor_font_size_desktop) ?? 13;
    }

    // Size in pixels: the stored size times the UI scale.
    get editorFontSize(): number {
        return appStore.settings.scaleFont(this.editorBaseFontSize);
    }

    setEditorFontSize(pixels: number) {
        const size = appStore.settings.unscaleFont(pixels, this.editorBaseFontSize);
        if (this.isMobile) {
            appStore.account.saveSettings({ editor_font_size_mobile: size });
        } else {
            appStore.account.saveSettings({ editor_font_size_desktop: size });
        }
    }

    // Raw, Preview and Edit are mutually exclusive views of the same file buffer, so
    // leaving Edit never drops unsaved changes.
    setMdPreviewActive(v: boolean) { this.mdPreviewActive = v; if (v) this.mdEditActive = false; }
    setMdEditActive(v: boolean) { this.mdEditActive = v; if (v) this.mdPreviewActive = false; }
    setPumlPreviewActive(v: boolean) { this.pumlPreviewActive = v; }
    setShowDecorations(v: boolean) { this.showDecorations = v; }
    setWordWrap(v: boolean) { this.wordWrap = v; }

    setActiveTab(path: string) {
        appStore.state.setActiveFilePath(path);
    }

    setCode(code: string) {
        appStore.project.updateCode(code);
    }

    setRenameValue(value: string) {
        this.renameValue = value;
        this.renameError = null;
    }

    setCreateFolderName(value: string) {
        this.createFolderName = value;
        this.createFolderError = null;
    }

    setCreateFileName(value: string) {
        this.createFileName = value;
        this.createFileError = null;
    }

    setFileContent(path: string, content: string) {
        this.fileContents.set(path, content);
    }

    setSplitSizes(sizes: number[]) {
        appStore.account.setListSplitSizes(sizes);
    }

    get selectedProjectName() {
        return appStore.project.selectedProject?.name ?? null;
    }

    get selectedProjectRelativePath(): string {
        return appStore.project.selectedProject?.relative_path ?? "";
    }

    // FileBrowser's rootPath, in the same path space as session.container's sandbox: the
    // bare default Sandbox (no project selected) roots at MRGR_ROOT_FOLDER, so browsing a
    // project under it needs its /workspace-relative path -- but once a project is
    // actually selected, session.container becomes that project's own dedicated Sandbox
    // (PhysicalRepositoryWorkspace/ManagedRepositoryBranch/...worktree), already rooted AT
    // the project itself, so its paths start from "" instead. Reusing selectedProjectRelativePath
    // unconditionally here double-joins it onto that already-project-rooted sandbox's cwd.
    get fileBrowserRootPath(): string {
        if (appStore.state.vaultMode) return "";
        const container = appStore.agent.session.container;
        if (!container || container instanceof SandboxStore) return this.selectedProjectRelativePath;
        return "";
    }

    toggleEditMode(path: string | null) {
        if (!path) return;
        if (this.editModes.has(path)) {
            this.editModes.delete(path);
        } else {
            this.editModes.add(path);
        }
    }

    dispose() {
        this._initDisposer?.();
        // Discard replies of inits still in flight (they destroy their session).
        this._vaultInitSeq++;
        this._containerInitSeq++;
        this._releaseVaultSession();
        this._releaseContainerSession();
    }

    async saveFile(path: string) {
        if (this.savingPaths.has(path)) return;
        const content = this.fileContents.get(path);
        if (content === undefined) return;
        runInAction(() => { this.savingPaths.add(path); });
        try {
            const session = this._sessionForPath(path);
            if (!session) throw new Error(t("file_error_no_session"));
            await session.write_file(path, content);
            runInAction(() => {
                this.savedFileContents.set(path, content);
            });
        } catch (e) {
            // The buffer stays dirty, so the edit is not lost.
            this.showFileError("file_error_save", path, e);
        } finally {
            runInAction(() => { this.savingPaths.delete(path); });
        }
    }

    // Persist the active file after a CodeLens resolution edited its buffer.
    saveActive() {
        if (this.activeTabPath) this.saveFile(this.activeTabPath);
    }

    // Backend-detected (engine-dependent) conflict regions for the active file, read
    // from the live-streamed `conflicts` model. Returns [] for non-git containers.
    getActiveConflicts(): any[] {
        const path = this.activeTabPath;
        if (!path) return [];
        const ws: any = (appStore.agent.session.container as any)?.workspace;
        const fileConflicts = ws?.conflicts?.find((c: any) => c.path === path);
        return fileConflicts?.regions ?? [];
    }

    // Re-applying the pre-pull stash conflicted (2nd merge phase); only physical repos stash.
    get stashConflict(): boolean {
        const ws: any = (appStore.agent.session.container as any)?.workspace;
        return ws?.stash_conflict ?? false;
    }

    openFile(path: string) {
        appStore.state.setActiveFilePath(path);
        if (this.isMobile) {
            this.mobileAccordionIndex = 1;
        }
    }

    openRenameDialog(path: string) {
        this.renamePath = path;
        this.renameValue = path.split("/").filter(Boolean).pop() ?? "";
        this.renameError = null;
    }

    openDeleteFolderDialog(path: string, loadedItemCount: number | null) {
        this.deleteFolderPath = path;
        this.deleteFolderItemCount = loadedItemCount;
        this.deleteFolderError = null;
    }

    openCreateFolderDialog(parentPath: string) {
        this.createFolderParentPath = parentPath;
        this.createFolderName = "";
        this.createFolderError = null;
    }

    openCreateFileDialog(parentPath: string) {
        this.createFileParentPath = parentPath;
        this.createFileName = "";
        this.createFileError = null;
    }

    // Ctrl/Cmd+click in the editor: the language server's definition (CodeSearchContext.definition) opens at
    // its line; no server / not ready / nothing found -> global search with the word.
    async goToDefinition(symbol: string, line: number, col: number, currentFile: string) {
        const cs = activeCodeSearch();
        let link: CodeLink | null = null;
        if (cs) {
            try { link = (await cs.definition(currentFile, line, col, this.fileContents.get(currentFile) ?? null)) ?? null; }
            catch { link = null; }
        }
        if (link?.file) appStore.state.setActiveFilePath(link.file, link.line ?? undefined);
        else appStore.state.openSearch(symbol);
    }

    // The editor selection as a search query: first non-empty line, trimmed, capped. null = no selection.
    selectionAsQuery(): string | null {
        const editor = this.monacoEditorStore.editor;
        if (!editor || this.monacoEditorStore.diff) return null;
        const ed = editor as monaco.editor.IStandaloneCodeEditor;
        const sel = ed.getSelection();
        const model = ed.getModel();
        if (!sel || sel.isEmpty() || !model) return null;
        const line = model.getValueInRange(sel).split(/\r?\n/).map(l => l.trim()).find(l => l) ?? "";
        return line ? line.slice(0, 200) : null;
    }

    clearScrollToLine() {
        this.pendingScrollToLine = null;
    }

    navigateTab(direction: -1 | 1) {
        if (this.openTabs.length === 0) return;
        const index = this.openTabs.findIndex(t => t.path === this.activeTabPath);
        const next = (index + direction + this.openTabs.length) % this.openTabs.length;
        this.setActiveTab(this.openTabs[next].path);
    }

    closeTab(path: string) {
        const index = this.openTabs.findIndex(t => t.path === path);
        if (index === -1) return;
        const next = this.openTabs.filter(t => t.path !== path);
        this.openTabs = next;
        if (this.activeTabPath === path) {
            const newPath = next[index]?.path ?? next[index - 1]?.path ?? null;
            this.activeTabPath = newPath;
            // Route through state so the history monitor creates a browser history entry
            // and the back button can return to the closed tab's file.
            appStore.state.setActiveFilePath(
                newPath
            );
        }
        if (next.length === 0 && this.isMobile) {
            this.mobileAccordionIndex = 0;
        }
        this._updateFileWatches();
    }

    // Closes several (file) tabs at once; when the active one is among them the nearest remaining tab
    // takes over, so the selection moves once.
    closeTabs(paths: string[]) {
        const gone = new Set(paths);
        const old = this.openTabs;
        if (!old.some(t => !t.isVault && gone.has(t.path))) return;
        const isGone = (t: Tab) => !t.isVault && gone.has(t.path);
        const next = old.filter(t => !isGone(t));
        this.openTabs = next;
        const active = this.activeTabPath;
        if (active && gone.has(active) && !old.find(t => t.path === active)?.isVault) {
            const index = old.findIndex(t => t.path === active);
            const newPath = old.slice(index + 1).find(t => !isGone(t))?.path
                ?? old.slice(0, index).reverse().find(t => !isGone(t))?.path ?? null;
            this.activeTabPath = newPath;
            appStore.state.setActiveFilePath(newPath, undefined, false);
        }
        if (next.length === 0 && this.isMobile) this.mobileAccordionIndex = 0;
        this._updateFileWatches();
    }

    closeAllTabs() {
        this.openTabs = [];
        this.activeTabPath = null;
        if (this.isMobile) {
            this.mobileAccordionIndex = 0;
        }
        this._updateFileWatches();
    }

    closeAllTabsExceptActive() {
        if (!this.activeTabPath) return;
        this.openTabs = this.openTabs.filter(t => t.path === this.activeTabPath);
        this._updateFileWatches();
    }

    // Only `path` stays and becomes the open tab. activeTabPath is set here: the context menu runs
    // this as one action, so the activeFilePath reaction comes only after the tabs are filtered.
    closeOtherTabs(path: string) {
        this.openTabs = this.openTabs.filter(t => t.path === path);
        this.activeTabPath = path;
        this.setActiveTab(path);
        this._updateFileWatches();
    }

    reorderTabs(fromIndex: number, toIndex: number) {
        const tabs = [...this.openTabs];
        const [tab] = tabs.splice(fromIndex, 1);
        tabs.splice(toIndex, 0, tab);
        this.openTabs = tabs;
    }

    moveActiveTab(direction: -1 | 1) {
        if (!this.activeTabPath) return;
        const index = this.openTabs.findIndex(t => t.path === this.activeTabPath);
        if (index === -1) return;
        const newIndex = index + direction;
        if (newIndex < 0 || newIndex >= this.openTabs.length) return;
        this.reorderTabs(index, newIndex);
    }

    get code() {
        return appStore.project.selectedProject?.code ?? "";
    }

    cancelRename() {
        this.renamePath = null;
        this.renameValue = "";
        this.renameError = null;
    }

    cancelDelete() {
        this.deleteConfirmPath = null;
    }

    cancelDeleteFolder() {
        this.deleteFolderPath = null;
        this.deleteFolderItemCount = null;
        this.deleteFolderError = null;
    }

    cancelCreateFolder() {
        this.createFolderParentPath = null;
        this.createFolderName = "";
        this.createFolderError = null;
    }

    cancelCreateFile() {
        this.createFileParentPath = null;
        this.createFileName = "";
        this.createFileError = null;
    }

    async deleteFile() {
        const path = this.deleteConfirmPath;
        if (!path) return;
        try {
            const session = appStore.state.vaultMode
                ? (this._vaultSessionId ? this._vaultSource()?.sessions[this._vaultSessionId] : null)
                : (this._containerSessionId ? this._containerSource()?.sessions[this._containerSessionId] : null);
            if (!session) throw new Error(t("file_error_no_session"));
            await session.remove_file(path);
            this.closeTab(path);
        } catch (e) {
            this.showFileError("file_error_delete", path, e);
        }
        runInAction(() => { this.deleteConfirmPath = null; });
    }

    // Open tabs under the folder being deleted that have unsaved edits.
    get deleteFolderUnsavedPaths(): string[] {
        const folder = this.deleteFolderPath;
        if (!folder) return [];
        return this.openTabs
            .filter(tab => tab.path.startsWith(folder + "/") && this.isFileDirty(tab.path))
            .map(tab => tab.path);
    }

    async deleteFolder() {
        const folder = this.deleteFolderPath;
        if (!folder || this.isDeletingFolder) return;
        const session = appStore.state.vaultMode
            ? (this._vaultSessionId ? this._vaultSource()?.sessions[this._vaultSessionId] : null)
            : (this._containerSessionId ? this._containerSource()?.sessions[this._containerSessionId] : null);
        if (!session) {
            this.deleteFolderError = t("file_error_no_session");
            return;
        }
        this.isDeletingFolder = true;
        this.deleteFolderError = null;
        try {
            await session.remove_dir(folder);
        } catch (e) {
            runInAction(() => {
                this.isDeletingFolder = false;
                this.deleteFolderError = t("file_delete_folder_failed").replace("{error}", e instanceof Error ? e.message : String(e));
            });
            return;
        }
        runInAction(() => {
            for (const tab of this.openTabs.filter(tab => tab.path.startsWith(folder + "/"))) this.closeTab(tab.path);
            this.isDeletingFolder = false;
            this.deleteFolderPath = null;
            this.deleteFolderItemCount = null;
        });
    }

    async submitRename() {
        const path = this.renamePath;
        if (!path || this.isRenaming) return;
        const newName = this.renameValue.trim();
        // Rename is in place: a bare name in the same folder.
        if (!newName || newName === "." || newName === ".." || /[\/\\]/.test(newName)) {
            this.renameError = t("file_rename_invalid");
            return;
        }
        const parts = path.split("/").filter(Boolean);
        if (parts[parts.length - 1] === newName) {
            this.cancelRename();
            return;
        }
        const parent = parts.slice(0, -1).join("/");
        const newPath = parent ? `${parent}/${newName}` : newName;
        const session = appStore.state.vaultMode
            ? (this._vaultSessionId ? this._vaultSource()?.sessions[this._vaultSessionId] : null)
            : (this._containerSessionId ? this._containerSource()?.sessions[this._containerSessionId] : null);
        if (!session) {
            this.renameError = t("file_error_no_session");
            return;
        }
        this.isRenaming = true;
        this.renameError = null;
        try {
            await session.move_path(path, newPath);
        } catch (e) {
            runInAction(() => {
                this.isRenaming = false;
                this.renameError = e instanceof RpcError && e.code === "FileExistsError"
                    ? t("file_rename_exists").replace("{name}", newName)
                    : t("file_rename_failed").replace("{error}", e instanceof Error ? e.message : String(e));
            });
            return;
        }
        runInAction(() => {
            this._remapRenamedPaths(path, newPath);
            this.isRenaming = false;
            this.renamePath = null;
            this.renameValue = "";
        });
        this._updateFileWatches();
        if (this.activeTabPath) appStore.state.setActiveFilePath(this.activeTabPath);
    }

    async submitCreateFolder() {
        const parent = this.createFolderParentPath;
        if (parent === null || this.isCreatingFolder) return;
        const name = this.createFolderName.trim();
        if (!name || name === "." || name === ".." || /[\/\\]/.test(name)) {
            this.createFolderError = t("file_rename_invalid");
            return;
        }
        const path = parent ? `${parent}/${name}` : name;
        const session = appStore.state.vaultMode
            ? (this._vaultSessionId ? this._vaultSource()?.sessions[this._vaultSessionId] : null)
            : (this._containerSessionId ? this._containerSource()?.sessions[this._containerSessionId] : null);
        if (!session) {
            this.createFolderError = t("file_error_no_session");
            return;
        }
        this.isCreatingFolder = true;
        this.createFolderError = null;
        try {
            await session.make_dir(path);
        } catch (e) {
            runInAction(() => {
                this.isCreatingFolder = false;
                this.createFolderError = e instanceof RpcError && e.code === "FileExistsError"
                    ? t("file_rename_exists").replace("{name}", name)
                    : t("file_create_folder_failed").replace("{error}", e instanceof Error ? e.message : String(e));
            });
            return;
        }
        runInAction(() => {
            this.isCreatingFolder = false;
            this.createFolderParentPath = null;
            this.createFolderName = "";
        });
    }

    async submitCreateFile() {
        const parent = this.createFileParentPath;
        if (parent === null || this.isCreatingFile) return;
        const name = this.createFileName.trim();
        if (!name) {
            this.createFileError = t("file_create_file_name_required");
            return;
        }
        // "a/b" is allowed (creates folder a with file b); only segments that cannot name anything are refused.
        if (name.split("/").some(seg => seg === "" || seg === "." || seg === "..")) {
            this.createFileError = t("file_rename_invalid");
            return;
        }
        const path = parent ? `${parent}/${name}` : name;
        const session = appStore.state.vaultMode
            ? (this._vaultSessionId ? this._vaultSource()?.sessions[this._vaultSessionId] : null)
            : (this._containerSessionId ? this._containerSource()?.sessions[this._containerSessionId] : null);
        if (!session) {
            this.createFileError = t("file_error_no_session");
            return;
        }
        this.isCreatingFile = true;
        this.createFileError = null;
        try {
            // write_file overwrites: refuse a name that is already taken by a file or a folder.
            // Checked from a fresh listing just before the write; a file created in between
            // by someone else can still be overwritten.
            const dir = path.split("/").slice(0, -1).join("/");
            const base = path.split("/").pop();
            const entries: { path: string }[] = await session.list_dir(dir);
            if (entries.some(e => e.path.split("/").pop() === base)) {
                runInAction(() => {
                    this.isCreatingFile = false;
                    this.createFileError = t("file_create_exists").replace("{name}", name);
                });
                return;
            }
            await session.write_file(path, "");
        } catch (e) {
            // Failure keeps the dialog open with the typed name; the error shows inline.
            runInAction(() => {
                this.isCreatingFile = false;
                this.createFileError = t("file_error_create").replace("{path}", name)
                    + ` ${e instanceof Error ? e.message : String(e)}`;
            });
            return;
        }
        runInAction(() => {
            this.isCreatingFile = false;
            this.createFileParentPath = null;
            this.createFileName = "";
        });
        this.openFile(path);
    }

    // Fetch via read_file RPC and trigger a browser download. Text-only: the backend decodes as UTF-8.
    async downloadFile(path: string) {
        const session = appStore.state.vaultMode
            ? (this._vaultSessionId ? this._vaultSource()?.sessions[this._vaultSessionId] : null)
            : (this._containerSessionId ? this._containerSource()?.sessions[this._containerSessionId] : null);
        try {
            if (!session) throw new Error(t("file_error_no_session"));
            const content: string = await session.read_file(path);
            const url = URL.createObjectURL(new Blob([content], { type: "application/octet-stream" }));
            const a = document.createElement("a");
            a.href = url;
            a.download = path.split("/").filter(Boolean).pop() ?? "download";
            document.body.appendChild(a);
            a.click();
            a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 0);
        } catch (e) {
            this.showFileError("file_error_download", path, e);
        }
    }

    showFileError(key: "file_error_save" | "file_error_delete" | "file_error_create" | "file_error_download", path: string, error: unknown) {
        const name = path.split("/").filter(Boolean).pop() ?? path;
        const reason = error instanceof Error ? error.message : String(error);
        runInAction(() => { this.fileError = t(key).replace("{path}", name) + (reason ? ` ${reason}` : ""); });
    }

    dismissFileError() {
        this.fileError = null;
    }

    commitSplitSizes() {
        appStore.account.commitSizesDraft("ui_split_sizes");
    }

    // Language-server diagnostics for the active ts/js tab. The first call starts an idle server in the background
    // (the agent returns false until it is ready); the file is registered again when a server becomes ready, and the
    // editor text is re-sent on edits.
    private _unwatchDiagnostics() {
        const w = this._diagWatched;
        this._diagWatched = null;
        if (w) w.cs.unwatch_diagnostics(w.path).catch(() => {});
    }

    private _activeServers() {
        const cs = activeCodeSearch();
        return { cs, servers: cs ? Object.values(cs.servers ?? {}) : [] };
    }

    private _initDiagnostics() {
        reaction(
            () => {
                const { cs, servers } = this._activeServers();
                const tab = this.openTabs.find(t => t.path === this.activeTabPath);
                const path = tab && !tab.isVault && isLspPath(this.activeTabPath) ? this.activeTabPath : null;
                const ready = servers.filter(s => s.status === "ready").map(s => s.server_id).join(",");
                return { cs, path, ready, text: path ? this.fileContents.get(path) : undefined };
            },
            ({ cs, path, text }) => {
                const w = this._diagWatched;
                if (w && (w.path !== path || w.cs !== cs)) this._unwatchDiagnostics();
                if (!cs || !path || text === undefined) return;
                cs.watch_diagnostics(path, text).then(
                    (ok: boolean) => { if (ok && !this._diagWatched) this._diagWatched = { path, cs }; },
                    () => {},
                );
            },
            { delay: DIAGNOSTICS_DEBOUNCE_MS, fireImmediately: true, equals: (a, b) => a.cs === b.cs && a.path === b.path && a.ready === b.ready && a.text === b.text },
        );

        // Markers: diagnostics of the active path (all ready servers) -> the editor's model.
        autorun(() => {
            const editor = this.monacoEditorStore.editor;
            if (!editor || this.monacoEditorStore.diff) return;
            const model = (editor as monaco.editor.IStandaloneCodeEditor).getModel();
            if (!model) return;
            const path = this.activeTabPath;
            const markers: monaco.editor.IMarkerData[] = [];
            if (path && isLspPath(path)) {
                for (const s of this._activeServers().servers) {
                    if (s.status !== "ready") continue;
                    // Codes the user hides for this server (Settings > Language servers).
                    const ignored = new Set(appStore.agent.session?.language_servers?.installed[s.server_id]?.ignored_codes ?? []);
                    for (const d of s.diagnostics?.[path] ?? []) {
                        if (d.severity !== HINT_SEVERITY && !ignored.has(d.code)) markers.push(toMarker(d));
                    }
                }
            }
            monaco.editor.setModelMarkers(model, LSP_MARKER_OWNER, markers);
        });
    }

    private async _initVaultSession() {
        const source = this._vaultSource();
        if (!source) return;
        const seq = ++this._vaultInitSeq;
        const created: { id: string } = await source.create_session();
        if (seq !== this._vaultInitSeq || this._vaultSource() !== source) {
            // A newer init started or the vault sandbox was replaced meanwhile: this session is stale.
            source.destroy_session(created.id).catch(() => {});
            return;
        }
        this._releaseVaultSession();
        runInAction(() => { this._vaultSessionId = created.id; this._vaultSessionSource = source; });
        this._updateFileWatches();
    }

    private async _initContainerSession() {
        const source = this._containerSource();
        if (!source) return;
        const seq = ++this._containerInitSeq;
        const created: { id: string } = await source.create_session();
        if (seq !== this._containerInitSeq || this._containerSource() !== source) {
            // A newer init started or the sandbox was replaced meanwhile: this session is stale.
            source.destroy_session(created.id).catch(() => {});
            return;
        }
        this._releaseContainerSession();
        runInAction(() => { this._containerSessionId = created.id; this._containerSessionSource = source; });
        this._updateFileWatches();
    }

    private _releaseVaultSession() {
        const source = this._vaultSessionSource;
        const id = this._vaultSessionId;
        runInAction(() => { this._vaultSessionId = null; this._vaultSessionSource = null; });
        if (source && id != null) source.destroy_session(id).catch(() => {});
    }

    private _releaseContainerSession() {
        const source = this._containerSessionSource;
        const id = this._containerSessionId;
        runInAction(() => { this._containerSessionId = null; this._containerSessionSource = null; });
        if (source && id != null) source.destroy_session(id).catch(() => {});
    }

    private _vaultSource(): SandboxStore | null {
        return appStore.agent.session.vault_sandbox ?? null;
    }

    private _containerSource(): SandboxStore | null {
        const container = appStore.agent.session.container;
        if (!container) return null;
        if (container instanceof SandboxStore) return container;
        return (container as any).sandbox ?? null;
    }

    private _sessionForPath(path: string): SandboxSessionStore | null {
        const tab = this.openTabs.find(t => t.path === path);
        if (tab?.isVault) {
            if (this._vaultSessionId == null) return null;
            return this._vaultSource()?.sessions[this._vaultSessionId] ?? null;
        }
        if (this._containerSessionId == null) return null;
        return this._containerSource()?.sessions[this._containerSessionId] ?? null;
    }

    private _updateFileWatches() {
        const vaultSession = this._vaultSessionId ? this._vaultSource()?.sessions[this._vaultSessionId] : null;
        const containerSession = this._containerSessionId ? this._containerSource()?.sessions[this._containerSessionId] : null;

        const vaultPaths = this.openTabs.filter(t => t.isVault).map(t => t.path);
        const containerPaths = this.openTabs.filter(t => !t.isVault).map(t => t.path);

        if (vaultSession) void vaultSession.watch_files(vaultPaths);
        if (containerSession) void containerSession.watch_files(containerPaths);
    }

    private _syncToPath(path: string) {
        if (path === this.activeTabPath) return;
        runInAction(() => {
            this._addTab(path);
            this.activeTabPath = path;
        });
        this._updateFileWatches();
    }

    private _addTab(path: string) {
        const maxTabs = this.isMobile
            ? (appStore.account.settings?.max_open_tabs_mobile ?? 2)
            : (appStore.account.settings?.max_open_tabs_desktop ?? 10);
        this.openTabs = evictAndAddTab(this.openTabs, path, maxTabs, appStore.state.vaultMode);
    }

    // Moves the tab state of `oldPath` (a file, or a folder and everything under it) to `newPath`.
    private _remapRenamedPaths(oldPath: string, newPath: string) {
        const remap = (p: string): string | null =>
            p === oldPath ? newPath : p.startsWith(oldPath + "/") ? newPath + p.slice(oldPath.length) : null;
        const remapMap = <V,>(m: Map<string, V>) => {
            for (const [k, v] of [...m]) {
                const to = remap(k);
                if (to !== null) { m.delete(k); m.set(to, v); }
            }
        };
        this.openTabs = this.openTabs.map(tab => {
            const to = remap(tab.path);
            if (to === null) return tab;
            const filename = to.split("/").filter(Boolean).pop() ?? to;
            return { ...tab, path: to, label: tab.isVault ? `vault:${filename}` : filename };
        });
        if (this.activeTabPath) this.activeTabPath = remap(this.activeTabPath) ?? this.activeTabPath;
        remapMap(this.fileContents);
        remapMap(this.savedFileContents);
        for (const p of [...this.vaultBufferPaths]) {
            const to = remap(p);
            if (to !== null) { this.vaultBufferPaths.delete(p); this.vaultBufferPaths.add(to); }
        }
        for (const p of [...this.editModes]) {
            const to = remap(p);
            if (to !== null) { this.editModes.delete(p); this.editModes.add(to); }
        }
        for (const k of [...this.changedLineRanges.keys()]) {
            if (remap(k) !== null) this.changedLineRanges.delete(k);
        }
    }

}
