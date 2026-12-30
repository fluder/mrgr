import { autorun, comparer, reaction, runInAction, untracked, when } from "mobx";
import { isImagePath, MAX_IMAGE_BYTES } from "@/components/toolkit/ImagePreview/store";
import { imageResolver, type ImageResolver } from "@/components/toolkit/ImagePreview/project_image";
import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import { t, type TranslationKey } from "@/i18n";

const LANDSCAPE_QUERY = "(min-aspect-ratio: 1)";
import { TOUCH_MEDIA_QUERY, isTouchDevice } from "@/utils/device";
import type { GitStatusEntry } from "@/app_store/git";
import { type Tab, evictAndAddTab } from "@/components/toolkit/Tabs/store";
import { ContextMenuStore } from "@/components/toolkit/ContextMenu/store";
import { MonacoEditorStore } from "@/components/toolkit/MonacoEditor/store";
import { PhysicalRepositoryStore, PhysicalRepositoryWorkspaceStore, ManagedRepositorySessionStore, ManagedRepositoryWorkspaceStore, ChangeEntryStore, RepositoryChangeStore, SandboxSessionStore, SandboxStore, ManagedRepositoryChangeSetStore, ManagedRepositoryCommitStore, ReturnedChangeStore, ResetApprovalStore } from "@/app_store/agent";
import { MergeConflictError, MergeRequiredError, IdentityRequiredError } from "@/app_store/errors";
import type { AgentSessionStore } from "@/app_store/agent";
import { deliveryCommits } from "@/app_store/overlay";
import { memberState } from "@/components/AgentPane/team/member";


export interface DiffContent {
    original: string;
    modified: string;
    language: string;
}

export type ReviewLoadState = "idle" | "loading" | "loaded" | "no-git" | "agent-offline";

// Inverse of RepositoryChange.from_labels()'s _LABEL_MARKER/_LABEL_TYPE tables
// (agent/agent/interfaces/repository/change.py) -- lets the UI keep using the
// old index_*/wt_* label vocabulary while the actual data now comes from the
// generated ChangeEntry (marker, type) pair.
const ENTRY_TO_LABEL: Record<string, string> = {
    "staged:added": "index_new",
    "staged:modified": "index_modified",
    "staged:deleted": "index_deleted",
    "staged:renamed": "index_renamed",
    "staged:typechange": "index_typechange",
    "untracked:added": "wt_new",
    "unstaged:modified": "wt_modified",
    "unstaged:deleted": "wt_deleted",
    "unstaged:renamed": "wt_renamed",
    "unstaged:typechange": "wt_typechange",
    "unstaged:unreadable": "wt_unreadable",
    "conflicted:modified": "conflicted",
    "resolved:modified":   "resolved",
};

function entryToLabel(entry: ChangeEntryStore): string {
    return ENTRY_TO_LABEL[`${entry.marker}:${entry.type}`] ?? entry.marker;
}

function changeToEntry(change: RepositoryChangeStore): GitStatusEntry {
    return { path: change.path, flags: 0, labels: change.entries.map(entryToLabel) };
}

// Only these two container variants (see @/app_store/agent/Session.generated's `container`
// union) carry a `changes`/stage/unstage/commit/revert/diff surface -- Sandbox (no repo
// detected) and ManagedRepositoryWorktree (not reachable as a top-level session container
// today) don't.
type GitContainer = PhysicalRepositoryWorkspaceStore | ManagedRepositoryWorkspaceStore;

function asGitContainer(container: unknown): GitContainer | null {
    if (container instanceof PhysicalRepositoryStore) return container.workspace;
    if (container instanceof ManagedRepositorySessionStore) return container.workspace;
    if (container instanceof PhysicalRepositoryWorkspaceStore || container instanceof ManagedRepositoryWorkspaceStore) return container;
    return null;
}

function asGitRepo(container: unknown): PhysicalRepositoryStore | ManagedRepositorySessionStore | null {
    if (container instanceof PhysicalRepositoryStore) return container;
    if (container instanceof ManagedRepositorySessionStore) return container;
    return null;
}

const EXT_TO_LANGUAGE: Record<string, string> = {
    ts: "typescript", tsx: "typescript",
    js: "javascript", jsx: "javascript", mjs: "javascript", cjs: "javascript",
    py: "python", rs: "rust", go: "go", java: "java", kt: "kotlin",
    cs: "csharp", cpp: "cpp", cc: "cpp", cxx: "cpp", c: "c", h: "c", hpp: "cpp",
    rb: "ruby", php: "php", swift: "swift",
    html: "html", htm: "html", css: "css", scss: "scss", less: "less",
    json: "json", jsonc: "json", yaml: "yaml", yml: "yaml",
    toml: "ini", xml: "xml", sql: "sql",
    sh: "shell", bash: "shell", zsh: "shell",
    md: "markdown", dockerfile: "dockerfile", tf: "hcl",
    proto: "protobuf", graphql: "graphql", gql: "graphql",
    lua: "lua", r: "r", scala: "scala",
};

function getLanguage(path: string): string {
    const filename = path.split("/").pop() ?? "";
    const lower = filename.toLowerCase();
    if (lower === "dockerfile") return "dockerfile";
    const ext = lower.split(".").pop() ?? "";
    return EXT_TO_LANGUAGE[ext] ?? "plaintext";
}


export type FileAction = "stage" | "unstage" | "revert";

// Review of a managed repo has two views of the pending work on the branch: raw file
// changes (stage / unstage / commit) and the list of changes handed in by agents.
export type ReviewMode = "changes" | "agent";

function asManagedWorkspace(container: unknown): ManagedRepositoryWorkspaceStore | null {
    if (container instanceof ManagedRepositorySessionStore) return container.workspace ?? null;
    if (container instanceof ManagedRepositoryWorkspaceStore) return container;
    return null;
}

// How long the summary of a submitted review, a pull or a push stays shown.
const SUBMIT_TOAST_MS = 10_000;
// The toast of a finished pull or push. `count`: commits that came in / went out; an agent that
// reports none gives null or undefined.
function syncToastText(action: "pull" | "push", count: number | null | undefined): string {
    if (count === null || count === undefined) return t(action === "pull" ? "review_pulled" : "review_pushed");
    if (count === 0) return t(action === "pull" ? "review_pull_up_to_date" : "review_push_nothing");
    const lang = appStore.settings.currentSettings?.language ?? "en";
    const cat = new Intl.PluralRules(lang === "ua" ? "uk" : lang).select(count);
    const form = cat === "one" ? "one" : cat === "few" ? "few" : "many";
    return t(`review_${action === "pull" ? "pulled" : "pushed"}_${form}`).replace("{n}", String(count));
}
// How long Reject all / Drop all waits for the decisions to arrive before leaving Submit to the user.
const SUBMIT_REPLAN_TIMEOUT_MS = 10_000;

export type SubmitMode = "uncommitted" | "commits";
export type SubmitOption = "land" | "request" | "reject" | "drop";
export type SubmitTone = "land" | "warn" | "danger";
interface SubmitOpts { mode?: SubmitMode; squash?: boolean; description?: string; message?: string; returnOnly?: boolean }
export interface SubmitModalState {
    sessionId: string;
    option: SubmitOption;
    mode: SubmitMode;
    squash: boolean;
    squashDescription: string | null;
    message: string;
}
// conflict_reason -> text: "your_edits" (vs your working copy), "change" (conflict markers in the change itself),
// "after" (comes after a change conflicted in itself; files = that one's), "change_after" (both: files = its own,
// {change} = the earlier conflicted change of the same chain);
// anything else ("branch") = doesn't apply to the branch.
const CONFLICT_TEXT: Record<string, TranslationKey> = {
    your_edits: "review_agent_conflict_edits",
    change: "review_agent_conflict_change",
    after: "review_agent_conflict_after",
    change_after: "review_agent_conflict_change_after",
};
const FIX_REASON: Record<string, TranslationKey> = {
    your_edits: "review_agent_fix_reason_edits",
    change: "review_agent_fix_reason_change",
    after: "review_agent_fix_reason_after",
    change_after: "review_agent_fix_reason_change_after",
};

export type ChangeStatus = "approved" | "rejected" | "conflict";

export interface ReviewSessionGroup {
    id: string;
    // The team task this delivery belongs to (its page opens from the header); none for a plain agent session.
    taskId: string | null;
    title: string;
    closed: boolean;
    busy: boolean;
    // Taken back by its task (not delivered): shown by the "show all" toggle, read-only.
    withdrawn: boolean;
    // Basic info, known while collapsed: how many changes wait, the last one's title.
    count: number;
    lastTitle: string;
    // Whether the changes below are loaded (the delivery was expanded: ManagedRepositoryChangeSet.load()).
    loaded: boolean;
    changes: ManagedRepositoryCommitStore[];
    // The delivery's combined diff (its base .. last handed-in change): each file once.
    files: RepositoryChangeStore[];
    paths: string[];
    // Returned at the last submit; the agent is reworking them (section locked until it hands in).
    returned: ReturnedChangeStore[];
    // The user's decisions in the combined view (each file's final diff), kept apart from the per-change ones.
    combined: { path: string; decision: string; reason: string }[];
    // Changes whose kept approval was reset by a rework that changed their own diff.
    resetApprovals: ResetApprovalStore[];
}

// Rejecting one file, a whole change, or every change of a session (one reason for all);
// dropping a whole change or every change of a session (reason optional).
export interface RejectTarget {
    sessionId: string;
    changeId: string | null;
    path: string | null;
    drop?: boolean;
}

// Asking for changes without rejecting a file: a comment for the agent, the delivery goes back as it is.
type Decision = { decision: string; reason: string } | null;

// A decision of the user that the server has not answered yet.
interface PendingDecision {
    id: number;
    value: Decision;
    // What the server may show until it has this one: its data at the click and the user's earlier
    // unanswered decisions. Anything else is somebody else's newer decision, which wins.
    known: string[];
}

const decisionSig = (d: Decision): string => d ? `${d.decision}\n${d.reason}` : "";

export type SetRun = "landing" | "returning" | "dropping";
export type SetAction = SetRun | "reworking" | "returned";

