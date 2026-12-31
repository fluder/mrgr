import type { ContextKind } from "./context_kinds";
import { isShareableKind } from "./context_kinds";
import { makeAutoObservable, runInAction, reaction } from "mobx";

function buildFileHash(path: string, line?: number): string {
    const encoded = encodeURIComponent(path);
    return line ? `${encoded}:${line}` : encoded;
}

function parseFileHash(raw: string): { path: string; line: number | null } {
    const colonIdx = raw.lastIndexOf(':');
    if (colonIdx !== -1) {
        const lineNum = parseInt(raw.slice(colonIdx + 1), 10);
        if (!isNaN(lineNum) && lineNum > 0) {
            return { path: decodeURIComponent(raw.slice(0, colonIdx)), line: lineNum };
        }
    }
    return { path: decodeURIComponent(raw), line: null };
}

const HISTORY_MAX = 10;
// Sentinel URL fragment pushed when the agent pane opens on mobile so the browser
// back button can close it without navigating the file history.
const AGENT_HASH = '__agent__';

// Counts hash changes initiated by our own code so the background monitor can
// distinguish them from external navigations (browser back/forward, URL bar).
// Not observable — plain counter, mutated synchronously before the navigation.

export interface ContextRef {
    type: ContextKind;
    // file: repo path; task: task id; terminal/browser: session id; service: deployment service name
    id: string;
    // service only: the deployment environment name (service names are unique per env)
    env?: string | null;
    label: string;
    // The user fixed it: it no longer follows the active item of its kind.
    pinned?: boolean;
}

// What identifies a context ref; the same service name can exist in several envs.
export type ContextRefIdentity = Pick<ContextRef, "type" | "id" | "env">;

function sameContextRef(a: ContextRefIdentity, b: ContextRefIdentity): boolean {
    return a.type === b.type && a.id === b.id && (a.env ?? null) === (b.env ?? null);
}

/**
 * Stores shared UI state that must stay in sync across sections.
 * activeFilePath is always a repo-relative path (the same format git status uses),
 * e.g. "src/components/App.tsx".  CodeSection converts to/from absolute paths
 * internally; ReviewSection uses this format natively.
 */
// Main sections of the app (activity bar entries).
export type Section = "code" | "review" | "deploy" | "team";

export class StateStore {
    activeFilePath: string | null = null;
    // Whether the last change of activeFilePath asks the sections to bring the file into view (on a
    // phone: switch to its editor / diff pane). False when the selection only moved because the shown
    // file's tab closed on its own (landed, returned, dropped): the user stays where they are.
    activeFileReveal = true;
    // Keyed by viewStateKey; holds opaque Monaco view-state blobs (cursor + scroll). A code editor and a
    // diff editor store differently shaped blobs, so their keys must differ (file path vs "diff:" + path).
    // Non-observable — mutated imperatively by MonacoEditor, never drives reactions.
    monacoViewStates: Map<string, unknown> = new Map();
    // Keyed by repo-relative file path; holds the last known scroll top for cross-section sync.
    // Non-observable — mutated imperatively, never drives reactions.
    monacoScrollTops: Map<string, number> = new Map();
    // Everything attached to the next prompt (files, tasks, terminals, browsers, services).
    contextRefs: ContextRef[] = [];
    // Set by the code section: is this path a vault item (secrets must never become context).
    // Non-observable — read when a ref is added.
    vaultFileCheck: ((path: string) => boolean) | null = null;
    openInCodeRequest: { path: string } | null = null;
    openInReviewRequest: { path: string } | null = null;
    sectionRequest: { section: Section } | null = null;
    // Show this browser in Deploy (a card of the agent pane); taken by DeploymentSectionStore.
    browserRequest: { id: string } | null = null;
    // A deploy, log read or terminal to show in Deploy.
    deployToolRequest: { kind: "process" | "terminal"; id: string } | null = null;
    // Task open in the Team section (null = the board). Set from anywhere via showTeamTask().
    teamTaskId: string | null = null;
    teamChangesRequest: { task: string } | null = null;
    // Team section's phone accordion: 0 = the board / task page, 1 = the changes.
    teamMobileIndex: number = 0;
    // Open the settings modal on a given tab from outside ActivityBar (e.g. AgentPane's backend picker).
    // `authHarness`: also start that agent's login (AgentsSettings takes it via takeAuthRequest()).
    settingsRequest: { tab: "appearance" | "tabs" | "ssh-keys" | "agents" | "language-servers" | "notifications" | "teams"; authHarness?: string; teamId?: string } | null = null;
    // Open the Team settings dialog (replaces Settings); set from the Teams tab and the Project team dialog.
    teamSettingsRequest: { teamId: string } | null = null;
    // Project a clone found earlier work in, until the user has read that.
    earlierWorkProjectId: string | null = null;
    // Repo actions from BranchSelect's menu; handled by ReviewSectionStore (owns the banners).
    repoActionRequest: { action: "push" | "pull" | "reset" | "refresh" } | null = null;
    // In-flight repo-level operations; BranchSelect swaps its actions button for a preloader.
    repoActionsInFlight: number = 0;
    isSearchOpen: boolean = false;
    // Query to put into the search pane when it opens (agent code links with several matches).
    searchQueryRequest: { query: string } | null = null;
    currentSection: Section = "code";
    mobileAccordionIndex: number = 0;
    vaultMode: boolean = false;
    // What this tab shows, reported to the backend as presence (notifications): the agent
    // session open in AgentPane and whether the agent pane is open (AppViewStore).
    activeAgentSessionId: string | null = null;
    isAgentPaneOpen: boolean = false;
    // A notification deep link to open: selects the project, then the agent session / section.
    deepLinkRequest: { project: string | null; agentSession: string | null; section: string | null } | null = null;
    // AgentPane: switch to this agent session (set after the project is open).
    agentSessionRequest: { id: string } | null = null;
    // AgentPane: open this team member's chat, the message field focused.
    memberChatRequest: { memberId: string } | null = null;
    // The project the setup wizard is open over (SetupWizard); not kept over a reload.
    setupWizardProjectId: string | null = null;
    // ReviewSection: switch to this mode (hand-in notifications open "Agent changes").
    reviewModeRequest: "changes" | "agent" | null = null;

    private fileHistory: Array<{ path: string | null; line: number | null }> = [];
    private historyIndex: number = -1;
    pendingLine: number | null = null;
    // Incremented each time the URL hash changes due to external navigation (browser
    // back/forward, address-bar edit). AppViewStore reacts to this to switch sections.
    fileUrlNavigated: number = 0;
    // Plain (non-observable) fields; excluded from makeAutoObservable below.
    _ownHashChangePending = 0;
    _agentHistoryPushed = false;