export class ReviewSectionStore {
    contextMenuStore = new ContextMenuStore();
    // One editor store per pane kind, as in the Code section (see CodeSectionStore).
    _recordedEditorStore = new MonacoEditorStore();
    _blockedEditorStore = new MonacoEditorStore();
    get monacoEditorStore(): MonacoEditorStore {
        return appStore.state.vaultMode ? this._blockedEditorStore : this._recordedEditorStore;
    }
    openTabs: Tab[] = [];
    // Tabs were just restored from the project: the stale ones are closed once the changes are known.
    private _pruneRestoredTabs = false;
    activeTabPath: string | null = null;
    diffContents: Map<string, DiffContent> = new Map();
    diffLoadingPaths: Set<string> = new Set();
    diffErrors: Set<string> = new Set();
    commitMessage: string = "";
    isCommitting: boolean = false;
    commitError: string | null = null;
    fileToRemove: string | null = null;
    // In-flight stage/unstage/revert per path; the row shows a preloader in place of its actions.
    pendingFileActions: Map<string, FileAction> = new Map();
    syncedFileWithNoChanges: string | null = null;
    isMobile: boolean = isTouchDevice();
    mdPreviewActive: boolean = false;
    isLandscape: boolean = window.matchMedia(LANDSCAPE_QUERY).matches;
    isPushing: boolean = false;
    isPulling: boolean = false;
    // Editable modified (right) side of the diff: live edits per path + mobile edit-mode gate.
    editedModified: Map<string, string> = new Map();
    editModes: Set<string> = new Set();
    isSavingReview: boolean = false;
    operationError: string | null = null;
    mergeRequired: boolean = false;
    isAborting: boolean = false;
    identityRequired: boolean = false;
    identityName: string = "";
    identityEmail: string = "";
    isSavingIdentity: boolean = false;
    _pendingCommitMessage: string | null = null;
    revertAllDialogOpen: boolean = false;
    private _pathsToRevert: string[] = [];
    // --- managed repo: handed-in agent changes ---
    // The section the user picked; null until then (the default applies: Agent changes if there are any).
    reviewMode: ReviewMode | null = null;
    // The section of this visit of Review, decided once its lists are known: it holds until Review
    // is left or the user picks another one. Null before that.
    openMode: ReviewMode | null = null;
    // "Show all" in the Agent changes header: also the deliveries that are not delivered (withdrawn).
    showAllSets: boolean = false;
    // The search box under the Agent changes header: shown, its text, and focus due (once, on opening).
    changeSearchOpen: boolean = false;
    changeQuery: string = "";
    changeSearchFocus: boolean = false;
    expandedChangeIds: Set<string> = new Set();
    // Deliveries start collapsed; holds the ones the user opened (kept while the page lives).
    expandedSessions: Set<string> = new Set();
    // Deliveries shown as a tree delivery > change > files (the icon in the header); others list
    // the delivery's files combined. Kept while the page lives.
    changeTreeSessions: Set<string> = new Set();
    submittingSession: string | null = null;
    // Actions on a whole delivery waiting for the server's answer (spinners):
    // "<sessionId>|reject-all" / "<sessionId>|drop-all".
    pendingKeys: Set<string> = new Set();
    // Decisions laid over the server's data, so that a file moves to its group at the click:
    // "c|<changeId>|<path>" (one change) and "s|<sessionId>|<path>" (combined view).
    pendingDecisions: Map<string, PendingDecision> = new Map();
    private _decisionId = 0;
    // Per delivery: the decisions are sent one after the other, in click order. Resolves to false
    // if one of them failed.
    private _decisionQueue: Map<string, Promise<boolean>> = new Map();
    // The Submit review modal (null = closed). squashDescription is the user's edit (null = follow the agent's).
    submitModal: SubmitModalState | null = null;
    rejectTarget: RejectTarget | null = null;
    rejectReason: string = "";
    // Summary shown after a submit.
    submitToast: { text: string } | null = null;
    private _submitTimer: ReturnType<typeof setTimeout> | null = null;
    // The action running on a change set, per set. Answered, it shows until the set's data has moved.
    actionRuns = new Map<string, { kind: SetRun; sig: string; answered: boolean }>();
    // Team sets just returned whose holder hasn't started yet: the server answers before its team
    // hands the return to the member.
    reworkHandoffs = new Set<string>();
    actionFailures = new Map<string, { kind: SetRun; text: string }>();
    failureShown: string | null = null;

    private _pendingSubmit: { sessionId: string; opts: SubmitOpts } | null = null;
    // Lazily-created sandbox session used to write edited files back to the repo
    // working tree; the workspace watcher then refreshes `changes`.
    private _sandboxSessionId: string | null = null;
    // Bumped on every diff-cache invalidation; in-flight _loadDiff calls from an
    // older generation drop their (stale) result instead of writing it back.
    private _diffGeneration: number = 0;
    // Vault mode: the one vault file shown (read-only), read through a session of the vault sandbox.
    vaultFilePath: string | null = null;
    private _vaultSessionId: string | null = null;
    private _vaultSessionSource: SandboxStore | null = null;
    private _vaultInitSeq: number = 0;
    // The vault file is editable like in the Code section: an edit buffer next to the saved baseline.
    vaultBuffers: Map<string, string> = new Map();
    vaultSaved: Map<string, string> = new Map();
    isSavingVault: boolean = false;

    private _disposers: (() => void)[] = [];
    private _disposed = false;

    constructor() {
        initComponentStore(this, { _recordedEditorStore: false, _blockedEditorStore: false, _disposers: false, _disposed: false, _decisionId: false, _decisionQueue: false });
        this._tabsLoaded = false;

        // Every expanded delivery has its full data loaded: also one published anew (a new set
        // object after a submit, a branch switch, a reconnect) while it stays expanded here.
        this._disposers.push(reaction(
            () => this.allChangeSets.filter(s => !s.loaded && this.expandedSessions.has(s.session_id)),
            pending => pending.forEach(s => this._setLoaded(s.session_id, true)),
            { fireImmediately: true },
        ));

        // Reworked changes come back open for the review (also after a reload, where nobody opened them).
        this._disposers.push(reaction(
            () => this.reviewSessions.filter(g => this.setAction(g) === "reworking").map(g => g.id),
            (now, before) => before.filter(id => !now.includes(id)).forEach(id => {
                const g = this.reviewSessions.find(x => x.id === id);
                if (!g || g.returned.length > 0 || this.expandedSessions.has(id)) return;
                this.toggleSessionCollapsed(id);
            }),
            { equals: comparer.structural },
        ));

        // A store created while an overlay is already selected (e.g. the Team section opened after the
        // Review's store was released) opens that overlay's delivery / change in its list too.
        const startOverlay = appStore.overlay.current;
        if (startOverlay) this._revealOverlay(startOverlay.sessionId, startOverlay.changeId);

        // The overlay changed (select, branch select, landing): show the active file in the new
        // version, and fetch its content there.
        this._disposers.push(reaction(
            () => appStore.overlay.current,
            (overlay, prev) => {
                // Dropped because its delivery / change is gone (landed, returned, dropped): the
                // Review stays where it is, the tabs of that version close (it no longer exists;
                // the tabs the branch itself shows stay) and the branch diffs are reloaded
                // (landing moved the branch).
                if (!overlay && prev && appStore.overlay.isGoneOverlay(prev)) {
                    this._invalidateDiffs();
                    this.closeTabs(this.openTabs.map(t => t.path).filter(p => !this._inBranchStatus(p)));
                    return;
                }
                if (overlay) this._revealOverlay(overlay.sessionId, overlay.changeId);
                const path = this.activeTabPath ?? this.syncedFileWithNoChanges ?? appStore.state.activeFilePath;
                if (!path) return;
                runInAction(() => { this.activeTabPath = null; this.syncedFileWithNoChanges = null; });
                this._showPath(path);
            }
        ));
        // A file leaves every delivery (also while another view is shown): its tab closes unless the
        // branch itself changes it.
        this._disposers.push(appStore.overlay.onFilesGone(files => {
            runInAction(() => this.closeTabs(files.map(f => f.path).filter(p => !this._inBranchStatus(p))));
        }));
        this._disposers.push(autorun(() => {
            const path = this.activeTabPath;
            // The overlay commit is read here so a new hand-in of the overlay reloads the file.
            if (path && appStore.overlay.currentRev) appStore.overlay.loadFile(path);
        }));

        // Each opening of Review (and of a project in it) decides the section anew: without own
        // changes it is Agent changes if there are any, whatever was picked before.
        this._disposers.push(reaction(
            () => appStore.state.currentSection === "review" ? appStore.project.selectedProjectId : null,
            () => { this.openMode = null; },
        ));
        this._disposers.push(autorun(() => {
            if (this.openMode !== null || appStore.state.currentSection !== "review" || appStore.state.vaultMode) return;
            if (appStore.project.isSelectingProject || this.loadState !== "loaded" || !appStore.git.changesKnown || !this.isManaged) return;
            untracked(() => runInAction(() => {
                this.openMode = this.totalChanges === 0 && this.handedInCount > 0 ? "agent" : this.effectiveMode;
            }));
        }));

        // Notification deep link (hand-in ready): show the agent changes.
        this._disposers.push(reaction(
            () => appStore.state.reviewModeRequest,
            (mode) => {
                if (!mode) return;
                this.setReviewMode(mode);
                runInAction(() => { appStore.state.reviewModeRequest = null; });
            },
            { fireImmediately: true },
        ));

        // Nothing left to commit: the identity form that a commit opened goes too.
        this._disposers.push(reaction(
            () => this.totalChanges === 0,
            empty => { if (empty && this.identityRequired && this.identityFor === "commit") this.dismissIdentity(); },
        ));

        const touchQuery = window.matchMedia(TOUCH_MEDIA_QUERY);
        const onTouchChange = (e: MediaQueryListEvent) => {
            runInAction(() => { this.isMobile = e.matches; });
        };
        touchQuery.addEventListener("change", onTouchChange);
        this._disposers.push(() => touchQuery.removeEventListener("change", onTouchChange));

        const landscapeQuery = window.matchMedia(LANDSCAPE_QUERY);
        const onLandscapeChange = (e: MediaQueryListEvent) => {
            runInAction(() => { this.isLandscape = e.matches; });
        };
        landscapeQuery.addEventListener("change", onLandscapeChange);
        this._disposers.push(() => landscapeQuery.removeEventListener("change", onLandscapeChange));

        // Load persisted tabs from project
        const project = appStore.project.selectedProject;
        if (project) {
            const rawPaths = this.isMobile ? (project.open_tabs_review_mobile ?? []) : (project.open_tabs_review ?? []);
            const maxTabs = this.isMobile
                ? (appStore.account.settings?.max_open_tabs_mobile ?? 2)
                : (appStore.account.settings?.max_open_tabs_desktop ?? 10);
            const savedPaths = rawPaths.length > maxTabs ? rawPaths.slice(rawPaths.length - maxTabs) : rawPaths;
            const rawActive = this.isMobile ? (project.active_tab_path_review_mobile || null) : (project.active_tab_path_review || null);
            const savedActive = rawActive && savedPaths.includes(rawActive) ? rawActive : (savedPaths[savedPaths.length - 1] ?? null);
            runInAction(() => {
                this.openTabs = savedPaths.map(path => ({
                    path,
                    label: path.split("/").filter(Boolean).pop() ?? path,
                }));
                this.activeTabPath = savedActive;
            });
        }
        this._tabsLoaded = true;
        this._pruneRestoredTabs = true;

        // Restored tabs are paths only and the overlay is not restored: the branch view is shown, so
        // a tab whose file is not a branch change would open an empty editor (its change was dropped,
        // landed or returned, or it lives in a delivery that is not selected now). They are closed
        // once, as soon as the branch changes are known. Later changes are handled by the overlay
        // reaction above.
        this._disposers.push(reaction(
            () => this._pruneRestoredTabs && this.loadState === "loaded",
            ready => {
                if (!ready) return;
                runInAction(() => { this._pruneRestoredTabs = false; });
                this.closeTabs(this.openTabs.map(t => t.path).filter(p => !this._inBranchStatus(p)));
            },
            { fireImmediately: true },
        ));

        // Save tabs when they change
        this._disposers.push(reaction(
            () => this.openTabs.map(t => t.path).join(",") + "|" + (this.activeTabPath ?? ""),
            () => {
                if (!this._tabsLoaded) return;
                const real = this.openTabs.map(t => t.path);
                appStore.project.updateReviewOpenTabs(
                    real,
                    this.activeTabPath && real.includes(this.activeTabPath) ? this.activeTabPath : (real[real.length - 1] ?? null),
                    this.isMobile,
                );
            }
        ));

        // Reload tabs when project changes
        this._disposers.push(reaction(
            () => appStore.project.selectedProjectId,
            () => {
                this._tabsLoaded = false;
                const project = appStore.project.selectedProject;
                const rawPaths = project
                    ? (this.isMobile ? (project.open_tabs_review_mobile ?? []) : (project.open_tabs_review ?? []))
                    : [];
                const maxTabs = this.isMobile
                    ? (appStore.account.settings?.max_open_tabs_mobile ?? 2)
                    : (appStore.account.settings?.max_open_tabs_desktop ?? 10);
                const savedPaths = rawPaths.length > maxTabs ? rawPaths.slice(rawPaths.length - maxTabs) : rawPaths;
                const rawActive = project
                    ? (this.isMobile ? (project.active_tab_path_review_mobile || null) : (project.active_tab_path_review || null))
                    : null;
                const savedActive = rawActive && savedPaths.includes(rawActive) ? rawActive : (savedPaths[savedPaths.length - 1] ?? null);
                runInAction(() => {
                    this.openTabs = savedPaths.map(path => ({
                        path,
                        label: path.split("/").filter(Boolean).pop() ?? path,
                    }));
                    this.activeTabPath = savedActive;
                });
                this._invalidateDiffs();
                this._tabsLoaded = true;
                this._pruneRestoredTabs = true;
            }
        ));

        // Invalidate diff cache when git status changes so diffs stay accurate.
        // Also: if the currently-displayed "no changes" file just appeared in git
        // status (e.g. user saved it), auto-switch to showing its diff.
        // last_modified is included so saves to already-modified files (same labels)
        // still invalidate the diff cache. Reloading is left to the reaction below.
        this._disposers.push(reaction(
            () => this.loadState + "#" + this._changes.map(c => c.path + ":" + c.last_modified + ":" + changeToEntry(c).labels.join(",")).join("|"),
            () => {
                console.log(`[ReviewSectionStore] git status changed, clearing diff cache`, {
                    staged: this.stagedEntries.length,
                    unstaged: this.unstagedEntries.length,
                    untracked: this.untrackedEntries.length,
                    activeTabPath: this.activeTabPath,
                });
                const noChangesPath = this.syncedFileWithNoChanges;
                if (noChangesPath && this._changes.some(c => c.path === noChangesPath)) {
                    runInAction(() => {
                        this.syncedFileWithNoChanges = null;
                        this._addTab(noChangesPath);
                        this.activeTabPath = noChangesPath;
                    });
                }
                this._invalidateDiffs();
            }
        ));

        // Keep a diff loaded for every changed file
        // plus the active tab. Self-healing: whatever cleared the cache (project
        // switch, git status change, agent reconnect, stale result dropped), any
        // path without a diff, in-flight load or error gets (re)loaded.
        this._disposers.push(reaction(
            () => {
                if (this.loadState !== "loaded") return [];
                const paths = new Set(this._changes.map(c => c.path));
                const shown = this.syncedFileWithNoChanges ?? this.activeTabPath;
                if (shown) paths.add(shown);
                return [...paths].filter(p => !this.diffContents.has(p) && !this.diffLoadingPaths.has(p) && !this.diffErrors.has(p));
            },
            (missing) => { for (const path of missing) this._loadDiff(path); },
            { fireImmediately: true, equals: comparer.structural }
        ));

        // Diffs that failed while the agent was restarting or signing in are retried once it is back
        // (connection restored or a new container object): clearing the errors lets the reaction above reload them.
        this._disposers.push(reaction(
            () => appStore.agent.isConnected && appStore.agent.session.container,
            (ready) => { if (ready && this.diffErrors.size) runInAction(() => { this.diffErrors = new Set(); }); }
        ));

        this._disposers.push(reaction(
            () => appStore.state.repoActionRequest,
            (req) => { if (req) this._runRepoAction(req.action); }
        ));

        // Direct open-in-review request from AgentPane widgets (bypasses git status check).
        this._disposers.push(reaction(
            () => appStore.state.openInReviewRequest,
            (req) => {
                if (!req) return;
                appStore.state.setActiveFilePath(req.path);
                if (this.isMobile) {
                    runInAction(() => { this.mobileAccordionIndex = 1; });
                }
            }
        ));

        // Sync active file from CodeSection: when global state changes to a relative
        // path that exists in git status, open/switch to that diff.
        this._disposers.push(reaction(
            () => appStore.state.activeFilePath,
            (relativePath) => {
                if (!relativePath) return;
                if (appStore.state.vaultMode) this._showVaultFile(relativePath);
                else this._showPath(relativePath, appStore.state.activeFileReveal);
            }
        ));

        // Vault mode: its file is read through its own session; leaving the mode drops the file and the session.
        this._disposers.push(reaction(
            () => appStore.state.vaultMode ? (appStore.agent.session.vault_sandbox ?? null) : null,
            (source) => {
                this._releaseVaultSession();
                if (source) void this._initVaultSession(source);
                else runInAction(() => { this.vaultFilePath = null; });
            },
            { fireImmediately: true }
        ));
        // Same sync rule as the Code section: the buffer follows the file on disk, unless it holds unsaved edits.
        this._disposers.push(autorun(() => {
            const path = this.vaultFilePath;
            const content = path ? this._vaultSession?.files[path] : undefined;
            if (!path || content === undefined) return;
            const saved = untracked(() => this.vaultSaved.get(path));
            const current = untracked(() => this.vaultBuffers.get(path));
            if (content === saved && current !== undefined && current !== saved) return;
            runInAction(() => { this.vaultBuffers.set(path, content); this.vaultSaved.set(path, content); });
        }));
        this._disposers.push(reaction(
            () => ({ session: this._vaultSession, path: this.vaultFilePath }),
            ({ session, path }) => { if (session) void session.watch_files(path ? [path] : []); },
        ));
    }