    constructor() {
        makeAutoObservable(this, { monacoViewStates: false, monacoScrollTops: false, searchSelectionProvider: false, _ownHashChangePending: false, vaultFileCheck: false, _agentHistoryPushed: false });

        // Entering code/review: the open file is the active item again (file switches publish on their own).
        // Deploy and team publish from their own stores (fireImmediately on mount).
        reaction(
            () => this.currentSection,
            (section) => {
                if ((section === "code" || section === "review") && this.activeFilePath) {
                    const path = this.activeFilePath;
                    this.setActiveContext("file", { id: path, label: path.split("/").filter(Boolean).pop() ?? path });
                }
            }
        );

        // Restore last open file (and optional line anchor) from the URL hash on page reload.
        const initialHash = window.location.hash;
        if (initialHash.startsWith('#') && initialHash.length > 1) {
            const rawPath = initialHash.slice(1);
            if (rawPath === AGENT_HASH) {
                // Stale agent sentinel from a prior session — remove it.
                history.replaceState({}, '', window.location.pathname + window.location.search);
            } else {
                const { path, line } = parseFileHash(rawPath);
                this.activeFilePath = path;
                this.pendingLine = line;
                this.fileHistory = [{ path, line }];
                this.historyIndex = 0;
            }
        }

        // Background monitor: every URL fragment change — whether triggered by our own
        // setActiveFilePath, the browser Back/Forward buttons, or the user typing a hash
        // directly in the address bar — flows through here and updates the rolling
        // last-10 file history. setActiveFilePath/goBack/goForward eagerly set
        // activeFilePath for immediate reactivity; the monitor owns fileHistory and
        // historyIndex bookkeeping.
        window.addEventListener('hashchange', (event) => {
            const raw = window.location.hash;

            // Consume one pending "own change" token BEFORE any early returns so the
            // counter never drifts when navigating to the empty-hash (no-file) state.
            const isOwnChange = this._ownHashChangePending > 0;
            if (isOwnChange) this._ownHashChangePending--;

            // When navigating AWAY from the agent sentinel, clear the flag so that a
            // later programmatic popAgentHistoryEntry() call becomes a no-op and doesn't
            // call history.back() a second time.
            try {
                if (new URL(event.oldURL).hash === '#' + AGENT_HASH) {
                    this._agentHistoryPushed = false;
                }
            } catch (_) {}

            // Empty hash = navigated to the "no file open" state (forward to the entry
            // pushed when the last tab was closed, or goBack() targeting a null entry).
            if (!raw || raw.length <= 1) {
                if (!isOwnChange) {
                    runInAction(() => {
                        this.activeFilePath = null;
                        this.pendingLine = null;
                        for (let i = this.fileHistory.length - 1; i >= 0; i--) {
                            if (this.fileHistory[i].path === null) { this.historyIndex = i; break; }
                        }
                        this.fileUrlNavigated++;
                    });
                }
                return;
            }

            // The agent sentinel is not a real file path — handle it and bail out.
            if (raw === '#' + AGENT_HASH) {
                if (!isOwnChange) {
                    // External navigation arrived at the sentinel (e.g. browser forward button
                    // after the agent was already closed). Replace it with the current file so
                    // the sentinel is silently removed and the agent is never re-opened.
                    const cur = this.fileHistory[this.historyIndex];
                    if (cur && cur.path !== null) {
                        history.replaceState({}, '', '#' + buildFileHash(cur.path, cur.line ?? undefined));
                    } else {
                        history.replaceState({}, '', window.location.pathname + window.location.search);
                    }
                }
                return;
            }

            const { path, line } = parseFileHash(raw.slice(1));

            const currentEntry = this.fileHistory[this.historyIndex];
            if (currentEntry?.path === path) {
                // goBack/goForward eagerly update historyIndex before calling
                // history.back()/forward(), so by the time hashchange fires the entry
                // at historyIndex already matches. Just sync the line if it changed.
                if (currentEntry.line !== line) {
                    runInAction(() => {
                        if (!isOwnChange) this.activeFileReveal = true;
                        this.pendingLine = line;
                        this.fileHistory[this.historyIndex] = { path, line };
                    });
                }
                if (!isOwnChange) runInAction(() => { this.fileUrlNavigated++; });
                return;
            }

            // For external navigations (browser back/forward, address-bar edit): check
            // whether the target path already exists in our history buffer. If it does,
            // this is a back/forward rather than a fresh navigation — update position
            // without pushing a new entry or dropping forward history.
            if (!isOwnChange) {
                let existingIdx = -1;
                for (let i = this.fileHistory.length - 1; i >= 0; i--) {
                    if (this.fileHistory[i].path === path) { existingIdx = i; break; }
                }
                if (existingIdx !== -1) {
                    runInAction(() => {
                        this.historyIndex = existingIdx;
                        this.activeFileReveal = true;
                        this.activeFilePath = path;
                        this.pendingLine = line ?? this.fileHistory[existingIdx].line;
                        this.fileUrlNavigated++;
                    });
                    return;
                }
            }

            // New file: drop any forward entries, push, cap buffer to HISTORY_MAX.
            runInAction(() => {
                if (!isOwnChange) this.activeFileReveal = true;
                this.activeFilePath = path;
                this.pendingLine = line;
                const head = this.fileHistory.slice(0, this.historyIndex + 1);
                head.push({ path, line });
                this.fileHistory = head.length > HISTORY_MAX ? head.slice(-HISTORY_MAX) : head;
                this.historyIndex = this.fileHistory.length - 1;
                if (!isOwnChange) this.fileUrlNavigated++;
            });
        });
    }