    // Called when the last view of this store is gone. Without it the store went on answering
    // requests beside the next one, and one click pulled twice.
    dispose() {
        this._disposed = true;
        this._disposers.forEach(d => d());
        this._disposers = [];
        this.dismissSubmitToast();
        this._releaseVaultSession();
    }

    get mobileAccordionIndex() { return appStore.state.mobileAccordionIndex; }
    set mobileAccordionIndex(v: number) { appStore.state.mobileAccordionIndex = v; }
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

    setSplitSizes(sizes: number[]) {
        appStore.account.setListSplitSizes(sizes);
    }

    setActiveTab(path: string) {
        appStore.state.setActiveFilePath(path);
        this._showPath(path);
    }

    private _tabsLoaded!: boolean;

    setReviewMode(mode: ReviewMode) {
        this.reviewMode = mode;
        this.openMode = mode;
    }

    setAccordionIndex(i: number) {
        this.setReviewMode(i === 1 ? "agent" : "changes");
    }

    setSubmitOption(option: SubmitOption) {
        if (this.submitModal) this.submitModal.option = option;
    }

    setSubmitSquash(on: boolean) {
        if (this.submitModal) this.submitModal.squash = on;
    }

    setSubmitMessage(v: string) {
        if (this.submitModal) this.submitModal.message = v;
    }

    setSubmitSquashDescription(v: string) {
        if (this.submitModal) this.submitModal.squashDescription = v;
    }

    setSubmitMode(mode: SubmitMode) {
        if (this.submitModal) this.submitModal.mode = mode;
    }

    // Without a saved width the sidebar gets a fixed 340px (long branch, session and file names stay readable);
    // the diff area takes the rest.
    get splitSizes(): (number | string)[] {
        return appStore.account.listSplitSizes;
    }

    commitSplitSizes() {
        appStore.account.commitSizesDraft("ui_split_sizes");
    }

    async commit() {
        // A merge commit can proceed with no typed message (use a sensible default);
        // a normal commit still requires one.
        const msg = this.commitMessage.trim() || (this.isMerging ? "Merge branch" : "");
        if (!msg || this.isCommitting) return;
        const container = asGitContainer(appStore.agent.session.container);
        if (!container) return;
        this.isCommitting = true;
        this.commitError = null;
        try {
            // No manual patch: commit reassigns `changes` server-side, which streams back
            // as a live session_change patch (see @/api/handlers/session.ts).
            await appStore.state.trackRepoAction(() => container.commit(msg));
            this.commitMessage = "";
        } catch (e: any) {
            if (e instanceof IdentityRequiredError) {
                this._pendingCommitMessage = msg;
                this.identityRequired = true;
            } else {
                this.commitError = e?.message ?? "Commit failed";
            }
        } finally {
            this.isCommitting = false;
        }
    }

    /** Vault mode: open a file of the vault browser (shared with the Code section through the active file). */
    openVaultFile(path: string) {
        appStore.state.setActiveFilePath(path);
        this._showVaultFile(path);
    }

    openSubmitModal(sessionId: string) {
        const g = this.reviewSessions.find(x => x.id === sessionId);
        const returning = !!g && this.sessionCounts(g).ret > 0;
        this.submitModal = { sessionId, option: returning ? "request" : "land", mode: "commits", squash: false, squashDescription: null, message: "" };
    }

    // The end of the last land / return. Landing reflows the list under the finger: a tap meant for the
    // modal's button must not open a file of another delivery (it would switch the explorer's version).
    private _submitEndedAt = 0;
    private _justSubmitted(): boolean { return Date.now() - this._submitEndedAt < 1000; }

    // One file of a handed-in change: the change becomes the current overlay.
    openChangeFile(changeId: string, file: string) {
        if (this._justSubmitted()) return;
        const sessionId = this._setOf(changeId)?.session_id;
        if (sessionId === undefined) return;
        appStore.overlay.set(sessionId, changeId);
        appStore.state.setActiveFilePath(file);
        this._showPath(file);
    }

    // One file of a section's combined diff: the delivery becomes the current overlay.
    openTaskFile(sessionId: string, file: string) {
        if (this._justSubmitted()) return;
        appStore.overlay.set(sessionId, "");
        appStore.state.setActiveFilePath(file);
        this._showPath(file);
    }

    closeVaultFile() {
        this.vaultFilePath = null;
        appStore.state.setActiveFilePath(null);
        if (this.isMobile) this.mobileAccordionIndex = 0;
    }

    closeTab(path: string) {
        const index = this.openTabs.findIndex(t => t.path === path);
        if (index === -1) return;
        const next = this.openTabs.filter(t => t.path !== path);
        this.openTabs = next;
        if (this.activeTabPath === path) {
            const newPath = next[index]?.path ?? next[index - 1]?.path ?? null;
            this.activeTabPath = newPath;
            appStore.state.setActiveFilePath(newPath);
        }
        if (this.isMobile && next.length === 0) {
            this.mobileAccordionIndex = 0;
        }
    }

    // The branch's own changes list has the file (a tab opened in an overlay may have none).
    private _inBranchStatus(path: string): boolean {
        return [
            ...this.conflictEntries,
            ...this.resolvedConflictEntries,
            ...this.stagedEntries,
            ...this.unstagedEntries,
            ...this.untrackedEntries,
        ].some(e => e.path === path);
    }

    // Closes several tabs at once; when the active one is among them the nearest remaining tab
    // takes over (same pick as closeTab), so the selection moves once, not tab by tab. Only for tabs
    // that close on their own (their file is gone): on a phone the diff pane is never opened for the
    // tab that takes over, and losing the shown diff goes back to the list of remaining changes.
    closeTabs(paths: string[]) {
        const gone = new Set(paths);
        if (!this.openTabs.some(t => gone.has(t.path))) return;
        const active = this.activeTabPath;
        const old = this.openTabs;
        const next = old.filter(t => !gone.has(t.path));
        this.openTabs = next;
        if (active && gone.has(active)) {
            const index = old.findIndex(t => t.path === active);
            const newPath = old.slice(index + 1).find(t => !gone.has(t.path))?.path
                ?? old.slice(0, index).reverse().find(t => !gone.has(t.path))?.path ?? null;
            this.activeTabPath = newPath;
            appStore.state.setActiveFilePath(newPath, undefined, false);
        }
        // The pane index is shared with the Code section: only move it while the Review is shown.
        const lostShown = !!active && gone.has(active) && appStore.state.currentSection === "review";
        if (this.isMobile && (next.length === 0 || lostShown)) this.mobileAccordionIndex = 0;
    }

    closeAllTabs() {
        this.openTabs = [];
        this.activeTabPath = null;
        if (this.isMobile) {
            this.mobileAccordionIndex = 0;
        }
    }

    closeAllTabsExceptActive() {
        if (!this.activeTabPath) return;
        this.openTabs = this.openTabs.filter(t => t.path === this.activeTabPath);
    }

    closeSubmitModal() {
        this.submitModal = null;
    }

    /** The tab strip in vault mode: the single open vault file. */
    get vaultTabs(): Tab[] {
        const path = this.vaultFilePath;
        if (!path) return [];
        return [{ path, label: `vault:${path.split("/").filter(Boolean).pop() ?? path}`, isVault: true }];
    }

    /** Content of the shown vault file (with unsaved edits); undefined while it loads. */
    get vaultFileContent(): string | undefined {
        const path = this.vaultFilePath;
        return path ? this.vaultBuffers.get(path) : undefined;
    }

    /** The shown vault file as last read from / written to the vault. */
    get vaultSavedContent(): string | undefined {
        const path = this.vaultFilePath;
        return path ? this.vaultSaved.get(path) : undefined;
    }

    get isVaultDirty(): boolean {
        return this.vaultFileContent !== this.vaultSavedContent;
    }

    /** The vault file can be edited (on mobile after toggling edit mode), as in the Code section. */
    get vaultEditable(): boolean {
        const path = this.vaultFilePath;
        if (!path || this.vaultFileContent === undefined || this.overlayActive) return false;
        return !this.isMobile || this.editModes.has(path);
    }

    onVaultChange(content: string) {
        const path = this.vaultFilePath;
        if (path && this.vaultEditable) this.vaultBuffers.set(path, content);
    }

    async saveVaultFile() {
        const path = this.vaultFilePath;
        const session = this._vaultSession;
        const content = path ? this.vaultBuffers.get(path) : undefined;
        if (!path || content === undefined || this.isSavingVault) return;
        runInAction(() => { this.isSavingVault = true; this.operationError = null; });
        try {
            if (!session) throw new Error("No sandbox");
            await session.write_file(path, content);
            runInAction(() => { this.vaultSaved.set(path, content); });
        } catch (e: any) {
            // The buffer stays dirty, so the edit is not lost.
            runInAction(() => { this.operationError = e?.message ?? "Save failed"; });
        } finally {
            runInAction(() => { this.isSavingVault = false; });
        }
    }

    get vaultFileLanguage(): string {
        return this.vaultFilePath ? getLanguage(this.vaultFilePath) : "plaintext";
    }

    // Open/switch to `relativePath` in this section. Idempotent. Called by the
    // activeFilePath reaction (sync from CodeSection) AND directly by selectFile/
    // setActiveTab: the reaction only fires when activeFilePath *changes*, so clicking
    // the file that is already globally active (e.g. CodeSection restored it after a
    // refresh, or its review tab was closed) would otherwise do nothing.
    // reveal: on a phone, also switch to the diff pane.
    _showPath(relativePath: string, reveal: boolean = true) {
        if (appStore.state.vaultMode) return;
        // A click on a file whose diff failed retries it (the self-healing reaction reloads it).
        if (this.diffErrors.has(relativePath)) runInAction(() => { this.diffErrors.delete(relativePath); });
        if (relativePath === this.activeTabPath) {
            // Already shown: on mobile the editor may be collapsed (user went back to
            // the list), so re-clicking the same file must bring the editor back.
            if (this.isMobile && reveal) this.mobileAccordionIndex = 1;
            return;
        }
        // In an overlay any file can be shown (it has no entry in the branch's git status).
        if (appStore.overlay.current) {
            this.syncedFileWithNoChanges = null;
            this._addTab(relativePath);
            this.activeTabPath = relativePath;
            if (this.isMobile && reveal) this.mobileAccordionIndex = 1;
            return;
        }
        if (!this._inBranchStatus(relativePath)) {
            this.syncedFileWithNoChanges = relativePath;
            this.activeTabPath = null;
            if (this.isMobile && reveal) this.mobileAccordionIndex = 1;
            return;
        }
        this.syncedFileWithNoChanges = null;
        this._addTab(relativePath);
        this.activeTabPath = relativePath;
        if (this.isMobile && reveal) this.mobileAccordionIndex = 1;
    }

    get loadState(): ReviewLoadState {
        if (!appStore.project.selectedProject) return "idle";
        if (!appStore.agent.isConnected) return "agent-offline";
        // Reconnected, new container not here yet: the one in the session is the old one.
        if (appStore.agent.awaitingInitialState || !appStore.agent.session.container) return "loading";
        return asGitContainer(appStore.agent.session.container) ? "loaded" : "no-git";
    }

    get currentBranch(): string | null {
        const container = asGitContainer(appStore.agent.session.container);
        if (!container) return null;
        return container.name;
    }

    // Conflicted files (from the `conflicted` GIT_STATUS marker) get their own
    // group and are excluded from the staged/unstaged/untracked groups below.
    get conflictEntries(): GitStatusEntry[] {
        return this._changes.map(changeToEntry).filter(e => e.labels.includes("conflicted"));
    }

    // Why a change is conflicted, for the Review row (status tooltip + notice).
    conflictText(ch: ManagedRepositoryCommitStore): string {
        return this._conflictText(ch, CONFLICT_TEXT[ch.conflict_reason] ?? "review_agent_conflict_branch");
    }

    get resolvedConflictEntries(): GitStatusEntry[] {
        return this._changes.map(changeToEntry).filter(e => e.labels.includes("resolved"));
    }

    get stagedEntries(): GitStatusEntry[] {
        return this._changes.map(changeToEntry).filter(e => !e.labels.includes("conflicted") && e.labels.some(l => l.startsWith("index_")));
    }

    get unstagedEntries(): GitStatusEntry[] {
        return this._changes.map(changeToEntry).filter(e => !e.labels.includes("conflicted") && e.labels.some(l => l.startsWith("wt_") && l !== "wt_new"));
    }

    get untrackedEntries(): GitStatusEntry[] {
        return this._changes.map(changeToEntry).filter(e => !e.labels.includes("conflicted") && e.labels.includes("wt_new"));
    }

    get totalChanges(): number {
        return this._changes.length;
    }

    // MERGE_HEAD is set — a merge commit must be made to complete, even when
    // resolving the conflict left no net change (e.g. resolved to "ours").
    get isMerging(): boolean {
        return asGitContainer(appStore.agent.session.container)?.pending_merge ?? false;
    }

    get isActiveDirty(): boolean {
        const path = this.activeTabPath;
        if (!path || !this.editedModified.has(path)) return false;
        return this.editedModified.get(path) !== (this.diffContents.get(path)?.modified ?? "");
    }

    get isRepoBusy(): boolean {
        return appStore.state.isRepoActionInProgress || !appStore.git.changesKnown;
    }

    // --- managed repo: handed-in agent changes -----------------------------------

    get isManaged(): boolean {
        return asManagedWorkspace(appStore.agent.session.container) !== null;
    }

    // A section is locked while its agent reworks returned changes (until it hands in, its
    // session is closed, mrgr restarts or the user stops waiting): no decisions, no submit.
    isLocked(g: ReviewSessionGroup): boolean {
        // "returned": nobody works on it, so the user decides again (nobody ends in a dead end).
        const action = this.setAction(g);
        return g.withdrawn || (action !== null && action !== "returned");
    }

    // What the set's header shows. A rework nobody works on (agent stopped or gone, team member
    // idle) is no longer running: "returned".
    setAction(g: ReviewSessionGroup): SetAction | null {
        const run = this.actionRuns.get(g.id);
        // A landed or dropped set can be published empty before it leaves the list: still running.
        if (run && (!run.answered || run.sig === this._setSignature(g.id) || (run.kind !== "returning" && g.changes.length === 0))) return run.kind;
        if (g.returned.length === 0) return null;
        const working = this._agentSession(g.id) ? g.busy : (this.reworkHandoffs.has(g.id) || this._holderState(g.id) === "working");
        return !g.closed && working ? "reworking" : "returned";
    }

    private _setSignature(sessionId: string): string {
        const s = this.changeSets.find(x => x.session_id === sessionId);
        return s ? [s.returned.length, s.handed_in_at, ...deliveryCommits(s).map(c => c.commit_id)].join("|") : "";
    }

    private _startRun(sessionId: string, kind: SetRun) {
        runInAction(() => {
            this.actionFailures.delete(sessionId);
            this.actionRuns.set(sessionId, { kind, sig: this._setSignature(sessionId), answered: false });
        });
    }

    private _endRun(sessionId: string, failure?: unknown) {
        runInAction(() => {
            const run = this.actionRuns.get(sessionId);
            if (!run) return;
            if (failure === undefined) this.actionRuns.set(sessionId, { ...run, answered: true });
            else {
                this.actionRuns.delete(sessionId);
                this.actionFailures.set(sessionId, { kind: run.kind, text: (failure as any)?.message ?? String(failure) });
            }
        });
    }

    showFailure(sessionId: string | null) {
        this.failureShown = sessionId;
    }

    // Conflict check of a change still running (second load step): its conflict flags are not known yet.
    isChecking(ch: ManagedRepositoryCommitStore | undefined): boolean {
        return ch?.conflict_state === "pending";
    }

    // Some change of the delivery is still being checked.
    isSessionChecking(g: ReviewSessionGroup): boolean {
        return g.changes.some(c => this.isChecking(c));
    }

    isPending(key: string): boolean {
        return this.pendingKeys.has(key);
    }

    isPendingSession(sessionId: string): boolean {
        return this.isPending(`${sessionId}|reject-all`) || this.isPending(`${sessionId}|drop-all`) || this.isPending(`${sessionId}|request-changes`);
    }

    isSessionCollapsed(id: string): boolean {
        return !this.expandedSessions.has(id);
    }

    isChangeTree(id: string): boolean {
        return this.changeTreeSessions.has(id);
    }

    isChangeExpanded(changeId: string): boolean {
        return this.expandedChangeIds.has(changeId);
    }

    // True when the current merge is a pull-merge AND local changes were stashed
    // before the pull, meaning a second merge/conflict phase may follow after commit.
    get pendingStashMerge(): boolean {
        const c = asGitContainer(appStore.agent.session.container);
        return c instanceof PhysicalRepositoryWorkspaceStore ? (c.pending_stash_merge ?? false) : false;
    }

    // Re-applying the pre-pull stash conflicted (2nd merge phase).
    get stashConflict(): boolean {
        const c = asGitContainer(appStore.agent.session.container);
        return c instanceof PhysicalRepositoryWorkspaceStore ? (c.stash_conflict ?? false) : false;
    }

    // Engine-decided: staged changes or pending merge commit present.
    get canCommit(): boolean {
        return asGitContainer(appStore.agent.session.container)?.can_commit ?? false;
    }

    get canAbort(): boolean {
        return asGitContainer(appStore.agent.session.container)?.pending_merge ?? false;
    }

    canSubmit(g: ReviewSessionGroup): boolean {
        const n = this.sessionCounts(g);
        return g.loaded && !this.isSessionChecking(g) && !this.isRepoBusy && this.submittingSession === null && !this.isLocked(g) && n.blocked === 0 && n.land + n.ret > 0;
    }

    // Whether the active file may be edited at all (worktree diff). On mobile it
    // still requires toggling edit mode, mirroring CodeSection.
    get activeEditable(): boolean {
        if (!this.activeTabPath || this._activeStagedView || this.overlayActive) return false;
        if (this.isMobile && !this.editModes.has(this.activeTabPath)) return false;
        return true;
    }

    // True when the active file is a worktree diff that edit mode could enable
    // (used to show the mobile edit toggle).
    get activeCanEdit(): boolean {
        if (appStore.state.vaultMode) return !!this.vaultFilePath && this.vaultFileContent !== undefined && !this.overlayActive;
        return !!this.activeTabPath && !this._activeStagedView && !this.overlayActive;
    }

    get activeInEditMode(): boolean {
        if (appStore.state.vaultMode) return !this.isMobile || (!!this.vaultFilePath && this.editModes.has(this.vaultFilePath));
        return !this.isMobile || (!!this.activeTabPath && this.editModes.has(this.activeTabPath));
    }

    get activeChangeTab(): { changeId: string; file: string } | null {
        const o = appStore.overlay.current;
        if (!o?.changeId || !this.activeTabPath) return null;
        return { changeId: o.changeId, file: this.activeTabPath };
    }

    get activeTaskTab(): { sessionId: string; file: string } | null {
        const o = appStore.overlay.current;
        if (!o || o.changeId || !this.activeTabPath) return null;
        return { sessionId: o.sessionId, file: this.activeTabPath };
    }

    /** The file shown without changes (opened in the branch, not in git status): its content,
     * equal on both sides so the diff has no lines. Undefined while loading / unreadable. */
    get unchangedFileDiff(): DiffContent | undefined {
        const path = this.syncedFileWithNoChanges;
        return path ? this.diffContents.get(path) : undefined;
    }

    /** The shown file is not in the branch: the pane says so instead of an empty diff. */
    get isShownFileNotInBranch(): boolean {
        const path = this.syncedFileWithNoChanges ?? this.activeTabPath;
        return !!path && appStore.overlay.isOnlyInOverlay(path, this.diffContents.get(path)?.modified);
    }

    /** An overlay (delivery / change) is shown instead of the branch: diffs are against its base, read-only. */
    get overlayActive(): boolean {
        return appStore.overlay.current !== null;
    }

    /** The active file's diff in the current overlay (undefined while loading). A file the overlay
     * does not change has equal sides (no diff lines); a deleted one has an empty modified side. */
    get overlayDiff(): { original: string; modified: string; language: string } | undefined {
        const path = this.activeTabPath;
        const f = appStore.overlay.currentFile(path);
        if (!path || !f) return undefined;
        return { original: f.original_exists ? f.original : "", modified: f.modified_exists ? f.modified : "", language: getLanguage(path) };
    }