    get canGoBack(): boolean {
        return this.historyIndex > 0;
    }

    get canGoForward(): boolean {
        return this.historyIndex < this.fileHistory.length - 1;
    }

    setActiveFilePath(path: string | null, line?: number, reveal: boolean = true) {
        // Eager update for immediate reactivity in CodeSection and other observers.
        this.activeFileReveal = reveal;
        this.activeFilePath = path;
        this.pendingLine = line ?? null;
        if (path === null) {
            // Push a null entry to internal history and clear the browser hash so that
            // pressing back from the "no file open" state restores the previous file.
            // pushState doesn't fire hashchange so we update fileHistory directly.
            if (this.fileHistory[this.historyIndex]?.path !== null) {
                const head = this.fileHistory.slice(0, this.historyIndex + 1);
                head.push({ path: null, line: null });
                this.fileHistory = head.length > HISTORY_MAX ? head.slice(-HISTORY_MAX) : head;
                this.historyIndex = this.fileHistory.length - 1;
                history.pushState({}, '', window.location.pathname + window.location.search);
            }
            return;
        }
        const newHash = buildFileHash(path, line);
        if (window.location.hash !== '#' + newHash) {
            if (this._agentHistoryPushed) {
                // The agent sentinel is the current top-of-stack entry. Replace it in-place
                // rather than pushing a new entry on top, so the sentinel never ends up in
                // the middle of browser history where a back-navigation would land on it.
                // replaceState doesn't fire hashchange, so we update fileHistory directly.
                this._agentHistoryPushed = false;
                history.replaceState({}, '', '#' + newHash);
                const head = this.fileHistory.slice(0, this.historyIndex + 1);
                head.push({ path, line: line ?? null });
                this.fileHistory = head.length > HISTORY_MAX ? head.slice(-HISTORY_MAX) : head;
                this.historyIndex = this.fileHistory.length - 1;
            } else {
                this._ownHashChangePending++;
                window.location.hash = newHash;
            }
        }
        this.setActiveContext("file", { id: path, label: path.split("/").filter(Boolean).pop() ?? path });
    }

    setActiveAgentSessionId(id: string | null) {
        this.activeAgentSessionId = id;
    }

    // A section needs the agent pane's room.
    agentCloseRequest: number = 0;

    requestAgentClose() {
        this.agentCloseRequest += 1;
    }

    setAgentPaneOpen(open: boolean) {
        this.isAgentPaneOpen = open;
    }

    // Sections call this when the item they show changes. Rule: exactly one chip attached (any
    // kind) and not pinned -> it is replaced by the new active item; no chip -> context is off, the
    // item is NOT added (only an explicit attach turns it on); two or more chips -> the user curated the list, nothing changes. A pinned single chip stays.
    setActiveContext(kind: ContextKind, item: { id: string; env?: string | null; label: string }) {
        if (!isShareableKind(kind) || this.isVaultItem({ type: kind, id: item.id })) return;
        const ref: ContextRef = { type: kind, id: item.id, env: item.env ?? null, label: item.label };
        if (this.isContextRef(ref)) {
            // Already attached: keep it, but refresh a label that changed (e.g. a page that loaded).
            if (this.contextRefs.some(r => r.type === kind && r.id === item.id && r.label !== item.label)) {
                this.contextRefs = this.contextRefs.map(r => r.type === kind && r.id === item.id ? { ...r, label: item.label } : r);
            }
            return;
        }
        if (this.contextRefs.length !== 1 || this.contextRefs[0].pinned) return;
        this.contextRefs = [ref];
    }

    setCurrentSection(section: Section) {
        this.currentSection = section;
    }