    // Modified-side value shown in the diff: live edits if any, else the loaded diff.
    get modifiedValue(): string {
        const path = this.activeTabPath;
        if (!path) return "";
        if (this.overlayActive) return this.overlayDiff?.modified ?? "";
        if (this.editedModified.has(path)) return this.editedModified.get(path)!;
        return this.diffContents.get(path)?.modified ?? "";
    }

    onModifiedChange(content: string) {
        if (this.activeTabPath) this.editedModified.set(this.activeTabPath, content);
    }

    toggleEditMode() {
        const path = appStore.state.vaultMode ? this.vaultFilePath : this.activeTabPath;
        if (!path) return;
        if (this.editModes.has(path)) this.editModes.delete(path);
        else this.editModes.add(path);
    }

    toggleShowAllSets() {
        this.showAllSets = !this.showAllSets;
    }

    // Closing drops the query, so the list is whole again.
    toggleChangeSearch() {
        this.changeSearchOpen = !this.changeSearchOpen;
        this.changeSearchFocus = this.changeSearchOpen;
        this.changeQuery = "";
    }

    setChangeQuery(query: string) {
        this.changeQuery = query;
    }

    changeSearchFocused() {
        this.changeSearchFocus = false;
    }

    toggleSessionCollapsed(id: string) {
        const next = new Set(this.expandedSessions);
        const expand = !next.has(id);
        if (expand) next.add(id); else next.delete(id);
        this.expandedSessions = next;
        this._setLoaded(id, expand);
    }

    // Collapses every change set (and the changes opened inside them); unloads the ones that were open.
    collapseAllSets() {
        const open = [...this.expandedSessions];
        this.expandedSessions = new Set();
        this.expandedChangeIds = new Set();
        open.forEach(id => this._setLoaded(id, false));
    }

    toggleChangeTree(id: string) {
        const next = new Set(this.changeTreeSessions);
        if (next.has(id)) next.delete(id); else next.add(id);
        this.changeTreeSessions = next;
    }

    toggleChangeExpanded(changeId: string) {
        const next = new Set(this.expandedChangeIds);
        if (next.has(changeId)) next.delete(changeId); else next.add(changeId);
        this.expandedChangeIds = next;
    }

    // Live conflict regions for the active file, read from the streamed `conflicts`
    // model -- used by the Monaco merge-conflict CodeLens.
    getActiveConflicts(): any[] {
        const path = this.activeTabPath;
        if (!path) return [];
        const ws: any = asGitContainer(appStore.agent.session.container);
        return ws?.conflicts?.find((c: any) => c.path === path)?.regions ?? [];
    }

    /** The file shown is an image: ImagePreview shows its bytes instead of a text diff. */
    get shownIsImage(): boolean {
        return isImagePath(this.syncedFileWithNoChanges ?? this.activeTabPath);
    }

    /** Reads the shown image's bytes: the overlay's version, else the working copy through the sandbox session. */
    get imageLoader(): (() => Promise<any> | null) | null {
        const path = this.syncedFileWithNoChanges ?? this.activeTabPath;
        return path ? this._imageLoader(path) : null;
    }

    /** Loads the project pictures named in the file shown (markdown preview). */
    get shownImageResolver(): ImageResolver | undefined {
        const vault = appStore.state.vaultMode;
        const file = vault ? this.vaultFilePath : this.syncedFileWithNoChanges ?? this.activeTabPath;
        if (!file) return undefined;
        // Read here so that a new resolver (with an empty cache) follows a change of what is read from.
        void [this.overlayActive, appStore.overlay.currentRev, vault && this._vaultSession];
        return imageResolver(file, path => this._imageLoader(path));
    }

    private _imageLoader(path: string): (() => Promise<any>) | null {
        if (this.overlayActive) return appStore.overlay.imageLoader(path, MAX_IMAGE_BYTES);
        return async () => {
            const session = appStore.state.vaultMode ? this._vaultSession : await this._writeSession();
            if (!session) throw new Error("No sandbox");
            return session.read_file(path, MAX_IMAGE_BYTES, true);
        };
    }

    async saveActive() {
        if (appStore.state.vaultMode) return this.saveVaultFile();
        const path = this.activeTabPath;
        if (!path || this.isSavingReview) return;
        const content = this.editedModified.get(path) ?? this.diffContents.get(path)?.modified;
        if (content === undefined) return;
        this.isSavingReview = true;
        this.operationError = null;
        try {
            const session = await this._writeSession();
            if (!session) throw new Error("No sandbox");
            await session.write_file(path, content);
            // Clear in-memory edits so modifiedValue falls back to freshly-reloaded
            // diffContents (the workspace watcher fires shortly and reloads the diff).
            runInAction(() => { this.editedModified.delete(path); });
        } catch (e: any) {
            this.operationError = e?.message ?? "Save failed";
        } finally {
            this.isSavingReview = false;
        }
    }

    // The action waiting for the identity, in the order saveIdentity resumes them.
    get identityFor(): "submit" | "commit" | "merge" {
        if (this._pendingSubmit !== null) return "submit";
        return this._pendingCommitMessage !== null ? "commit" : "merge";
    }

    // Save the committer identity, then resume the action that required it.
    async saveIdentity() {
        const container = asGitRepo(appStore.agent.session.container);
        const name = this.identityName.trim();
        const email = this.identityEmail.trim();
        if (!container || this.isSavingIdentity || !name || !email) return;
        this.isSavingIdentity = true;
        try {
            await appStore.state.trackRepoAction(() => container.set_identity(name, email));
            this.identityRequired = false;
            if (this._pendingSubmit !== null) {
                const pending = this._pendingSubmit;
                this._pendingSubmit = null;
                await this._submit(pending.sessionId, pending.opts);
            } else if (this._pendingCommitMessage !== null) {
                const msg = this._pendingCommitMessage;
                this._pendingCommitMessage = null;
                const ws = asGitContainer(appStore.agent.session.container);
                if (ws) await appStore.state.trackRepoAction(() => ws.commit(msg));
                this.commitMessage = "";
            } else {
                await this.pull(true);
            }
        } catch (e: any) {
            this.operationError = e?.message ?? "Failed to set identity";
        } finally {
            this.isSavingIdentity = false;
        }
    }

    get projectName(): string | null {
        return appStore.project.selectedProject?.name ?? null;
    }

    get projectRelPath(): string | null {
        return appStore.project.selectedProject?.relative_path ?? null;
    }

    // The path shown highlighted in the sidebar (active tab)
    get selectedFilePath(): string | null {
        return this.activeTabPath;
    }

    // Run a repo action requested from BranchSelect's menu. The outcome banners live
    // here, so jump to Review when there's something to show.
    async _runRepoAction(action: "push" | "pull" | "reset" | "refresh") {
        if (action === "push") await this.push();
        else if (action === "pull") await this.pull();
        else if (action === "refresh") await this.refresh();
        else await this.reset();
        if (this.operationError || this.mergeRequired || this.identityRequired) {
            appStore.state.requestSection("review");
        }
    }

    async reset() {
        const container = asGitContainer(appStore.agent.session.container);
        if (!container) return;
        this.operationError = null;
        try {
            await appStore.state.trackRepoAction(() => container.reset());
        } catch (e: any) {
            this.operationError = e?.message ?? "Reset failed";
        }
    }

    async refresh() {
        const container = asGitContainer(appStore.agent.session.container);
        if (!container) return;
        this.operationError = null;
        try {
            await appStore.state.trackRepoAction(() => container.refresh());
        } catch (e: any) {
            this.operationError = e?.message ?? "Refresh failed";
        }
    }

    dismissError() {
        this.operationError = null;
    }

    dismissMergeRequired() {
        this.mergeRequired = false;
    }

    dismissIdentity() {
        this.identityRequired = false;
        this._pendingCommitMessage = null;
        this._pendingSubmit = null;
    }

    dismissSubmitToast() {
        if (this._submitTimer) { clearTimeout(this._submitTimer); this._submitTimer = null; }
        this.submitToast = null;
    }

    private _showToast(text: string) {
        if (this._disposed) return;  // a call that ended after the store was released
        this.dismissSubmitToast();
        this.submitToast = { text };
        this._submitTimer = setTimeout(() => this.dismissSubmitToast(), SUBMIT_TOAST_MS);
    }

    async push() {
        const container = asGitContainer(appStore.agent.session.container);
        if (!container || this.isPushing) return;
        // Nothing to push to yet: offer to add a remote instead of failing.
        if (appStore.repoSettings.lacksRemote) {
            appStore.repoSettings.open();
            return;
        }
        this.isPushing = true;
        this.operationError = null;
        this.dismissSubmitToast();
        try {
            const count: number | null | undefined = await appStore.state.trackRepoAction(() => container.push());
            this._showToast(syncToastText("push", count));
        } catch (e: any) {
            this.operationError = e?.message ?? "Push failed";
        } finally {
            this.isPushing = false;
        }
    }

    async pull(allowMerge: boolean = false) {
        const container = asGitContainer(appStore.agent.session.container);
        if (!container || this.isPulling) return;
        this.isPulling = true;
        this.operationError = null;
        // A merge-pull keeps the "Start merge" banner up (button disabled) until it resolves.
        if (!allowMerge) this.mergeRequired = false;
        this.dismissSubmitToast();
        try {
            const count: number | null | undefined = await appStore.state.trackRepoAction(() => container.pull("origin", allowMerge));
            this.mergeRequired = false;
            if (!this.isMerging) this._showToast(syncToastText("pull", count));
        } catch (e: any) {
            this.mergeRequired = e instanceof MergeRequiredError;
            // Default pull can't fast-forward -> prompt the user to start a merge;
            // a merge needs a git identity first.
            if (e instanceof MergeRequiredError) {
                this.mergeRequired = true;
            } else if (e instanceof IdentityRequiredError) {
                this.identityRequired = true;
            } else if (e instanceof MergeConflictError) {
                // Expected outcome of a merge -- surfaced by the Conflicts group and
                // the in-progress/abort banner, so no extra error banner is shown.
            } else {
                this.operationError = e?.message ?? "Pull failed";
            }
        } finally {
            this.isPulling = false;
        }
    }

    // Retry the pull with merging enabled (triggered by the "Start merge" button).
    startMerge() {
        if (this.isRepoBusy) return;
        return this.pull(true);
    }

    // Roll the merge-pull back to the exact pre-pull state (HEAD + uncommitted edits).
    async abortMerge() {
        const container = asGitContainer(appStore.agent.session.container);
        if (!container || this.isAborting || this.isRepoBusy) return;
        this.isAborting = true;
        try {
            await appStore.state.trackRepoAction(() => container.abort_merge());
            this.operationError = null;
        } catch (e: any) {
            this.operationError = e?.message ?? "Abort failed";
        } finally {
            this.isAborting = false;
        }
    }

    promptRemoveFile(filePath: string) {
        this.fileToRemove = filePath;
    }

    // Revert is destructive, so it goes through a confirm dialog. We stash the
    // group's paths rather than reverting everything, so e.g. "revert all
    // unstaged" leaves untracked files alone.
    promptRevertGroup(paths: string[]) {
        this._pathsToRevert = paths;
        this.revertAllDialogOpen = true;
    }

    promptDrop(sessionId: string, changeId: string | null) {
        this.promptReject({ sessionId, changeId, path: null, drop: true });
    }

    promptReject(target: RejectTarget, reason: string = "") {
        const g = this.reviewSessions.find(x => x.id === target.sessionId);
        if (g && this.isLocked(g)) return;
        this.rejectTarget = target;
        this.rejectReason = reason;
    }

    cancelRemoveFile() {
        this.fileToRemove = null;
    }

    cancelRevertAll() {
        this.revertAllDialogOpen = false;
        this._pathsToRevert = [];
    }

    // Stop the rework: the agent is interrupted. The section stays locked, waiting for a hand-in
    // (the user can prompt the agent again, or stop waiting).
    async cancelRework(sessionId: string) {
        const session = this._agentSession(sessionId);
        if (!session?.is_streaming) return;
        try {
            await session.interrupt();
        } catch (e: any) {
            this.operationError = e?.message ?? "Cancel failed";
        }
    }

    cancelReject() {
        this.rejectTarget = null;
        this.rejectReason = "";
    }

    async confirmRemoveFile() {
        const path = this.fileToRemove;
        if (!path) return;
        this.fileToRemove = null;
        this.closeTab(path);
        // No dedicated "delete untracked file" RPC exists yet on the generated stores --
        // revert is the closest available primitive (a no-op for genuinely untracked files).
        await this._mutateChanges("revert", [path], (c, ps) => c.revert(ps));
    }

    confirmRevertAll() {
        this.revertAllDialogOpen = false;
        const paths = this._pathsToRevert;
        this._pathsToRevert = [];
        this.revertEntries(paths);
    }

    async confirmSubmitModal() {
        const m = this.submitModal;
        if (!m || this.submitDisabledReason()) return;
        const message = m.message.trim();
        if (m.option === "reject" || m.option === "drop") {
            this.submitModal = null;
            this.promptReject({ sessionId: m.sessionId, changeId: null, path: null, drop: m.option === "drop" }, message);
            await this.confirmReject();
            return;
        }
        const opts: SubmitOpts = m.option === "request"
            ? { returnOnly: true, message }
            : { mode: this.submitMode, squash: this.submitMode === "commits" && m.squash, description: this.submitSquashDescription.trim() || undefined, message: message || undefined };
        // The modal closes right away; progress shows in Review (spinners), errors in its banner.
        this.submitModal = null;
        await this._submit(m.sessionId, opts);
    }

    async confirmReject() {
        const target = this.rejectTarget;
        const reason = this.rejectReason.trim();
        if (!target || (!reason && !target.drop)) return;
        this.rejectTarget = null;
        this.rejectReason = "";
        const delivery = this.changeSets.find(s => s.session_id === target.sessionId);
        const changes = (delivery ? deliveryCommits(delivery) : []).filter(c => !target.changeId || c.change_id === target.changeId);
        try {
            if (target.drop) {
                if (!delivery) return;
                // A drop is no draft decision: the changes are removed right away.
                // The overlay of a dropped change resets itself and its tabs close (see the overlay reaction).
                await this._pending(`${target.sessionId}|drop-all`, async () => {
                    this._startRun(target.sessionId, "dropping");
                    try {
                        await appStore.state.trackRepoAction(() => delivery.drop(changes.map(c => c.change_id), reason));
                        this._endRun(target.sessionId);
                    } catch (e) {
                        this._endRun(target.sessionId, e);
                    }
                });
                return;
            }
            const rejected: Decision = { decision: "reject", reason };
            // Reject all returns the set at once: its header says so from the click on.
            if (!target.path && !target.changeId) this._startRun(target.sessionId, "returning");
            if (target.path && !target.changeId) {
                // A file of the combined view: one decision on its final diff.
                if (!delivery) return;
                await this._decide(target.sessionId, [this._combinedEdit(target.sessionId, target.path, rejected)],
                    () => delivery.set_combined_decision(target.path!, "reject", reason));
                return;
            }
            const files = changes.flatMap(ch => ch.files.filter(f => !target.path || f.path === target.path).map(f => ({ ch, path: f.path })));
            const send = () => this._decide(target.sessionId, files.map(f => this._changeEdit(f.ch.change_id, f.path, rejected)), async () => {
                for (const f of files) await f.ch.set_review_decision(f.path, "reject", reason);
            });
            let ok = false;
            // Rejecting all also keeps the delivery's Submit waiting.
            if (!target.path && !target.changeId) await this._pending(`${target.sessionId}|reject-all`, async () => { ok = await send(); });
            else ok = await send();
            if (!ok) {
                if (!target.path && !target.changeId) runInAction(() => { this.actionRuns.delete(target.sessionId); });
                return;
            }
        } catch (e: any) {
            if (!target.path && !target.changeId) runInAction(() => { this.actionRuns.delete(target.sessionId); });
            this.operationError = e?.message ?? "Failed";
            return;
        }
        // Reject all of a delivery submits it right away (single file/change: wait for Submit).
        if (!target.changeId && !target.path) await this._submitWhenDecided(target.sessionId);
    }

    stageFile(filePath: string) {
        this._mutateChanges("stage", [filePath], (c, ps) => c.stage(ps));
    }

    stageEntries(paths: string[]) {
        if (paths.length === 0) return;
        this._mutateChanges("stage", paths, (c, ps) => c.stage(ps));
    }

    unstageFile(filePath: string) {
        this._mutateChanges("unstage", [filePath], (c, ps) => c.unstage(ps));
    }

    unstageEntries(paths: string[]) {
        if (paths.length === 0) return;
        this._mutateChanges("unstage", paths, (c, ps) => c.unstage(ps));
    }

    revertFile(filePath: string) {
        this._mutateChanges("revert", [filePath], (c, ps) => c.revert(ps));
    }

    revertEntries(paths: string[]) {
        if (paths.length === 0) return;
        this._mutateChanges("revert", paths, (c, ps) => c.revert(ps));
    }

    // Back to unapproved: clears the decision of a file (changeId null: in all changes of the combined view).
    async revertDecision(sessionId: string, changeId: string | null, path: string) {
        if (changeId === null) {
            const set = this.changeSets.find(s => s.session_id === sessionId);
            if (!set) return;
            await this._decide(sessionId, [this._combinedEdit(sessionId, path, null)], () => set.clear_combined_decision(path));
            return;
        }
        const commits = changeId ? [this._commitOf(changeId)].filter(c => c !== undefined) : this._commitsWithFile(sessionId, path);
        const decided = commits.filter(c => this.decision(c!.change_id, path));
        await this._decide(sessionId, decided.map(c => this._changeEdit(c!.change_id, path, null)), async () => {
            for (const c of decided) await c!.clear_review_decision(path);
        });
    }

    selectFile(path: string) {
        // A file of the uncommitted changes is a branch file.
        appStore.overlay.reset();
        appStore.state.setActiveFilePath(path);
        this._showPath(path);
        if (this.isMobile) {
            this.mobileAccordionIndex = 1;
        }
    }