    goBack() {
        if (!this.canGoBack) return;
        this.historyIndex -= 1;
        const { path, line } = this.fileHistory[this.historyIndex];
        this.activeFileReveal = true;
        this.activeFilePath = path;
        this.pendingLine = line;
        // history.back() fires hashchange asynchronously; the monitor sees
        // _ownHashChangePending > 0 and treats it as an internal navigation.
        this._ownHashChangePending++;
        history.back();
    }

    goForward() {
        if (!this.canGoForward) return;
        this.historyIndex += 1;
        const { path, line } = this.fileHistory[this.historyIndex];
        this.activeFileReveal = true;
        this.activeFilePath = path;
        this.pendingLine = line;
        this._ownHashChangePending++;
        history.forward();
    }

    requestOpenInCode(path: string) {
        this.openInCodeRequest = { path };
    }

    requestOpenInReview(path: string) {
        this.openInReviewRequest = { path };
    }

    requestBrowser(id: string) {
        this.browserRequest = { id };
        this.requestSection("deploy");
    }

    requestDeployTool(kind: "process" | "terminal", id: string) {
        this.deployToolRequest = { kind, id };
        this.requestSection("deploy");
    }

    requestSection(section: Section) {
        this.sectionRequest = { section };
    }

    requestDeepLink(link: { project: string | null; agentSession: string | null; section: string | null }) {
        this.deepLinkRequest = { ...link };
    }

    requestAgentSession(id: string) {
        this.agentSessionRequest = { id };
    }

    requestSettings(tab: "appearance" | "tabs" | "ssh-keys" | "agents" | "language-servers" | "notifications" | "teams") {
        this.settingsRequest = { tab };
    }

    requestMemberChat(memberId: string) {
        this.memberChatRequest = { memberId };
    }

    openSetupWizard(projectId: string) {
        this.setupWizardProjectId = projectId;
    }

    closeSetupWizard() {
        this.setupWizardProjectId = null;
    }

    setEarlierWorkNotice(projectId: string | null) {
        this.earlierWorkProjectId = projectId;
    }

    requestTeamSettings(teamId: string) {
        this.teamSettingsRequest = { teamId };
    }

    // Opens Settings > Teams on the personas / templates pages of a team ("Edit personas in Team templates").
    requestTeamPersonas(teamId: string) {
        this.settingsRequest = { tab: "teams", teamId };
    }

    // Opens the agents settings and starts `harnessId`'s login (e.g. from a "needs login" error).
    requestAgentLogin(harnessId: string) {
        this.settingsRequest = { tab: "agents", authHarness: harnessId };
    }

    requestRepoAction(action: "push" | "pull" | "reset" | "refresh") {
        this.repoActionRequest = { action };
    }

    // Open a task in the Team section (null = back to the board).
    // A task page also asks for its change set to open (taken once by the page, see takeTeamChangesRequest).
    showTeamTask(id: string | null) {
        this.teamTaskId = id;
        this.teamChangesRequest = id ? { task: id } : null;
        if (!id) return;
        this.teamMobileIndex = 0;
        this.requestSection("team");
    }

    // The task whose change set the Team page should open, cleared so it runs once.
    takeTeamChangesRequest(task: string): boolean {
        if (this.teamChangesRequest?.task !== task) return false;
        this.teamChangesRequest = null;
        return true;
    }

    // The team whose personas page Settings > Teams should show first, cleared so it runs once.
    takeTeamsPage(): string | null {
        const id = this.settingsRequest?.teamId ?? null;
        if (id && this.settingsRequest) this.settingsRequest = { tab: this.settingsRequest.tab };
        return id;
    }

    // The pending login request, cleared so it runs once.
    takeAuthRequest(): string | null {
        const id = this.settingsRequest?.authHarness ?? null;
        if (id && this.settingsRequest) this.settingsRequest = { tab: this.settingsRequest.tab };
        return id;
    }
    takeSearchQueryRequest(): string | null {
        const q = this.searchQueryRequest?.query ?? null;
        this.searchQueryRequest = null;
        return q;
    }

    get isRepoActionInProgress(): boolean {
        return this.repoActionsInFlight > 0;
    }

    isContextFile(path: string): boolean {
        return this.isContextRef({ type: "file", id: path });
    }