    navigateTab(direction: -1 | 1) {
        if (this.openTabs.length === 0) return;
        const index = this.openTabs.findIndex(t => t.path === this.activeTabPath);
        const next = (index + direction + this.openTabs.length) % this.openTabs.length;
        this.setActiveTab(this.openTabs[next].path);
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

    get effectiveMode(): ReviewMode {
        if (!this.isManaged) return "changes";
        return this.openMode ?? this.reviewMode ?? (this.handedInCount > 0 ? "agent" : "changes");
    }

    // The accordion's open section: 0 = Changes, 1 = Agent changes.
    get accordionIndex(): number {
        return this.effectiveMode === "agent" ? 1 : 0;
    }

    // Every set with handed-in changes, delivered or not (the Team pane shows any of them).
    get allChangeSets(): ManagedRepositoryChangeSetStore[] {
        return [...this.changeSets, ...this.withdrawnSets];
    }

    // Handed-in changes that are not delivered: in progress with their task, or taken back.
    get withdrawnSets(): ManagedRepositoryChangeSetStore[] {
        if (appStore.state.vaultMode) return [];
        return Object.values(asManagedWorkspace(appStore.agent.session.container)?.change_sets ?? {}).filter(s => !s.delivered && s.count > 0);
    }

    // The sections of the Agent changes: the delivered ones, plus the withdrawn ones with "show all" or an open overlay.
    get visibleChangeSets(): ManagedRepositoryChangeSetStore[] {
        // Show all, or the withdrawn set whose overlay is open (it leaves when the overlay switches).
        const open = appStore.overlay.current?.sessionId;
        const shown = this.withdrawnSets.filter(s => this.showAllSets || s.session_id === open);
        return shown.length ? [...this.changeSets, ...shown] : this.changeSets;
    }

    get pathsToRevert(): string[] {
        return this._pathsToRevert;
    }

    // The deliveries shown in the Review (withdrawn ones are overlays only), newest hand-in first;
    // an unknown hand-in time (0) goes last, the session id keeps the order stable.
    get changeSets(): ManagedRepositoryChangeSetStore[] {
        if (appStore.state.vaultMode) return [];
        return Object.values(asManagedWorkspace(appStore.agent.session.container)?.change_sets ?? {})
            .filter(s => s.delivered)
            .sort((a, b) => (b.handed_in_at || 0) - (a.handed_in_at || 0) || (a.session_id < b.session_id ? -1 : a.session_id > b.session_id ? 1 : 0));
    }

    changeStatus(ch: ManagedRepositoryCommitStore): ChangeStatus {
        if (ch.files.some(f => this.decision(ch.change_id, f.path)?.decision === "reject")) return "rejected";
        if (ch.conflict) return "conflict";
        return "approved";
    }

    // State of a change header toggle: all files approved / all rejected / some rejected / none.
    changeFileState(ch: ManagedRepositoryCommitStore): "approved" | "rejected" | "partial" | "unapproved" {
        const ds = ch.files.map(f => this.decision(ch.change_id, f.path)?.decision);
        if (ds.length > 0 && ds.every(d => d === "reject")) return "rejected";
        if (ds.includes("reject")) return "partial";
        return ds.length > 0 && ds.every(d => d === "approve") ? "approved" : "unapproved";
    }

    // Number of handed-in changes waiting for review.
    get handedInCount(): number {
        return this.changeSets.reduce((n, s) => n + (s.count || 0), 0);
    }

    // One section per delivery (session); changes in chain order.
    get reviewSessions(): ReviewSessionGroup[] {
        return this.visibleChangeSets.map(s => this._sessionGroup(s));
    }

    // The sections of the Agent changes left by the search.
    get foundSessions(): ReviewSessionGroup[] {
        return this.searchSessions(this.reviewSessions);
    }

    // Matches the section's name, its task id and the paths of the files it changes, ignoring case.
    searchSessions(groups: ReviewSessionGroup[]): ReviewSessionGroup[] {
        const query = this.changeQuery.trim().toLowerCase();
        if (!query) return groups;
        return groups.filter(g => [g.title, g.taskId ?? "", ...g.paths].some(x => x.toLowerCase().includes(query)));
    }

    // The section of one delivery, delivered or not (the Team's task pane); none when it has no changes.
    reviewSessionOf(id: string): ReviewSessionGroup[] {
        const s = this.allChangeSets.find(x => x.session_id === id);
        return s ? [this._sessionGroup(s)] : [];
    }

    private _sessionGroup(s: ManagedRepositoryChangeSetStore): ReviewSessionGroup {
        const sid = s.session_id;
        const session = this._agentSession(sid);
        const task = session ? null : this._teamTask(sid);
        return {
            id: sid,
            taskId: appStore.agent.session.project?.team?.tasks.find(x => x.worktree === sid)?.id ?? null,
            title: task?.title || session?.name || `${t("review_agent_session")} ${sid.slice(0, 8)}`,
            // Its agent session is gone (a return opens a new one). A delivered team task is
            // not a session, and its holder may keep working on other tasks: submitting
            // doesn't wait for it.
            closed: !task && !session,
            busy: !task && (session?.is_streaming ?? false),
            withdrawn: !s.delivered,
            count: s.count,
            lastTitle: s.title,
            loaded: s.loaded,
            changes: deliveryCommits(s),
            files: s.files,
            paths: s.paths,
            returned: s.returned,
            combined: this._combinedDecisions(s),
            resetApprovals: s.reset_approvals,
        };
    }

    // Stop waiting for the rework: the server unlocks the section. The returned work stays in
    // the agent's workspace; a later hand-in comes for review as usual.
    async stopWaiting(sessionId: string) {
        const delivery = this.changeSets.find(s => s.session_id === sessionId);
        if (!delivery) return;
        try {
            await delivery.stop_waiting();
        } catch (e: any) {
            this.operationError = e?.message ?? "Stop waiting failed";
        }
    }

    decision(changeId: string, path: string): Decision {
        return this._shownDecision(`c|${changeId}|${path}`, this._serverDecision(changeId, path));
    }

    // A delivery goes as a whole: a change without a rejection of its own is returned with it
    // when another one is rejected.
    returnedWithDelivery(ch: ManagedRepositoryCommitStore): boolean {
        if (this.changeStatus(ch) === "rejected") return false;
        const set = this._setOf(ch.change_id);
        if (set && deliveryCommits(set).some(c => this.changeStatus(c) === "rejected")) return true;
        return !!set && this._combinedDecisions(set).some(d => d.decision === "reject");
    }

    sessionCounts(g: ReviewSessionGroup): { land: number; ret: number; blocked: number } {
        let land = 0, ret = 0, blocked = 0;
        // A delivery goes as a whole: any rejection returns it all, else any conflict blocks it all.
        const statuses = g.changes.map(c => this.changeStatus(c));
        if (statuses.includes("rejected") || this.combinedRejected(g) > 0) ret = statuses.length;
        else if (statuses.includes("conflict")) blocked = statuses.length;
        else land = statuses.length;
        return { land, ret, blocked };
    }

    // Files rejected in the combined view: they keep the delivery from landing (it is returned instead).
    combinedRejected(g: ReviewSessionGroup): number {
        return g.combined.filter(d => d.decision === "reject").length;
    }

    // The check could not run (Land stays possible: the land itself refuses conflicts).
    checkFailed(ch: ManagedRepositoryCommitStore): boolean {
        return ch.conflict_state === "error";
    }

    // Approve is off while the checked change (changeId null: any change of the delivery) is pending.
    approveBlocked(sessionId: string, changeId: string | null): boolean {
        if (changeId) return this.isChecking(this._commitOf(changeId));
        const g = this.reviewSessions.find(x => x.id === sessionId);
        return !!g && this.isSessionChecking(g);
    }

    // Approve one file: of one change (changeId) or, in the combined view (null), of all changes touching it.
    async approveFile(sessionId: string, changeId: string | null, path: string) {
        const approved: Decision = { decision: "approve", reason: "" };
        if (changeId === null) {
            const set = this.changeSets.find(s => s.session_id === sessionId);
            if (!set) return;
            await this._decide(sessionId, [this._combinedEdit(sessionId, path, approved)],
                () => set.set_combined_decision(path, "approve", ""));
            return;
        }
        const commits = changeId ? [this._commitOf(changeId)].filter(c => c !== undefined) : this._commitsWithFile(sessionId, path);
        await this._decide(sessionId, commits.map(c => this._changeEdit(c!.change_id, path, approved)), async () => {
            for (const c of commits) await c!.set_review_decision(path, "approve", "");
        });
    }

    // Approve all files of a change (a commit header).
    async approveChange(changeId: string) {
        const ch = this._commitOf(changeId);
        const sessionId = this._setOf(changeId)?.session_id;
        if (!ch || sessionId === undefined) return;
        const paths = ch.files.map(f => f.path);
        const approved: Decision = { decision: "approve", reason: "" };
        await this._decide(sessionId, paths.map(p => this._changeEdit(changeId, p, approved)), async () => {
            for (const p of paths) await ch.set_review_decision(p, "approve", "");
        });
    }

    // State of a file in the combined view: its own decision on the final diff (none: unapproved).
    fileState(sessionId: string, path: string): "approved" | "unapproved" | "rejected" {
        // The combined view has decisions of its own (on the file's final diff).
        const cd = this._combinedDecision(sessionId, path);
        if (cd) return cd.decision === "reject" ? "rejected" : "approved";
        return "unapproved";
    }

    // Reason of the file's rejection in the combined view.
    fileReason(sessionId: string, path: string): string {
        return this._combinedDecision(sessionId, path)?.reason ?? "";
    }

    // The squash description shown: the user's edit, else what the agent proposed at hand-in.
    get submitSquashDescription(): string {
        const m = this.submitModal;
        if (!m) return "";
        if (m.squashDescription !== null) return m.squashDescription;
        return this.changeSets.find(s => s.session_id === m.sessionId)?.squash_description ?? "";
    }

    get submitTone(): SubmitTone {
        const o = this.submitModal?.option;
        return o === "request" ? "warn" : o === "reject" || o === "drop" ? "danger" : "land";
    }

    // Label key of the modal's action button.
    get submitActionKey(): TranslationKey {
        const m = this.submitModal;
        if (!m) return "review_agent_submit";
        switch (m.option) {
            case "request": return "review_submit_do_request";
            case "reject": return "review_agent_reject_all";
            case "drop": return "review_agent_drop_all";
            default:
                if (this.submitMode === "uncommitted") return "review_submit_do_land_uncommitted";
                return m.squash ? "review_submit_do_land_squash" : "review_submit_do_land_commits";
        }
    }

    // Why the modal's action can't run now (what blocks and the next step; for conflicts also
    // the conflicted changes with their files), or null.
    submitDisabledReason(): { key: TranslationKey; conflicts?: { id: string; title: string; files: string }[] } | null {
        const m = this.submitModal;
        const g = m ? this.reviewSessions.find(x => x.id === m.sessionId) : undefined;
        if (!m || !g) return { key: "review_submit_hint_gone" };
        if (this.submittingSession === g.id || this.isPendingSession(g.id)) return { key: "review_agent_submitting" };
        if (this.submittingSession !== null) return { key: "review_submit_hint_other_running" };
        if (!g.loaded) return { key: "review_submit_hint_loading" };
        if (this.isSessionChecking(g)) return { key: "review_submit_hint_checking" };
        if (this.isRepoBusy) return { key: "review_submit_hint_repo_busy" };
        if (this.isLocked(g)) return { key: g.returned.length > 0 ? "review_submit_hint_with_agent" : "review_submit_hint_withdrawn" };
        const n = this.sessionCounts(g);
        if (m.option === "land") {
            if (n.ret > 0) return { key: "review_submit_hint_rejected" };
            if (n.blocked > 0) {
                const conflicted = g.changes.filter(c => this.changeStatus(c) === "conflict");
                return {
                    key: conflicted.every(c => c.conflict_reason === "your_edits") ? "review_submit_hint_conflict_edits" : "review_submit_hint_conflict",
                    conflicts: conflicted.map(c => ({
                        id: c.change_id,
                        title: (c.description || "").split("\n")[0] || c.change_id.slice(0, 12),
                        files: c.conflict_files.join(", "),
                    })),
                };
            }
            if (n.land === 0) return { key: "review_submit_hint_nothing" };
        } else if (m.option === "request") {
            if (n.ret === 0 && !m.message.trim()) return { key: "review_submit_hint_message" };
        } else if (m.option === "reject") {
            if (!m.message.trim()) return { key: "review_submit_hint_message" };
        }
        return null;
    }

    // Chosen in the open modal only; every opening starts with "commits".
    get submitMode(): SubmitMode {
        return this.submitModal?.mode ?? "commits";
    }

    submitSession(sessionId: string) {
        const g = this.reviewSessions.find(x => x.id === sessionId);
        if (!g || !this.canSubmit(g)) return;
        if (g.busy) {
            this.operationError = t("review_agent_busy").replace("{session}", g.title);
            return;
        }
        return this._submit(sessionId);
    }

    // "Ask agent to fix" a conflicted change: a rejection with a reason.
    askAgentToFix(ch: ManagedRepositoryCommitStore) {
        const sessionId = this._setOf(ch.change_id)?.session_id;
        if (sessionId === undefined) return;
        const reason = this._conflictText(ch, FIX_REASON[ch.conflict_reason] ?? "review_agent_fix_reason_branch");
        this.promptReject({ sessionId, changeId: ch.change_id, path: null }, reason);
    }

    async clearDecision(changeId: string, path: string) {
        try {
            await this._commitOf(changeId)?.clear_review_decision(path);
        } catch (e: any) {
            this.operationError = e?.message ?? "Failed";
        }
    }

    // Agent-offline "Retry": re-select the project to reconnect.
    retry() {
        const id = appStore.project.selectedProjectId;
        if (id) appStore.project.selectProject(id);
    }

    private get _vaultSession(): SandboxSessionStore | null {
        const id = this._vaultSessionId;
        return id != null ? (this._vaultSessionSource?.sessions[id] ?? null) : null;
    }

    private async _initVaultSession(source: SandboxStore) {
        const seq = ++this._vaultInitSeq;
        const created: { id: string } = await source.create_session();
        if (seq !== this._vaultInitSeq) {
            // A newer init started or vault mode ended meanwhile: this session is stale.
            source.destroy_session(created.id).catch(() => {});
            return;
        }
        runInAction(() => { this._vaultSessionId = created.id; this._vaultSessionSource = source; });
    }

    private _releaseVaultSession() {
        this._vaultInitSeq++;
        const source = this._vaultSessionSource;
        const id = this._vaultSessionId;
        runInAction(() => { this._vaultSessionId = null; this._vaultSessionSource = null; });
        if (source && id != null) source.destroy_session(id).catch(() => {});
    }

    private _showVaultFile(path: string) {
        runInAction(() => { this.vaultFilePath = path; });
        if (this.isMobile) this.mobileAccordionIndex = 1;
    }

    private get _changes(): RepositoryChangeStore[] {
        if (appStore.state.vaultMode) return [];
        return asGitContainer(appStore.agent.session.container)?.changes ?? [];
    }

    // --- editable modified side -------------------------------------------------

    // The modified (right) side maps to the index (not a file) only for a purely
    // staged diff -- that view stays read-only; everything else is a worktree diff.
    private get _activeStagedView(): boolean {
        const path = this.activeTabPath;
        if (!path) return false;
        const isUntracked = this.untrackedEntries.some(e => e.path === path);
        const isStaged = this.stagedEntries.some(e => e.path === path);
        const isUnstaged = this.unstagedEntries.some(e => e.path === path);
        const isConflict = this.conflictEntries.some(e => e.path === path);
        return isStaged && !isUntracked && !isUnstaged && !isConflict;
    }

    private async _writeSession(): Promise<SandboxSessionStore | null> {
        const source = asGitRepo(appStore.agent.session.container)?.sandbox;
        if (!source) return null;
        const existing = this._sandboxSessionId ? source.sessions[this._sandboxSessionId] : null;
        if (existing) return existing;
        const created: { id: string } = await source.create_session();
        runInAction(() => { this._sandboxSessionId = created.id; });
        return source.sessions[created.id] ?? null;
    }

    private _addTab(path: string) {
        const maxTabs = this.isMobile
            ? (appStore.account.settings?.max_open_tabs_mobile ?? 2)
            : (appStore.account.settings?.max_open_tabs_desktop ?? 10);
        this.openTabs = evictAndAddTab(this.openTabs, path, maxTabs);
    }

    private async _mutateChanges(action: FileAction, paths: string[], op: (container: GitContainer, paths: string[]) => Promise<any>) {
        const container = asGitContainer(appStore.agent.session.container);
        if (!container) return;
        // Skip rows already busy so a second click can't fire a conflicting request.
        const free = paths.filter(p => !this.pendingFileActions.has(p));
        if (free.length === 0) return;
        runInAction(() => { for (const p of free) this.pendingFileActions.set(p, action); });
        // No manual patch here: stage/unstage/revert reassign `changes` on the backend
        // (an @observable field), which streams back as a live session_change patch
        // (see @/api/handlers/session.ts) and updates `container.changes` on its own.
        this.operationError = null;
        try {
            await op(container, free);
        } catch (e: any) {
            // RPC forwards the backend exception message (see rpc_connection._dispatch_and_reply);
            // surface it in the changes-pane error banner.
            this.operationError = e?.message ?? "Operation failed";
        } finally {
            // Safe to clear on reply: the agent flushes the `changes` patch before responding.
            runInAction(() => { for (const p of free) this.pendingFileActions.delete(p); });
        }
    }

    private _invalidateDiffs() {
        runInAction(() => {
            this._diffGeneration++;
            this.diffContents = new Map();
            this.diffErrors = new Set();
            this.diffLoadingPaths = new Set();
        });
    }

    private async _loadDiff(path: string) {
        const container = asGitContainer(appStore.agent.session.container);
        if (!container) return;
        const generation = this._diffGeneration;
        const isCurrent = () => generation === this._diffGeneration;

        const isUntracked = this.untrackedEntries.some(e => e.path === path);
        const isStaged = this.stagedEntries.some(e => e.path === path);
        const isUnstaged = this.unstagedEntries.some(e => e.path === path);
        const a = isUntracked ? "" : "HEAD";
        // Diff against the index (HEAD..index) only for a purely-staged file. If the
        // file also has unstaged edits, diff against the working tree (HEAD..worktree)
        // so the view reflects the current file instead of the stale staged snapshot.
        const staged = isStaged && !isUntracked && !isUnstaged;

        const containerType = container.constructor.name;
        console.log(`[ReviewSectionStore] _loadDiff start`, { path, isUntracked, isStaged, a, staged, containerType });
        runInAction(() => {
            this.diffLoadingPaths.add(path);
            this.diffErrors.delete(path);
        });
        try {
            const data = await container.diff(path, a, staged);
            console.log(`[ReviewSectionStore] _loadDiff done`, {
                path, a, staged,
                originalLen: data.original?.length ?? 0,
                modifiedLen: data.modified?.length ?? 0,
                originalSnippet: (data.original ?? "").slice(0, 80),
                data,
            });
            runInAction(() => {
                if (!isCurrent()) return;
                this.diffContents.set(path, {
                    original: data.original ?? "",
                    modified: data.modified ?? "",
                    language: getLanguage(path),
                });
            });
        } catch (e) {
            console.error(`[ReviewSectionStore] _loadDiff error`, { path, error: e });
            runInAction(() => {
                if (isCurrent()) this.diffErrors.add(path);
            });
        } finally {
            runInAction(() => { if (isCurrent()) this.diffLoadingPaths.delete(path); });
        }
    }

    // The delivery a handed-in change belongs to.
    private _setOf(changeId: string): ManagedRepositoryChangeSetStore | undefined {
        return this.allChangeSets.find(s => changeId in s.commits);
    }

    // Deliveries publish only their basic info until expanded: expanding loads the rest (the
    // agent keeps it up to date while expanded and pushes it here), collapsing stops that.
    private _setLoaded(id: string, loaded: boolean) {
        const set = this.allChangeSets.find(s => s.session_id === id);
        if (!set || set.loaded === loaded) return;
        (loaded ? set.load() : set.unload()).catch(e => console.warn("delivery load failed", e));
    }

    private _commitOf(changeId: string): ManagedRepositoryCommitStore | undefined {
        return this._setOf(changeId)?.commits[changeId];
    }

    private _agentSession(id: string): AgentSessionStore | null {
        return appStore.agent.session.project?.agent_sessions.find(s => s.id === id) ?? null;
    }

    // State of the member holding the team task of this section (null: nobody holds it).
    private _holderState(id: string): string | null {
        const team = appStore.agent.session.project?.team;
        const holder = team?.tasks.find(x => x.worktree === id)?.holder;
        const member = team?.members.find(m => m.member_id === holder);
        return member ? memberState(member) : null;
    }

    // Holds "reworking" until the holder starts, or can't (off, error, nobody holds the task).
    private _awaitHolder(id: string) {
        runInAction(() => { this.reworkHandoffs.add(id); });
        when(() => this._holderState(id) !== "idle", () => runInAction(() => { this.reworkHandoffs.delete(id); }));
    }

    // Team PoC: a section can be a team task's delivery (its line of changes, not a session).
    private _teamTask(id: string): { title: string } | null {
        const team = appStore.agent.session.project?.team;
        const task = team?.tasks.find(x => x.worktree === id);
        if (!team || !task) return null;
        return { title: `${task.id}${task.title ? ": " + task.title : ""}` };
    }

    // Marks key pending while the server answers fn.
    private async _pending(key: string, fn: () => Promise<unknown>): Promise<boolean> {
        runInAction(() => { this.pendingKeys = new Set([...this.pendingKeys, key]); });
        try {
            await fn();
            return true;
        } catch (e: any) {
            runInAction(() => { this.operationError = e?.message ?? "Failed"; });
            return false;
        } finally {
            runInAction(() => {
                const next = new Set(this.pendingKeys);
                next.delete(key);
                this.pendingKeys = next;
            });
        }
    }

    // The changes of a delivery that touch path (a file of the combined view is decided in all of them).
    private _commitsWithFile(sessionId: string, path: string): ManagedRepositoryCommitStore[] {
        const set = this.changeSets.find(s => s.session_id === sessionId);
        return (set ? deliveryCommits(set) : []).filter(c => c.files.some(f => f.path === path));
    }

    private _serverDecision(changeId: string, path: string): Decision {
        const d = this._commitOf(changeId)?.review.find(x => x.path === path);
        return d ? { decision: d.decision, reason: d.reason } : null;
    }

    private _serverCombinedDecision(sessionId: string, path: string): Decision {
        const d = this.changeSets.find(s => s.session_id === sessionId)?.combined_review.find(x => x.path === path);
        return d ? { decision: d.decision, reason: d.reason } : null;
    }

    private _combinedDecision(sessionId: string, path: string): Decision {
        return this._shownDecision(`s|${sessionId}|${path}`, this._serverCombinedDecision(sessionId, path));
    }

    // The combined decisions of a delivery as shown (with the unanswered ones).
    private _combinedDecisions(set: ManagedRepositoryChangeSetStore): { path: string; decision: string; reason: string }[] {
        const prefix = `s|${set.session_id}|`;
        const paths = new Set(set.combined_review.map(d => d.path));
        for (const key of this.pendingDecisions.keys()) if (key.startsWith(prefix)) paths.add(key.slice(prefix.length));
        return [...paths].flatMap(path => {
            const server = set.combined_review.find(d => d.path === path);
            const d = this._shownDecision(prefix + path, server ? { decision: server.decision, reason: server.reason } : null);
            return d ? [{ path, ...d }] : [];
        });
    }

    private _shownDecision(key: string, server: Decision): Decision {
        const pending = this.pendingDecisions.get(key);
        return pending && pending.known.includes(decisionSig(server)) ? pending.value : server;
    }

    private _changeEdit(changeId: string, path: string, value: Decision) {
        return { key: `c|${changeId}|${path}`, server: this._serverDecision(changeId, path), value };
    }

    private _combinedEdit(sessionId: string, path: string, value: Decision) {
        return { key: `s|${sessionId}|${path}`, server: this._serverCombinedDecision(sessionId, path), value };
    }

    // Shows the edits at once and sends them. Answered (the server's data is up to date by then) or
    // failed, the server's data shows again, with the reason of a failure.
    private _decide(sessionId: string, edits: { key: string; server: Decision; value: Decision }[], send: () => Promise<unknown>): Promise<boolean> {
        const id = ++this._decisionId;
        runInAction(() => {
            for (const e of edits) {
                const earlier = this.pendingDecisions.get(e.key);
                this.pendingDecisions.set(e.key, {
                    id, value: e.value,
                    known: [...(earlier ? [...earlier.known, decisionSig(earlier.value)] : []), decisionSig(e.server)],
                });
            }
        });
        const run = async () => {
            try {
                await send();
                return true;
            } catch (e: any) {
                runInAction(() => { this.operationError = e?.message ?? "Failed"; });
                return false;
            } finally {
                runInAction(() => {
                    for (const e of edits) if (this.pendingDecisions.get(e.key)?.id === id) this.pendingDecisions.delete(e.key);
                });
            }
        };
        const earlier = this._decisionQueue.get(sessionId);
        const sent = earlier ? earlier.then(run) : run();
        const tail = earlier ? sent.then(async ok => (await earlier) && ok) : sent;
        this._decisionQueue.set(sessionId, tail);
        void tail.then(() => { if (this._decisionQueue.get(sessionId) === tail) this._decisionQueue.delete(sessionId); });
        return sent;
    }

    private _conflictText(ch: ManagedRepositoryCommitStore, key: TranslationKey): string {
        return t(key).replace("{files}", ch.conflict_files.join(", ")).replace("{change}", this._conflictedBefore(ch));
    }

    // Title of the nearest earlier change of ch's chain that is conflicted in itself ("change" / "change_after").
    private _conflictedBefore(ch: ManagedRepositoryCommitStore): string {
        const set = this._setOf(ch.change_id);
        const before = set ? deliveryCommits(set).filter(c => c.seq_number < ch.seq_number) : [];
        for (const c of before.reverse()) {
            if (c.conflict_reason === "change" || c.conflict_reason === "change_after") {
                return `'${(c.description || "").split("\n")[0] || c.change_id.slice(0, 12)}'`;
            }
        }
        return "";
    }

    // Submit a session once its decisions (published by the server) show every change returned.
    // If it never gets there, Submit stays for the user.
    private async _submitWhenDecided(sessionId: string) {
        const settled = () => {
            const g = this.reviewSessions.find(x => x.id === sessionId);
            if (!g) return true;
            const n = this.sessionCounts(g);
            return n.land === 0 && n.blocked === 0;
        };
        try {
            await when(settled, { timeout: SUBMIT_REPLAN_TIMEOUT_MS });
        } catch {
            runInAction(() => { this.actionRuns.delete(sessionId); });
            return;
        }
        // One action: submitSession starts its own run (or refuses and the set opens again).
        await runInAction(() => {
            this.actionRuns.delete(sessionId);
            return this.submitSession(sessionId);
        });
    }

    private async _submit(sessionId: string, opts: SubmitOpts = {}): Promise<boolean> {
        const delivery = this.changeSets.find(s => s.session_id === sessionId);
        if (!delivery) return false;
        let done = false;
        this.dismissSubmitToast();
        this.submittingSession = sessionId;
        this.operationError = null;
        try {
            // A delivery goes as a whole: back to the agent when any of its files is rejected, else onto the branch.
            const g = this.reviewSessions.find(x => x.id === sessionId);
            const returning = opts.returnOnly || (!!g && this.sessionCounts(g).ret > 0);
            this._startRun(sessionId, returning ? "returning" : "landing");
            // Unanswered decisions go first; one that fails stops the submit.
            if (await this._decisionQueue.get(sessionId) === false) {
                runInAction(() => { this.actionRuns.delete(sessionId); });
                return false;
            }
            // The server takes no submit while it waits for the rework of a stopped agent.
            if (g?.returned.length) await delivery.stop_waiting();
            const result: any = await appStore.state.trackRepoAction(() =>
                returning ? delivery.return_(this._lastBackend(), opts.message || undefined)
                    : delivery.land(opts.mode ?? this.submitMode, opts.squash ?? false, opts.description, opts.message));
            done = true;
            if (returning && !this._agentSession(sessionId)) this._awaitHolder(sessionId);
            this._endRun(sessionId);
            // Nothing done: no data will move.
            if (!result?.outcomes?.length) runInAction(() => { this.actionRuns.delete(sessionId); });
            runInAction(() => {
                if (this.activeTabPath && !this.openTabs.some(tab => tab.path === this.activeTabPath)) {
                    this.activeTabPath = this.openTabs[this.openTabs.length - 1]?.path ?? null;
                }
            });
        } catch (e: any) {
            if (e instanceof IdentityRequiredError) {
                this._pendingSubmit = { sessionId, opts };
                this.identityRequired = true;
                runInAction(() => { this.actionRuns.delete(sessionId); });
            } else {
                this._endRun(sessionId, e);
            }
        } finally {
            runInAction(() => { this.submittingSession = null; });
            this._submitEndedAt = Date.now();
        }
        return done;
    }

    // Opens a delivery in the agent changes list (and loads it), e.g. when the Team shows its task.
    showDelivery(sessionId: string) {
        this._revealOverlay(sessionId, "");
    }

    // Make the overlay visible in the agent changes list: its delivery (and change) open.
    private _revealOverlay(sessionId: string, changeId: string) {
        runInAction(() => {
            if (!this.expandedSessions.has(sessionId)) this.expandedSessions = new Set([...this.expandedSessions, sessionId]);
            this._setLoaded(sessionId, true);
            if (changeId) {
                if (!this.changeTreeSessions.has(sessionId)) this.changeTreeSessions = new Set([...this.changeTreeSessions, sessionId]);
                if (!this.expandedChangeIds.has(changeId)) this.expandedChangeIds = new Set([...this.expandedChangeIds, changeId]);
            }
        });
    }

    // The user's last used agent (still installed): a closed session's returned work goes to a new
    // session with it (like a new tab). The server starts the rework itself.
    private _lastBackend(): string | null {
        const acct = appStore.account.settings;
        const installed = appStore.agent.session?.harnesses?.installed ?? {};
        return acct?.agent_last_backend && installed[acct.agent_last_backend] ? acct.agent_last_backend : null;
    }
}