    // Vault items are never context: no manual attach, no follow.
    isVaultItem(ref: ContextRefIdentity): boolean {
        return ref.type === "file" && (this.vaultMode || (this.vaultFileCheck?.(ref.id) ?? false));
    }

    isContextRef(ref: ContextRefIdentity): boolean {
        return this.contextRefs.some(r => sameContextRef(r, ref));
    }

    async trackRepoAction<T>(op: () => Promise<T>): Promise<T> {
        runInAction(() => { this.repoActionsInFlight++; });
        try {
            return await op();
        } finally {
            runInAction(() => { this.repoActionsInFlight--; });
        }
    }

    get contextFilePaths(): string[] {
        return this.contextRefs.filter(r => r.type === "file").map(r => r.id);
    }

    addContextFile(path: string) {
        this.addContextRef({ type: "file", id: path, label: path.split("/").filter(Boolean).pop() ?? path });
    }

    addContextRef(ref: ContextRef) {
        if (this.isVaultItem(ref)) return;
        if (!this.isContextRef(ref)) {
            this.contextRefs = [...this.contextRefs, ref];
        }
    }

    removeContextFile(path: string) {
        this.removeContextRef({ type: "file", id: path });
    }

    removeContextRef(ref: ContextRefIdentity) {
        this.contextRefs = this.contextRefs.filter(r => !sameContextRef(r, ref));
    }

    // After a send: drops exactly the chips that went with that message (pinned too), so the next
    // message goes without context unless re-added. Chips added while the send ran stay.
    clearSentContext(sent: ContextRefIdentity[]) {
        this.contextRefs = this.contextRefs.filter(r => !sent.some(s => sameContextRef(r, s)));
    }

    toggleContextFile(path: string) {
        if (this.isContextFile(path)) {
            this.removeContextFile(path);
        } else {
            this.addContextFile(path);
        }
    }

    toggleContextRef(ref: ContextRef) {
        if (this.isContextRef(ref)) {
            this.removeContextRef(ref);
        } else {
            this.addContextRef(ref);
        }
    }

    toggleContextPinned(ref: ContextRefIdentity) {
        this.contextRefs = this.contextRefs.map(r => sameContextRef(r, ref) ? { ...r, pinned: !r.pinned } : r);
    }

    // The user dropped a chip. With no chip left, context is off: following never attaches
    // anything again until the user attaches an item explicitly (add button / toggle).
    dismissContextRef(ref: ContextRefIdentity) {
        this.removeContextRef(ref);
    }

    // Set by the code section: the editor's current selection as a one-line query (null = none).
    // Not observable: read only when the search is opened.
    searchSelectionProvider: (() => string | null) | null = null;

    // Drops unpinned chips of a kind whose item is gone (closed terminal, deleted task).
    pruneContext(kind: ContextKind, existing: (ref: ContextRef) => boolean) {
        const next = this.contextRefs.filter(r => r.type !== kind || r.pinned || existing(r));
        if (next.length !== this.contextRefs.length) this.contextRefs = next;
    }

    // Opens the global search; without an explicit query the editor selection (if any) is used.
    openSearch(query?: string) {
        if (query === undefined) query = this.searchSelectionProvider?.() ?? undefined;
        if (query !== undefined) this.searchQueryRequest = { query };
        this.isSearchOpen = true;
    }
    closeSearch() { this.isSearchOpen = false; }

    // Called by AppViewStore when the agent pane opens on mobile.
    // Pushes the agent sentinel hash so the browser back button can close the pane.
    pushAgentHistoryEntry() {
        if (this._agentHistoryPushed) return;
        this._agentHistoryPushed = true;
        this._ownHashChangePending++;
        window.location.hash = AGENT_HASH;
    }

    // Called by AppViewStore when the agent pane closes on mobile without using the
    // browser back button (swipe, section change, etc.). Navigates back past the
    // sentinel entry so it isn't left dangling in history.
    popAgentHistoryEntry() {
        if (!this._agentHistoryPushed) return;
        this._agentHistoryPushed = false;
        this._ownHashChangePending++;
        history.back();
    }
}
